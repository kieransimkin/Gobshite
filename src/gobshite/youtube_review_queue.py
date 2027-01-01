"""Bounded local review preparation on the ordinary idle collection worker.

No approval, grants, training, remote endpoint or speaker identity inference.
Candidate keys remain stable as the source collection status advances.
"""
import json
from pathlib import Path
import shutil

from . import youtube_audio as audio
from . import youtube_stemlab as bridge
from . import youtube_collection as collection
from . import youtube_corpus_review as handoff
from . import youtube_review_disposition as disposition
from .youtube_source_clock import position
from .synthesis_audio import _write_wave
from .synthesis_handoff import validate_analysis

SCHEMA='gobshite.youtube-review-queue-item.v1'
RESERVE=2*bridge.MAX_OUTPUT_BYTES+16*1024**2
MAX_SCAN=128
MAX_WORKLIST_BYTES=256*1024**2


def binding(row,batch,proposal,full_pin):
    return {'schema':SCHEMA,'video_id':row['video_id'],
            'plan_sha256':row['plan_sha256'],'config_sha256':row['config_sha256'],
            'block_index':batch['first_block'],'manifest_sha256':batch['manifest_sha256'],
            'candidate_sha256':audio.digest(proposal),'pcm_sha256':proposal['pcm_sha256'],
            'full_config_sha256':full_pin,'training_authorized':False}


def item_id(bound):
    # A changed full-analysis policy must not silently create another review.
    return audio.digest({k:bound[k] for k in ('video_id','block_index','candidate_sha256')})


def priority(row):
    return (row['multiple_strongest_places'],row['evidence_priority'],
            row['contains_origin_claim'],-(row['native_frames'][1]-row['native_frames'][0])/row['rate'],
            row['native_frames'][0],audio.digest(row))


def ready(directory,expected):
    """Never replay a reservation or replace an earlier completed review."""
    if not directory.exists():
        return False
    directory=collection.canonical(directory,directory=True)
    status=audio.load_json(directory/'status.json')
    if status.get('binding')!=expected:
        raise ValueError('Review queue binding changed')
    if status.get('state') in ('running','blocked'):
        return True
    if status.get('state')!='ready-for-review':
        raise ValueError('Unexpected review queue state')
    files=status['files']
    if set(files)!={'candidate.wav','review-evidence.json','observation.json'}:
        raise ValueError('Unexpected review asset bindings')
    if {p.name for p in directory.iterdir()}!={'status.json',*files}:
        raise ValueError('Unexpected review assets')
    for name,pin in files.items():
        path=collection.canonical(directory/name)
        if path.stat().st_size>bridge.MAX_OUTPUT_BYTES or audio.file_sha(path)!=pin:
            raise ValueError('Committed review asset changed')
    return True


def full_observation(block,cfg,event,scratch,guard):
    from .synthesis_analysis_queue import providers, verify_runtime
    from .synthesis_acoustics import StemLabEventProvider, observe
    verify_runtime(cfg)
    guard()
    provider=StemLabEventProvider(event,device=cfg['device'],
                                  expected_fingerprint=cfg['event_model_fingerprint'])
    models=providers(cfg,provider)
    result=observe(block,scratch_root=scratch,pitch=True,**models)
    verify_runtime(cfg)
    guard()
    return result


def prepare_one(directory,queue,row,batch,proposal,*,full_path,full_pin,cfg,event,scratch,
                status_pin,release_model,stopping,analyse=full_observation,check_capacity=lambda:None):
    bound=binding(row,batch,proposal,full_pin)
    key=item_id(bound)
    queue=collection.canonical(queue,directory=True)
    target=queue/key
    if target.is_symlink() or target.is_junction():
        raise ValueError('Invalid review queue directory')
    if ready(target,bound):
        return False
    kwargs=dict(status_pin=status_pin,plan_path=Path(row['plan']),config_path=Path(row['config']),
                block_index=batch['first_block'],candidate_pin=bound['candidate_sha256'])
    evidence,block,_=handoff.selected(directory,**kwargs)
    def guard():
        if stopping():
            raise InterruptedError('Review preparation stopping')
        handoff.current(directory,evidence,plan_path=kwargs['plan_path'],config_path=kwargs['config_path'])
        if handoff.full_config(full_path,full_pin,writers=(queue,scratch,directory.parent.parent.parent))!=(cfg,event):
            raise ValueError('Full analysis configuration changed')
    guard()
    target.mkdir(mode=0o700)
    reservation={'binding':bound,'state':'running'}
    collection.save(target/'status.json',reservation)
    try:
        guard()
        release_model()
        obs=analyse(block,cfg,event,scratch,guard)
        validate_analysis(block,obs)
        evidence['source_position']=position(evidence['receipt'],proposal['native_frames'])
        _write_wave(target/'candidate.wav',block.pcm,block.rate,block.channels)
        evidence['listening_wav_sha256']=audio.file_sha(target/'candidate.wav')
        for name,value in (('review-evidence.json',evidence),('observation.json',obs)):
            raw=json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode()
            if len(raw)>bridge.MAX_OUTPUT_BYTES:
                raise ValueError('Review asset exceeds size limit')
            with (target/name).open('xb') as f:
                f.write(raw)
        files={name:audio.file_sha(target/name) for name in
               ('candidate.wav','review-evidence.json','observation.json')}
        guard()
        check_capacity()
        collection.save(target/'status.json',{'binding':bound,'state':'ready-for-review',
            'files':files,'observation_sha256':audio.digest(obs),
            'source_position':evidence['source_position'],'priority':list(priority(proposal)[:-1])})
    except BaseException:
        collection.save(target/'status.json',{**reservation,'state':'blocked'})
        raise
    return True


class ReviewQueue:
    def __init__(self):
        self.cursor=0
        self.blocks={}

    def tick(self,root,doc,rows,scratch,used,release_model,stopping,*,analyse=full_observation):
        spec=doc.get('full_analysis')
        if not spec or stopping():
            return False
        if (used+RESERVE>doc['max_storage_bytes']
                or shutil.disk_usage(root).free<doc['min_free_bytes']+RESERVE
                or shutil.disk_usage(scratch).free<doc['min_free_bytes']+collection.SCRATCH_RESERVE+RESERVE):
            return False
        full_path=Path(spec['config'])
        full_pin=spec['config_sha256']
        queue=root/'review-queue'
        if queue.is_symlink() or queue.is_junction():
            raise ValueError('Invalid private review queue')
        queue.mkdir(mode=0o700,exist_ok=True)
        cfg,event=handoff.full_config(full_path,full_pin,writers=(queue,scratch,root.parent.parent))
        # One video's committed block per call. Advance even when the block
        # has no remaining candidates; repeated ticks visit every block.
        row=rows[self.cursor%len(rows)]
        self.cursor=(self.cursor+1)%len(rows)
        directory=root/row['video_id']
        if not directory.exists():
            return False
        directory=collection.canonical(directory,directory=True)
        status=collection.prior(directory,row)
        if status['state'] not in ('acquired','complete') or not status['next_block']:
            return False
        collection.verify_progress(directory,status)
        audio.plan(Path(row['plan']),row['plan_sha256'])
        first=self.blocks.get(row['video_id'],0)%status['next_block']
        self.blocks[row['video_id']]=first+1
        batch=status['batches'][first]
        target=directory/f'analysis-{first:06d}'
        manifest=audio.load_json(target/'manifest.json')
        item=manifest['blocks'][0]
        path=target/item['file']
        block=audio.load_json(path,bridge.MAX_OUTPUT_BYTES)
        if audio.digest(manifest)!=batch['manifest_sha256'] or audio.file_sha(path)!=item['sha256']:
            raise ValueError('Review source changed')
        proposals=block.get('speaker_candidates',{}).get('rows',[])
        if len(proposals)>6:
            raise ValueError('Unbounded review candidates')
        def capacity():
            if collection.used_bytes(root)>doc['max_storage_bytes']:
                raise ValueError('Review queue exceeds storage budget')
        for proposal in sorted(proposals,key=priority):
            if prepare_one(directory,queue,row,batch,proposal,full_path=full_path,
                           full_pin=full_pin,cfg=cfg,event=event,scratch=scratch,
                           status_pin=audio.digest(status),release_model=release_model,
                           stopping=stopping,analyse=analyse,check_capacity=capacity):
                return True
        return False


def worklist(root,rows,full_pin,*,limit=50,after=None):
    """Private local list of ready items, without transcript disclosure."""
    if type(limit) is not int or not 1<=limit<=100:
        raise ValueError('Bound review worklist to 1–100 items')
    if after is not None:
        disposition.pin(after)
    queue=root/'review-queue'
    if queue.is_symlink() or queue.is_junction():
        raise ValueError('Invalid private review queue')
    active={r['video_id']:r for r in rows}
    result=[]
    scanned=0
    truncated=False
    verified={}
    bytes_checked=0
    cursor=after
    if queue.exists():
        paths=[]
        for path in queue.iterdir():
            if len(paths)>=100000:
                raise ValueError('Review queue inventory exceeds bound')
            disposition.pin(path.name)
            paths.append(path)
        paths.sort(key=lambda path:path.name)
        for path in paths:
            if after is not None and path.name<=after:
                continue
            if scanned>=MAX_SCAN or len(result)>=limit:
                truncated=True
                break
            scanned+=1
            previous_cursor=cursor
            cursor=path.name
            path=collection.canonical(path,directory=True)
            status=audio.load_json(path/'status.json')
            bound=status['binding']
            row=active.get(bound['video_id'])
            if (row is None or status['state']!='ready-for-review'
                    or bound['full_config_sha256']!=full_pin
                    or any(bound[k]!=row[k] for k in ('plan_sha256','config_sha256'))):
                continue
            prepared_pin=audio.digest(status)
            if disposition.get(root,path.name,prepared_pin) is not None:
                continue
            try:
                audio.plan(Path(row['plan']),row['plan_sha256'])
            except PermissionError:
                continue
            size=sum(collection.canonical(path/name).stat().st_size for name in
                     ('candidate.wav','review-evidence.json','observation.json'))
            if bytes_checked+size>MAX_WORKLIST_BYTES:
                truncated=True
                cursor=previous_cursor
                break
            bytes_checked+=size
            if item_id(bound)!=path.name or not ready(path,bound):
                raise ValueError('Review queue item identity changed')
            directory=root/bound['video_id']
            if bound['video_id'] not in verified:
                directory=collection.canonical(directory,directory=True)
                current=collection.prior(directory,row)
                if current['state'] not in ('acquired','complete'):
                    continue
                collection.verify_progress(directory,current)
                verified[bound['video_id']]=current
            current=verified[bound['video_id']]
            index=bound['block_index']
            if (type(index) is not int or not 0<=index<current['next_block']
                    or current['batches'][index]['manifest_sha256']!=bound['manifest_sha256']):
                raise ValueError('Review item is no longer bound to committed source')
            evidence=audio.load_json(path/'review-evidence.json',bridge.MAX_OUTPUT_BYTES)
            proposal=evidence['candidate']
            obs=audio.load_json(path/'observation.json',bridge.MAX_OUTPUT_BYTES)
            if (audio.digest(evidence['receipt'])!=current['receipt_sha256']
                    or evidence['manifest_sha256']!=bound['manifest_sha256']
                    or evidence['block_index']!=index
                    or audio.digest(proposal)!=bound['candidate_sha256']
                    or proposal['pcm_sha256']!=bound['pcm_sha256']
                    or audio.digest(obs)!=status['observation_sha256']
                    or position(evidence['receipt'],proposal['native_frames'])!=status['source_position']
                    or list(priority(proposal)[:-1])!=status['priority']):
                raise ValueError('Review queue metadata differs from committed assets')
            result.append({'id':path.name,'video_id':bound['video_id'],
                'status_sha256':audio.digest(current),'prepared_sha256':prepared_pin,
                'candidate_sha256':bound['candidate_sha256'],'block_index':bound['block_index'],
                'observation_sha256':status['observation_sha256'],
                'source_position':status['source_position'],'priority':status['priority']})
    result.sort(key=lambda r:(r['priority'],r['video_id'],r['id']))
    return {'rows':result,'scanned':scanned,'scan_truncated':truncated,'next_after':cursor if truncated else None,'review_asset_bytes_checked':bytes_checked,
            'review_required':True,'training_authorized':False}


def decide(root,rows,full_pin,*,item,prepared_pin,action,evidence_pin,reason=None,
           stage_inputs=None,review_bundle_sha256=None):
    """Stable host-side operation for the future web control panel.

    Resolve the video/plan/config solely from the trusted host inventory.
    The caller supplies a pinned decision, never a source or playback path.
    """
    root=collection.canonical(root,directory=True)
    target=collection.canonical(root/'review-queue'/disposition.pin(item),directory=True)
    status=audio.load_json(target/'status.json')
    bound=status['binding']
    if (status.get('state')!='ready-for-review' or item_id(bound)!=item
            or audio.digest(status)!=disposition.pin(prepared_pin)
            or bound['full_config_sha256']!=full_pin):
        raise ValueError('Prepared review selection changed')
    matches=[row for row in rows if row['video_id']==bound['video_id']
             and all(row[k]==bound[k] for k in ('plan_sha256','config_sha256'))]
    if len(matches)!=1:
        raise ValueError('Review item no longer belongs to active inventory')
    row=matches[0]
    directory=collection.canonical(root/row['video_id'],directory=True)
    before_reserve=None
    annotation_bundle=None
    if review_bundle_sha256 is not None:
        disposition.pin(review_bundle_sha256)
        if action!='stage':
            raise ValueError('A review bundle is only valid for staging')
        if evidence_pin!=status['observation_sha256']:
            raise ValueError('Review bundle observation differs')
    if action=='stage':
        required={'corpus','review','review_sha256','pipeline_sha256','qualification',
                  'qualification_sha256','group_sha256','grant_id'}
        if not isinstance(stage_inputs,dict) or set(stage_inputs)!=required:
            raise ValueError('Require complete independent staging inputs')
        for k in ('review_sha256','pipeline_sha256','qualification_sha256','group_sha256'):
            disposition.pin(stage_inputs[k])
        for k in ('corpus','review','qualification'):
            path=collection.canonical(stage_inputs[k])
            handoff.private_destination(directory,path)
        inputs=stage_inputs
        if review_bundle_sha256 is not None:
            from . import youtube_review_bundle as bundles
            from . import youtube_review_draft as drafts
            # Preserve the old host-only decision digest for legacy callers;
            # the new route binds every saved annotation revision as well.
            inputs={'stage_inputs':stage_inputs,'review_bundle_sha256':review_bundle_sha256}
            def before_reserve(db):
                nonlocal annotation_bundle
                if audio.digest(audio.load_json(target/'status.json'))!=prepared_pin:
                    raise ValueError('Prepared review changed')
                audio.plan(Path(row['plan']),row['plan_sha256'])
                ready(target,bound)
                start,end=status['source_position']['native_frames']
                binding=drafts.binding(item,prepared_pin,evidence_pin,end-start,start)
                independent=audio.load_json(Path(stage_inputs['review']))
                if audio.digest(independent)!=stage_inputs['review_sha256']:
                    raise ValueError('Independent review pin changed')
                annotation_bundle=bundles.verify_locked(db,binding,review_bundle_sha256,independent)
        req=disposition.request(action,evidence_pin,inputs_sha256=audio.digest(inputs),reason=reason)
    else:
        if stage_inputs is not None:
            raise ValueError('Dismissal does not accept staging inputs')
        req=disposition.request(action,evidence_pin,reason=reason)
    def perform():
        if audio.digest(audio.load_json(target/'status.json'))!=prepared_pin:
            raise ValueError('Prepared review changed during decision')
        # Dismissal may be needed even after permission expiry; no media
        # or model evidence is reopened and no audio is deleted.
        if action=='dismiss':
            return []
        audio.plan(Path(row['plan']),row['plan_sha256'])
        ready(target,bound)
        source=collection.prior(directory,row)
        index=bound['block_index']
        if (source['state'] not in ('acquired','complete') or type(index) is not int
                or not 0<=index<source['next_block']
                or source['batches'][index]['manifest_sha256']!=bound['manifest_sha256']):
            raise ValueError('Prepared source is no longer committed')
        obs=audio.load_json(target/'observation.json',bridge.MAX_OUTPUT_BYTES)
        if audio.digest(obs)!=status['observation_sha256']:
            raise ValueError('Prepared observation changed')
        review=audio.load_json(Path(stage_inputs['review']))
        qualification=audio.load_json(Path(stage_inputs['qualification']))
        from .synthesis_corpus import Corpus
        registry=Corpus(Path(stage_inputs['corpus']),research_only=True)
        return handoff.stage(directory,registry,observation=obs,
            observation_pin=status['observation_sha256'],
            review=review,review_pin=stage_inputs['review_sha256'],
            pipeline_sha256=stage_inputs['pipeline_sha256'],
            qualification_report=qualification,qualification_sha256=stage_inputs['qualification_sha256'],
            group_sha256=stage_inputs['group_sha256'],grant_id=stage_inputs['grant_id'],
            status_pin=audio.digest(source),plan_path=Path(row['plan']),config_path=Path(row['config']),
            block_index=index,candidate_pin=bound['candidate_sha256'],
            annotation_bundle=annotation_bundle,annotation_bundle_sha256=review_bundle_sha256)
    return disposition.commit(root,item,prepared_pin,req,perform,before_reserve=before_reserve)


def main():
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state',type=Path,required=True)
    p.add_argument('--inventory',type=Path,required=True)
    p.add_argument('--limit',type=int,default=50)
    p.add_argument('--after')
    p.add_argument('--decision',type=Path,help='Private pinned decision JSON; omit for list')
    p.add_argument('--decision-sha256')
    a=p.parse_args()
    state=collection.canonical(a.state,directory=True)
    if state.name!='.gobshite':
        raise ValueError('Require private daemon state directory')
    doc,rows,_=collection.load(a.inventory,state)
    root=state/'youtube-collection'
    full_pin=doc.get('full_analysis',{}).get('config_sha256')
    if a.decision is None:
        if a.decision_sha256 is not None:
            p.error('--decision-sha256 requires --decision')
        result=worklist(root,rows,full_pin,limit=a.limit,after=a.after)
    else:
        path=collection.canonical(a.decision)
        if path.is_relative_to(state.parent):
            raise ValueError('Keep decision inputs outside daemon workspace')
        data=audio.load_json(path,256*1024)
        if audio.digest(data)!=disposition.pin(a.decision_sha256):
            raise ValueError('Decision input changed')
        result=decide(root,rows,full_pin,**data)
    print(json.dumps(result))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
