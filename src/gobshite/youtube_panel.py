"""Private bounded bridge for the Next.js panel; no network listener."""
import array
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import wave

from . import youtube_audio as audio
from . import youtube_collection as collection
from . import youtube_review_queue as queue
from . import youtube_review_disposition as disposition
from . import youtube_review_draft as drafts
from . import youtube_acoustic_draft as acoustic
from . import youtube_phonetic_draft as phonetic
from . import youtube_review_readiness as readiness
from . import youtube_panel_stage as staging
from . import youtube_phone_projection as phone_projection
from . import youtube_corpus_review as handoff
from . import youtube_stemlab as bridge
from .synthesis_handoff import validate_analysis
from .youtube_source_clock import position

MAX_WAV=8*1024**2
MAX_WORDS=300


def envelope(pcm,channels,points=256):
    samples=array.array('h')
    samples.frombytes(pcm)
    if sys.byteorder!='little':
        samples.byteswap()
    frames=len(samples)//channels
    bins=[]
    for i in range(min(points,frames)):
        n=min(points,frames)
        a,b=i*frames//n,(i+1)*frames//n
        values=samples[a*channels:b*channels]
        bins.append([min(values)/32768,max(values)/32768])
    return bins


def resolve(root,rows,full_pin,item,prepared_pin):
    """Validate current rights, disposition, source and native listening bytes."""
    target=collection.canonical(root/'review-queue'/disposition.pin(item),directory=True)
    status=audio.load_json(target/'status.json')
    bound=status['binding']
    if (status.get('state')!='ready-for-review' or queue.item_id(bound)!=item
            or audio.digest(status)!=disposition.pin(prepared_pin)
            or bound['full_config_sha256']!=full_pin):
        raise ValueError('Prepared item changed')
    if disposition.get(root,item,prepared_pin) is not None:
        raise PermissionError('Review already disposed')
    matches=[r for r in rows if r['video_id']==bound['video_id']
             and all(r[k]==bound[k] for k in ('plan_sha256','config_sha256'))]
    if len(matches)!=1:
        raise PermissionError('Not in active collection inventory')
    row=matches[0]
    directory=collection.canonical(root/row['video_id'],directory=True)
    source=collection.prior(directory,row)
    index=bound['block_index']
    if (source['state'] not in ('acquired','complete') or type(index) is not int
            or not 0<=index<source['next_block']
            or source['batches'][index]['manifest_sha256']!=bound['manifest_sha256']):
        raise ValueError('Source progress changed')
    kwargs=dict(plan_path=Path(row['plan']),config_path=Path(row['config']))
    evidence,block,_=handoff.selected(directory,status_pin=audio.digest(source),
        block_index=index,candidate_pin=bound['candidate_sha256'],**kwargs)
    queue.ready(target,bound)
    prepared=audio.load_json(target/'review-evidence.json',bridge.MAX_OUTPUT_BYTES)
    obs=audio.load_json(target/'observation.json',bridge.MAX_OUTPUT_BYTES)
    if (prepared['receipt']!=evidence['receipt'] or prepared['candidate']!=evidence['candidate']
            or prepared['manifest_sha256']!=bound['manifest_sha256']
            or prepared['block_index']!=index
            or prepared['source_position']!=position(evidence['receipt'],evidence['candidate']['native_frames'])
            or status['source_position']!=prepared['source_position']
            or audio.digest(obs)!=status['observation_sha256']
            or block.pcm_sha256!=bound['pcm_sha256']):
        raise ValueError('Prepared assets differ from source')
    validate_analysis(block,obs)
    path=collection.canonical(target/'candidate.wav')
    with path.open('rb') as f:
        wav=f.read(MAX_WAV+1)
    if len(wav)>MAX_WAV or hashlib.sha256(wav).hexdigest()!=status['files']['candidate.wav']:
        raise ValueError('Prepared WAV differs from pinned asset')
    with wave.open(io.BytesIO(wav),'rb') as stream:
        if (stream.getframerate(),stream.getnchannels(),stream.getsampwidth(),stream.getnframes(),
                stream.getcomptype())!=(block.rate,block.channels,2,block.frames,'NONE') or stream.readframes(block.frames)!=block.pcm:
            raise ValueError('Prepared WAV differs from native clip')
    handoff.current(directory,evidence,**kwargs)
    if audio.digest(audio.load_json(target/'status.json'))!=prepared_pin or disposition.get(root,item,prepared_pin) is not None:
        raise PermissionError('Review changed before disclosure')
    return evidence,block,obs,wav,status


def detail(evidence,block,obs,status):
    # Narrow allowlist: no source files, model paths, proof text or raw manifests.
    candidate=evidence['candidate']
    asr=obs['asr']
    words=asr['words']
    if len(words)>MAX_WORDS:
        raise ValueError('Unbounded transcript')
    selected=[]
    for w in words:
        if block.start<=w['start']<w['end']<=block.end:
            selected.append({k:w[k] for k in ('start','end','text','confidence')})
    measurement=evidence['measurement']
    accent=measurement['accent']
    score=accent.get('score')
    return {'video_title':evidence['receipt']['video']['title'],
            'source_position':status['source_position'],'sample_rate':block.rate,
            'channels':block.channels,'frames':block.frames,
            'waveform':envelope(block.pcm,block.channels),
            'words':selected,'asr_flags':asr.get('flags',[]),
            'origin_claims':[{k:c[k] for k in ('claim_kind','place','basis','utterance_ms','question_ms')}
                             for c in candidate['origin_claims']],
            'quality_status':measurement['quality_status'],
            'accent_status':accent['status'],
            'accent_hypothesis':None if score is None else
                {k:score[k] for k in ('dialect','speech_score','accent_score')},
            'observation_sha256':status['observation_sha256'],
            'review_required':True,'training_authorized':False}


def dispatch(root,rows,full_pin,req,*,stage_manifest=None):
    if not isinstance(req,dict):
        raise ValueError('Invalid request')
    if req.get('operation')=='list' and set(req)=={'operation','after'}:
        return queue.worklist(root,rows,full_pin,limit=12,after=req['after'])
    if req.get('operation') in ('detail','audio') and set(req)=={'operation','item','prepared_pin'}:
        evidence,block,obs,wav,status=resolve(root,rows,full_pin,req['item'],req['prepared_pin'])
        if req['operation']=='audio':
            return {'wav_base64':base64.b64encode(wav).decode('ascii')}
        return detail(evidence,block,obs,status)
    op=req.get('operation')
    base={'operation','item','prepared_pin','observation_pin'}
    if ((op=='stage-status' and set(req)==base) or
            (op=='stage-submit' and set(req)==base|{'decision_pin'})):
        item,prepared,observation=(disposition.pin(req[k]) for k in ('item','prepared_pin','observation_pin'))
        decision=staging.select(stage_manifest,item,prepared,observation)
        if op=='stage-submit':
            return staging.submit(stage_manifest,item,prepared,observation,req['decision_pin'],
                                  lambda **d:queue.decide(root,rows,full_pin,**d))
        if decision is None:
            return {'state':'not-provisioned','decision_sha256':None,'receipt':None,'training_authorized':False}
        target=collection.canonical(root/'review-queue'/item,directory=True)
        status=audio.load_json(target/'status.json')
        if (audio.digest(status)!=prepared or status.get('observation_sha256')!=observation
                or queue.item_id(status['binding'])!=item
                or status['binding']['full_config_sha256']!=full_pin):
            raise ValueError('Prepared stage evidence changed')
        video=status['binding']['video_id']
        if not any(r['video_id']==video and all(r[k]==status['binding'][k]
                   for k in ('plan_sha256','config_sha256')) for r in rows):
            raise PermissionError('Stage source no longer in inventory')
        start,end=status['source_position']['native_frames']
        bound=drafts.binding(item,prepared,observation,end-start,start)
        def guard():
            resolve(root,rows,full_pin,item,prepared)
        def read_review(inputs):
            directory=collection.canonical(root/video,directory=True)
            for key in ('corpus','review','qualification'):
                handoff.private_destination(directory,collection.canonical(inputs[key]))
            return audio.load_json(Path(inputs['review']))
        return staging.status(root,decision,bound,guard,read_review)
    if ((op in ('draft-load','acoustic-load','review-readiness') and set(req)==base) or
            (op=='phone-hypotheses' and set(req)==base|{'word_index'}) or
            (op=='phonetic-load' and set(req)==base|{'transcript_pin'}) or
            (op=='phonetic-save' and set(req)==base|{'transcript_pin','rows','confirmed','expected_sha256'}) or
            (op=='draft-save' and set(req)==base|{'rows','confirmed','expected_sha256'}) or
            (op=='acoustic-save' and set(req)==base|{'intervals','confirmed','expected_sha256'})):
        item=disposition.pin(req['item'])
        prepared=disposition.pin(req['prepared_pin'])
        observation=disposition.pin(req['observation_pin'])
        def current():
            result=resolve(root,rows,full_pin,item,prepared)
            if result[4]['observation_sha256']!=observation:
                raise ValueError('Draft observation changed')
            return result
        _,block,obs,_,_=current()
        if op=='phone-hypotheses':
            return phone_projection.project(block,obs,req['word_index'])
        bound=drafts.binding(item,prepared,observation,block.frames,block.start)
        if op=='review-readiness':
            return readiness.inspect(root,bound,current)
        if op=='phonetic-load':
            return {'draft':phonetic.load(root,bound,req['transcript_pin'],current)}
        if op=='phonetic-save':
            return {'draft':phonetic.save(root,bound,req['transcript_pin'],req['rows'],
                                           req['confirmed'],req['expected_sha256'],current)}
        if op=='acoustic-load':
            return {'draft':acoustic.load(root,bound,current)}
        if op=='acoustic-save':
            return {'draft':acoustic.save(root,bound,req['intervals'],req['confirmed'],
                                           req['expected_sha256'],current)}
        if op=='draft-load':
            return {'draft':drafts.load(root,bound,current)}
        return {'draft':drafts.save(root,bound,req['rows'],req['confirmed'],
                                    req['expected_sha256'],current)}
    if req.get('operation')=='dismiss' and set(req)=={
            'operation','item','prepared_pin','observation_pin','reason'}:
        item=disposition.pin(req['item'])
        prepared_pin=disposition.pin(req['prepared_pin'])
        observation_pin=disposition.pin(req['observation_pin'])
        reason=req['reason']
        if not isinstance(reason,str) or reason not in disposition.REASONS:
            raise ValueError('Require explicit dismissal reason')
        target=collection.canonical(root/'review-queue'/item,directory=True)
        status=audio.load_json(target/'status.json')
        if (audio.digest(status)!=prepared_pin
                or status.get('observation_sha256')!=observation_pin):
            raise ValueError('Prepared decision evidence changed')
        # Unlike detail/audio, dismissal can be recorded after media permission
        # expires. Do not reopen or disclose media; decide rechecks inventory,
        # prepared identity and the durable journal, including identical retries.
        return queue.decide(root,rows,full_pin,item=item,prepared_pin=prepared_pin,
                            action='dismiss',evidence_pin=observation_pin,reason=reason)
    raise ValueError('Unknown bounded panel request')


def main():
    try:
        raw=sys.stdin.buffer.read(drafts.MAX_BODY+1)
        if len(raw)>drafts.MAX_BODY:
            raise ValueError('Request too large')
        req=json.loads(raw)
        if len(raw)>4096 and (not isinstance(req,dict) or req.get('operation') not in ('draft-save','phonetic-save','corpus-review')):
            raise ValueError('Request too large')
        state=collection.canonical(os.environ['GOBSHITE_PANEL_STATE'],directory=True)
        if state.name!='.gobshite':
            raise ValueError('Expected daemon private state')
        if isinstance(req,dict) and req.get('operation') in ('corpus-list','corpus-detail','corpus-audio','corpus-review','corpus-review-status','corpus-overview'):
            from . import panel_pending_corpus
            path=collection.canonical(os.environ['GOBSHITE_PANEL_CORPUS'])
            if collection.overlap(path,state.parent):
                raise ValueError('Keep private corpus outside daemon workspace')
            if req['operation']=='corpus-overview':
                from . import panel_corpus_overview
                result=panel_corpus_overview.dispatch(path,req)
            elif req['operation'] in ('corpus-review','corpus-review-status'):
                from . import panel_corpus_decision
                result=panel_corpus_decision.dispatch(path,req)
            else:
                result=panel_pending_corpus.dispatch(path,req)
            print(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')))
            return 0
        doc,rows,_=collection.load(os.environ['GOBSHITE_PANEL_INVENTORY'],state)
        full_pin=disposition.pin(doc['full_analysis']['config_sha256'])
        root=collection.canonical(state/'youtube-collection',directory=True)
        manifest=None
        if isinstance(req,dict) and req.get('operation') in ('stage-status','stage-submit'):
            path=os.environ.get('GOBSHITE_PANEL_STAGE_MANIFEST')
            pin=os.environ.get('GOBSHITE_PANEL_STAGE_MANIFEST_SHA256')
            if path or pin:
                if not path or not pin:
                    raise ValueError('Incomplete host stage manifest configuration')
                manifest=staging.load_manifest(path,pin,state)
        result=dispatch(root,rows,full_pin,req,stage_manifest=manifest)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')))
    except PermissionError:
        print('Review access unavailable',file=sys.stderr)
        return 3
    except Exception:
        # No paths, provider errors, transcript or proof leakage to web logs.
        print('Review data unavailable',file=sys.stderr)
        return 2
    return 0


if __name__=='__main__':
    raise SystemExit(main())
