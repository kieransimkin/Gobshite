"""Host-only, source-bound YouTube candidate review and pending corpus handoff.

No grants, qualification, human review or training approval are fabricated.
Existing reviewed extraction and corpus admission rules remain authoritative.
"""
import argparse
import json
from pathlib import Path
import shutil

from . import youtube_audio as audio
from . import youtube_collection as collection
from . import youtube_stemlab as bridge
from . import youtube_speaker_candidates as candidates
from . import youtube_candidate_acoustics as acoustic
from . import synthesis_qualification as q
from .synthesis_audio import _write_wave
from .synthesis_corpus import Corpus, context_record
from .synthesis_handoff import validate_analysis

SCHEMA='gobshite.youtube-candidate-review.v1'


def context(receipt, parent, candidate, measurement):
    """Preserve source context without relabelling other turns as clip-local."""
    pin=audio.digest(receipt)
    video=receipt['video']
    origin={'source_id':'youtube-'+video['id'],'source_kind':'interview',
            'publisher':video['channel_id'],'reference':'https://youtu.be/'+video['id'],
            'received_utc':receipt['received_utc'],'capture_receipt_sha256':pin}
    def claim(field,value,status,reference,digest):
        return {'field':field,'value':value,'status':status,
                'evidence':{'reference':reference,'sha256':digest},'interval':None}
    from .youtube_source_clock import position
    rows=[
        claim('source-position',position(receipt,candidate['native_frames']),
              'operator-reported','Exact decoded clock; approximate video seek',pin),
        claim('video-title',video['title'],'publisher-reported','Acquisition metadata',pin),
        claim('video-metadata',video,'publisher-reported','Acquisition metadata',pin),
        claim('capture-lineage',{'source_url':receipt['source_url'],
            'plan_sha256':receipt['plan_sha256'],'frames':receipt['frames'],
            'source_bytes':receipt['source_bytes'],'wav_bytes':receipt['wav_bytes']},
            'operator-reported','Acquisition receipt',pin),
        claim('source-audio-sha256',receipt['source_sha256'],'operator-reported','Acquisition receipt',pin),
        claim('source-wav-sha256',receipt['wav_sha256'],'operator-reported','Acquisition receipt',pin),
        claim('source-pcm-sha256',receipt['pcm_sha256'],'operator-reported','Acquisition receipt',pin),
        claim('source-clock',{'rate':parent.rate,'channels':parent.channels,
            'source_block':[parent.start,parent.end],'candidate':candidate['native_frames']},
            'operator-reported','Native source frame binding',parent.pcm_sha256),
        claim('speaker-origin-leads',candidate['origin_claims'],'model-hypothesis',
              'Block-local origin report; source-clock millisecond intervals, not clip-local facts',
              candidate['origin_report_sha256']),
        claim('candidate-selection',{'candidate_sha256':audio.digest(candidate),
            'turns_sha256':candidate['turns_sha256'],'cluster':candidate['cluster'],
            'multiple_strongest_places':candidate['multiple_strongest_places']},
              'model-hypothesis','Candidate proposal',audio.digest(candidate)),
        claim('candidate-acoustic-evidence',{'receipt_sha256':audio.digest(measurement),
            'observation_sha256':measurement['observation_sha256'],
            'quality_status':measurement['quality_status'],'accent':measurement['accent']},
            'model-hypothesis','Candidate-local diagnostics, not qualification',audio.digest(measurement)),
    ]
    return context_record({'origin':origin,'claims':rows},*candidate['native_frames'])


def selected(directory,*,status_pin,plan_path,config_path,block_index,candidate_pin):
    """Reopen committed scheduler evidence; reconstruct exactly one native clip."""
    directory=collection.canonical(directory,directory=True)
    plan_path=collection.canonical(plan_path)
    config_path=collection.canonical(config_path)
    for pin in (status_pin,candidate_pin):
        q.sha(pin)
    status=audio.load_json(directory/'status.json')
    if (audio.digest(status)!=status_pin or status.get('schema')!=collection.STATUS
            or status.get('state') not in ('acquired','complete')
            or status.get('training_authorized') is not False
            or status.get('video_id')!=directory.name
            or type(status.get('next_block')) is not int
            or type(block_index) is not int or not 0<=block_index<status['next_block']<=180
            or len(status['batches'])!=status['next_block']):
        raise ValueError('Require pinned committed collection progress')
    collection.verify_progress(directory,status)
    receipt,wav=bridge.checked_bundle(directory/'acquisition',receipt_pin=status['receipt_sha256'],
                                      plan_path=plan_path,plan_pin=status['plan_sha256'])
    if receipt['video']['id']!=status['video_id']:
        raise ValueError('Acquisition video differs from collection identity')
    cfg=bridge.config(config_path,status['config_sha256'])
    parent=next(bridge.blocks(wav,receipt,block_index,1))
    manifest=audio.load_json(directory/f'analysis-{block_index:06d}'/'manifest.json')
    if audio.digest(manifest)!=status['batches'][block_index]['manifest_sha256']:
        raise ValueError('Selected analysis manifest changed')
    item=manifest['blocks'][0]
    path=directory/f'analysis-{block_index:06d}'/item['file']
    row=audio.load_json(path,bridge.MAX_OUTPUT_BYTES)
    if audio.file_sha(path)!=item['sha256'] or item['core_frames']!=[parent.core_start,parent.core_end]:
        raise ValueError('Selected analysis block changed')
    obs=row['observation']
    if audio.digest(obs)!=row['observation_sha256']:
        raise ValueError('Parent observation changed')
    chains,skipped=bridge.turn_chains(parent,obs)
    if (chains!=[e['inventory']['turns'] for e in row['chains']]
            or skipped!=row['skipped_unsafe_words']):
        raise ValueError('Stored turn evidence differs from source analysis')
    proposal=candidates.propose(parent,obs,row['chains'],receipt_pin=status['receipt_sha256'])
    if proposal!=row['speaker_candidates']:
        raise ValueError('Candidate proposal changed')
    found=[c for c in proposal['rows'] if audio.digest(c)==candidate_pin]
    if len(found)!=1:
        raise ValueError('Require one exact candidate identity')
    candidate=found[0]
    clip=acoustic.native_block(parent,candidate)
    report=row['candidate_acoustics']
    if (report.get('schema')!=acoustic.SCHEMA or report.get('proposal_sha256')!=audio.digest(proposal)
            or report.get('training_authorized') is not False):
        raise ValueError('Candidate measurement binding changed')
    found=[m for m in report['rows'] if m.get('candidate_sha256')==candidate_pin]
    if len(found)!=1:
        raise ValueError('Require one exact candidate measurement')
    measurement=found[0]
    if (measurement.get('pcm_sha256')!=clip.pcm_sha256
            or measurement.get('native_frames')!=candidate['native_frames']
            or measurement.get('observation_sha256')!=audio.digest(measurement['observation'])
            or measurement.get('acoustic_qualified') is not False
            or measurement.get('training_authorized') is not False
            or measurement.get('review_required') is not True):
        raise ValueError('Candidate acoustic evidence changed')
    acoustic.check_observation(clip,measurement['observation'],cfg.get('candidate_analysis',{}).get('quality'))
    ctx=context(receipt,parent,candidate,measurement)
    return {'schema':SCHEMA,'status_sha256':status_pin,'block_index':block_index,
            'manifest_sha256':audio.digest(manifest),'candidate_sha256':candidate_pin,
            'receipt':receipt,'candidate':candidate,'measurement':measurement,'context':ctx,
            'review_required':True,'training_authorized':False},clip,parent


def current(directory,manifest,*,plan_path,config_path):
    status=audio.load_json(directory/'status.json')
    if audio.digest(status)!=manifest['status_sha256']:
        raise ValueError('Collection progress changed during handoff')
    bridge.checked_bundle(directory/'acquisition',receipt_pin=audio.digest(manifest['receipt']),
                          plan_path=plan_path,plan_pin=status['plan_sha256'])
    bridge.config(config_path,status['config_sha256'])
    collection.verify_progress(directory,status)


def private_destination(directory,target):
    """Reject output inside the source or daemon-exposed workspace."""
    directory,target=Path(directory),Path(target)
    if not target.is_absolute() or target.resolve()!=target:
        raise ValueError('Require canonical private destination')
    if target.is_relative_to(directory) or directory.is_relative_to(target):
        raise ValueError('Keep handoff writers separate from source')
    if (directory.parent.name=='youtube-collection'
            and directory.parent.parent.name=='.gobshite'):
        workspace=directory.parent.parent.parent
        if target.is_relative_to(workspace) or workspace.is_relative_to(target):
            raise ValueError('Keep private handoff writers outside the daemon workspace')


def prepare(directory,output,**kwargs):
    """Materialise a bounded private listening copy and its immutable evidence."""
    directory,output=Path(directory),Path(output)
    manifest,clip,_=selected(directory,**kwargs)
    private_destination(directory,output)
    if (not output.is_absolute() or output.resolve()!=output or output.exists()
            or not output.parent.is_dir() or output.is_relative_to(directory)
            or directory.is_relative_to(output)
            or any(output.is_relative_to(p) or p.is_relative_to(output)
                   for p in (Path(kwargs['plan_path']),Path(kwargs['config_path'])))):
        raise ValueError('Require separate new private review directory')
    output.mkdir(mode=0o700)
    try:
        wav=output/'candidate.wav'
        _write_wave(wav,clip.pcm,clip.rate,clip.channels)
        manifest['listening_wav_sha256']=audio.file_sha(wav)
        current(directory,manifest,plan_path=kwargs['plan_path'],config_path=kwargs['config_path'])
        collection.save(output/'review-evidence.json',manifest)
        return manifest
    except BaseException:
        shutil.rmtree(output)
        raise


FULL='gobshite.youtube-candidate-full-analysis.v1'


def full_config(path,pin,*,writers):
    from .synthesis_analysis_queue import settings
    cfg=audio.load_json(path,256*1024)
    if (not isinstance(cfg,dict) or set(cfg)!={'schema','device','event_config',
            'event_config_sha256','event_model_fingerprint','analysis'}
            or cfg['schema']!=FULL or cfg['device'] not in ('cpu','cuda')
            or audio.digest(cfg)!=q.sha(pin)):
        raise ValueError('Require pinned full-analysis configuration')
    event=collection.canonical(cfg['event_config'])
    event_cfg=audio.load_json(event,256*1024)
    if audio.digest(event_cfg)!=q.sha(cfg['event_config_sha256']):
        raise ValueError('Event configuration changed')
    q.sha(cfg['event_model_fingerprint'])
    model=collection.canonical(event_cfg['path'],directory=True)
    for protected in (Path(path),event,model):
        if any(w.is_relative_to(protected) or protected.is_relative_to(w) for w in writers):
            raise ValueError('Keep full-analysis inputs separate from writers')
    settings(cfg['analysis'],collection.canonical,writers)
    return cfg,event


def analyse(directory,output,*,full_path,full_pin,scratch,**kwargs):
    """Compute the ordinary full analysis on one exact candidate, locally."""
    from .synthesis_analysis_queue import providers, verify_runtime
    from .synthesis_acoustics import StemLabEventProvider, observe
    directory,output=Path(directory),Path(output)
    scratch=collection.canonical(scratch,directory=True)
    full_path=collection.canonical(full_path)
    private_destination(directory,output)
    private_destination(directory,scratch)
    if (not output.is_absolute() or output.resolve()!=output or output.exists()
            or not output.parent.is_dir()
            or any(a.is_relative_to(b) or b.is_relative_to(a)
                   for a in (output,scratch) for b in
                   (directory,Path(kwargs['plan_path']),Path(kwargs['config_path'])))
            or output.is_relative_to(scratch) or scratch.is_relative_to(output)):
        raise ValueError('Require separate private full-analysis output and scratch')
    cfg,event=full_config(full_path,full_pin,writers=(output,scratch))
    manifest,clip,_=selected(directory,**kwargs)
    def guard():
        current(directory,manifest,plan_path=kwargs['plan_path'],config_path=kwargs['config_path'])
        if full_config(full_path,full_pin,writers=(output,scratch))!=(cfg,event):
            raise ValueError('Full analysis configuration changed')
        verify_runtime(cfg)
    if directory.parent.name!='youtube-collection' or directory.parent.parent.name!='.gobshite':
        raise ValueError('Full analysis requires the daemon collection layout')
    from .daemon import Lease
    state=directory.parent.parent
    # This local manual operation must not contend with the daemon or its
    # surviving child. Acquire the same locks in the daemon's order.
    with Lease(state/'daemon.lock'), Lease(state/'worker.lock'):
        guard()
        event_provider=StemLabEventProvider(event,device=cfg['device'],
                                            expected_fingerprint=cfg['event_model_fingerprint'])
        models=providers(cfg,event_provider)
        obs=observe(clip,scratch_root=scratch,pitch=True,**models)
        validate_analysis(clip,obs)
        audio.digest(obs)
        if len(json.dumps(obs,ensure_ascii=False,allow_nan=False).encode())>bridge.MAX_OUTPUT_BYTES:
            raise ValueError('Full candidate observation exceeds size limit')
        guard()
        # Publish without clobbering an existing human review input.
        from .dataset import write_jsonl
        write_jsonl(output,[obs])
        return obs


def stage(directory,corpus,*,observation,observation_pin,review,review_pin,
          pipeline_sha256,qualification_report,qualification_sha256,group_sha256,
          grant_id,annotation_bundle=None,annotation_bundle_sha256=None,**kwargs):
    """Use the existing independently qualified review-assisted pending path."""
    directory=Path(directory)
    manifest,clip,parent=selected(directory,**kwargs)
    if not isinstance(corpus,Corpus) or not corpus.research_only:
        raise PermissionError('Use existing separate research corpus registry')
    private_destination(directory,corpus.path)
    if (audio.digest(observation)!=q.sha(observation_pin)
            or audio.digest(review)!=q.sha(review_pin)):
        raise ValueError('Independent analysis or review pin changed')
    validate_analysis(clip,observation)
    for pcm in (manifest['receipt']['pcm_sha256'],parent.pcm_sha256):
        q.check(qualification_report,pipeline_sha256=pipeline_sha256,
                expected_sha256=qualification_sha256,pcm_sha256=pcm,group_sha256=group_sha256)
    def guard():
        current(directory,manifest,plan_path=kwargs['plan_path'],config_path=kwargs['config_path'])
    guard()
    return corpus.stage(clip,observation,review,pipeline_sha256=pipeline_sha256,
                        qualification_report=qualification_report,qualification_sha256=qualification_sha256,
                        group_sha256=group_sha256,grant_id=grant_id,context=manifest['context'],
                        before_commit=guard,annotation_bundle=annotation_bundle,
                        annotation_bundle_sha256=annotation_bundle_sha256)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=('prepare','analyse','stage'))
    for name in ('directory','plan','config'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--status-sha256',required=True)
    parser.add_argument('--candidate-sha256',required=True)
    parser.add_argument('--block-index',type=int,required=True)
    for name in ('output','corpus','observation','review','qualification','full-config','scratch'):
        parser.add_argument('--'+name,type=Path)
    for name in ('observation','review','pipeline','qualification','group','full-config'):
        parser.add_argument('--'+name+'-sha256')
    parser.add_argument('--grant-id')
    a=parser.parse_args()
    kwargs=dict(status_pin=a.status_sha256,plan_path=a.plan,config_path=a.config,
                block_index=a.block_index,candidate_pin=a.candidate_sha256)
    if a.operation=='prepare':
        if not a.output:
            parser.error('prepare requires --output')
        result=prepare(a.directory,a.output,**kwargs)
        print(json.dumps({'review_evidence_sha256':audio.digest(result),'training_authorized':False}))
    elif a.operation=='analyse':
        if any(v is None for v in (a.output,a.full_config,a.full_config_sha256,a.scratch)):
            parser.error('analyse requires --output, --full-config, --full-config-sha256 and --scratch')
        result=analyse(a.directory,a.output,full_path=a.full_config,
                       full_pin=a.full_config_sha256,scratch=a.scratch,**kwargs)
        print(json.dumps({'observation_sha256':audio.digest(result),'training_authorized':False}))
    else:
        if any(v is None for v in (a.corpus,a.observation,a.review,a.qualification,a.observation_sha256,
                                   a.review_sha256,a.pipeline_sha256,a.qualification_sha256,a.group_sha256,a.grant_id)):
            parser.error('stage requires existing research registry, independent analysis/review, qualification and grant pins')
        registry=collection.canonical(a.corpus)
        private_destination(a.directory,registry)
        corpus=Corpus(registry,research_only=True)
        ids=stage(a.directory,corpus,observation=audio.load_json(a.observation,bridge.MAX_OUTPUT_BYTES),
                  observation_pin=a.observation_sha256,review=audio.load_json(a.review),
                  review_pin=a.review_sha256,pipeline_sha256=a.pipeline_sha256,
                  qualification_report=audio.load_json(a.qualification),qualification_sha256=a.qualification_sha256,
                  group_sha256=a.group_sha256,grant_id=a.grant_id,**kwargs)
        print(json.dumps({'pending_ids':ids,'training_authorized':False}))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
