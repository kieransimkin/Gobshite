"""Host-selected DECTE independent listening task, no client filesystem paths."""
import base64
import io
import json
import os
import re
from pathlib import Path
import sys
import wave
from array import array

from . import decte_native_review as review
from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from . import synthesis_qualification as q
from .dataset import write_jsonl

SCHEMA='gobshite.decte-panel-task.v1'
MAX_BODY=256*1024
MAX_WAV=8*1024**2
require=manager.require


def load(config,pin):
    path,cfg=review.pinned(config,pin,65536)
    require(isinstance(cfg,dict) and set(cfg)=={'schema','acknowledge_source_terms','xml',
            'audio','alignment','receipt','package','output_root','alignment_sha256',
            'analysis_sha256','package_sha256'} and cfg['schema']==SCHEMA
            and cfg['acknowledge_source_terms'] is True,'Require an explicitly authorized host task')
    for key in ('xml','audio','alignment','receipt'):
        cfg[key]=manager.canonical(cfg[key])
    for key in ('package','output_root'):
        cfg[key]=manager.canonical(cfg[key],directory=True)
    require(not any(manager.overlap(cfg['output_root'],p) for p in
                    (path,cfg['xml'],cfg['audio'],cfg['alignment'],cfg['receipt'],cfg['package'])),
            'Separate private review writer from inputs')
    for key in ('alignment_sha256','analysis_sha256','package_sha256'):
        q.sha(cfg[key])
    return path,cfg


def replay(cfg):
    pkg=cfg['package']
    _,meta=review.pinned(pkg/'package.json',cfg['package_sha256'],review.analysis.MAX_RECEIPT)
    require(isinstance(meta,dict) and meta.get('schema')==review.PACKAGE,'Invalid listening package')
    expected,pcm,hypothesis,_,unchanged=review.source(cfg['xml'],cfg['audio'],cfg['alignment'],cfg['receipt'],
        alignment_sha256=cfg['alignment_sha256'],analysis_sha256=cfg['analysis_sha256'],
        interval_index=meta['interval_index'],proposal_index=meta['proposal_index'])
    wav=manager.canonical(pkg/'clip.wav')
    with wav.open('rb') as stream:
        data=stream.read(MAX_WAV+1)
    require(44<=len(data)<=MAX_WAV,'Review WAV outside panel budget')
    expected['wav_sha256']=cv.sha(data)
    require(meta==expected,'Listening package differs from source replay')
    with wave.open(io.BytesIO(data),'rb') as reader:
        require(reader.getcomptype()=='NONE' and reader.getsampwidth()==2
                and (reader.getframerate(),reader.getnchannels(),reader.getnframes())==
                    (meta['source']['rate'],meta['source']['channels'],meta['end']-meta['start'])
                and reader.readframes(reader.getnframes())==pcm,'Listening audio differs')
    unchanged()
    require(cv.file_sha(pkg/'package.json')==cfg['package_sha256']
            and cv.file_sha(wav)==meta['wav_sha256'],'Listening package changed')
    return meta,data,hypothesis


def waveform(data):
    with wave.open(io.BytesIO(data),'rb') as audio:
        frames,channels=audio.getnframes(),audio.getnchannels()
        step=max(1,(frames+511)//512)
        out=[]
        for start in range(0,frames,step):
            count=min(step,frames-start)
            pcm=array('h',audio.readframes(count))
            if sys.byteorder!='little':
                pcm.byteswap()
            require(len(pcm)==count*channels,'Truncated waveform')
            out.append([min(pcm)/32768,max(pcm)/32768])
        return out


DRAFT='gobshite.decte-panel-draft.v1'


def draft_annotation(draft,meta,hypothesis,package_pin):
    require(isinstance(draft,dict) and set(draft)=={'schema','package_sha256','words','decision','evidence','pending'}
            and draft['schema']==DRAFT and draft['package_sha256']==package_pin
            and isinstance(draft['words'],list) and len(draft['words'])<=500
            and draft['decision'] in ('','usable-for-further-review','reject','uncertain')
            and isinstance(draft['evidence'],str) and len(draft['evidence'])<=64
            and type(draft['pending']) is bool,'Invalid package-bound draft')
    for row in draft['words']:
        require(isinstance(row,dict) and set(row)=={'text','start','end'}
                and isinstance(row['text'],str) and len(row['text'])<=100
                and not re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff]',row['text'])
                and all(isinstance(row[k],str) and re.fullmatch(r'[0-9]{0,15}',row[k])
                        for k in ('start','end')),'Invalid draft word')
    if not draft['pending']:
        return None
    require(all(row['start'] and row['end'] for row in draft['words']),'Incomplete submission intent')
    annotation={'schema':review.ANNOTATION,'package_sha256':package_pin,
                'listening_evidence_sha256':draft['evidence'],'independent_of_asr':True,
                'decision':draft['decision'],'words':[{**row,'start':int(row['start']),
                                                       'end':int(row['end'])} for row in draft['words']]}
    review.reference_receipt(meta,annotation,hypothesis,package_sha256=package_pin,
                             annotation_sha256=cv.sha(encoded(annotation)))
    return annotation


def encoded(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True)+'\n').encode()


def exists(path):
    return path.exists() or path.is_symlink() or path.is_junction()


def read_local(path,limit):
    if not exists(path):
        return None,None
    path=manager.canonical(path)
    with path.open('rb') as stream:
        raw=stream.read(limit+1)
    require(0<len(raw)<=limit,'Stored review evidence outside budget')
    pin=cv.sha(raw)
    _,obj=review.pinned(path,pin,limit)
    return pin,obj


def review_state(cfg,meta,hypothesis):
    root=cfg['output_root']
    pin=cfg['package_sha256']
    draft_pin,draft=read_local(root/(pin+'.draft.json'),MAX_BODY)
    intent=draft_annotation(draft,meta,hypothesis,pin) if draft is not None else None
    annotation_pin,annotation=read_local(root/(pin+'.annotation.json'),review.MAX_ANNOTATION)
    receipt_pin,receipt=read_local(root/(pin+'.review.json'),65536)
    require(all((p is None)==(v is None) for p,v in ((draft_pin,draft),
                (annotation_pin,annotation),(receipt_pin,receipt)))
            and (receipt is None or annotation is not None),'Invalid or orphan review evidence')
    if annotation is not None:
        expected=review.reference_receipt(meta,annotation,hypothesis,package_sha256=pin,
                                         annotation_sha256=annotation_pin)
        require(intent is None or intent==annotation,'Stored submission intent conflicts')
        require(receipt is None or receipt==expected,'Stored review receipt differs')
        intent=annotation
    return {'package_sha256':pin,'draft_sha256':draft_pin,'draft':draft,
            'annotation':intent,'receipt':None if receipt is None else {
                'package_sha256':pin,'annotation_sha256':annotation_pin,'review_sha256':receipt_pin,
                'decision':receipt['decision'],'reference_words':receipt['reference_words'],
                'training_authorized':False},'training_authorized':False}


def dispatch(config,pin,req):
    path,cfg=load(config,pin)
    require(isinstance(req,dict),'Invalid request')
    op=req.get('operation')
    expected={'operation'} if op=='decte-task' else {'operation','package_sha256'}
    if op=='decte-submit':
        expected.add('annotation')
    if op=='decte-draft-save':
        expected.update(('draft','expected_sha256'))
    require(op in ('decte-task','decte-detail','decte-audio','decte-submit','decte-draft-load','decte-draft-save')
            and set(req)==expected and (op=='decte-task' or req['package_sha256']==cfg['package_sha256']),
            'Unknown or stale task request')
    meta,data,hypothesis=replay(cfg)
    def guard():
        require(cv.file_sha(path)==pin,'Host review task changed')
    guard()
    if op=='decte-audio':
        return {'wav_base64':base64.b64encode(data).decode('ascii')}
    if op in ('decte-task','decte-detail'):
        result={'package_sha256':cfg['package_sha256'],'wav_sha256':meta['wav_sha256'],
                'rate':meta['source']['rate'],'channels':meta['source']['channels'],
                'start':meta['start'],'end':meta['end'],'frames':meta['end']-meta['start'],
                'training_authorized':False}
        if op=='decte-detail':
            result['waveform']=waveform(data)
        guard()
        return result
    # Serialize draft revisions and final submissions across bridge processes.
    from .daemon import Lease
    lock=manager.canonical(cfg['output_root']/(cfg['package_sha256']+'.lock'),missing=True)
    with Lease(lock):
        guard()
        state=review_state(cfg,meta,hypothesis)
        if op=='decte-draft-load':
            return state
        if op=='decte-draft-save':
            if req['expected_sha256'] is not None:
                q.sha(req['expected_sha256'])
            draft=req['draft']
            draft_annotation(draft,meta,hypothesis,cfg['package_sha256'])
            raw=encoded(draft)
            require(len(raw)<=MAX_BODY,'Draft exceeds byte budget')
            desired=cv.sha(raw)
            if desired==state['draft_sha256']:
                require(state['draft']==draft,'Draft digest differs')
                return state
            require(state['annotation'] is None and state['receipt'] is None
                    and req['expected_sha256']==state['draft_sha256'],'Stale or locked draft revision')
            guard()
            write_jsonl(cfg['output_root']/(cfg['package_sha256']+'.draft.json'),[draft],
                        overwrite=state['draft_sha256'] is not None)
            saved=review_state(cfg,meta,hypothesis)
            require(saved['draft_sha256']==desired,'Draft write differs')
            guard()
            return saved
        require(state['annotation'] is None or state['annotation']==req['annotation'],
                'Submission differs from stored intent')
        ref=req['annotation']
        # Compute the exact bytes the existing atomic JSONL writer will publish.
        raw=(json.dumps(ref,ensure_ascii=False,sort_keys=True)+'\n').encode()
        require(len(raw)<=review.MAX_ANNOTATION,'Annotation outside budget')
        ref_pin=cv.sha(raw)
        receipt=review.reference_receipt(meta,ref,hypothesis,
            package_sha256=cfg['package_sha256'],annotation_sha256=ref_pin)
        root=cfg['output_root']
        annotation=root/(cfg['package_sha256']+'.annotation.json')
        output=root/(cfg['package_sha256']+'.review.json')
        guard()
        # A single immutable decision per task; identical retries can finish an
        # interrupted write. Never silently replace a different annotation.
        if annotation.exists() or annotation.is_symlink():
            _,prior=review.pinned(annotation,ref_pin,review.MAX_ANNOTATION)
            require(prior==ref,'Conflicting submitted annotation')
        else:
            write_jsonl(annotation,[ref])
        if output.exists() or output.is_symlink():
            output=manager.canonical(output)
            require(cv.read_json(output,65536)==receipt,'Conflicting review receipt')
        else:
            saved=review.review(cfg['xml'],cfg['audio'],cfg['alignment'],cfg['receipt'],
                cfg['package'],annotation,output,alignment_sha256=cfg['alignment_sha256'],
                analysis_sha256=cfg['analysis_sha256'],package_sha256=cfg['package_sha256'],
                annotation_sha256=ref_pin,acknowledge=True)
            require(saved==receipt,'Review receipt replay differs')
        guard()
        return {'package_sha256':cfg['package_sha256'],'annotation_sha256':ref_pin,
                'review_sha256':cv.file_sha(output),'decision':receipt['decision'],
                'reference_words':receipt['reference_words'],'training_authorized':False}
    

def main():
    try:
        raw=sys.stdin.buffer.read(MAX_BODY+1)
        require(len(raw)<=MAX_BODY,'Request too large')
        req=json.loads(raw)
        result=dispatch(os.environ['GOBSHITE_PANEL_DECTE_TASK'],
                        os.environ['GOBSHITE_PANEL_DECTE_TASK_SHA256'],req)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')))
        return 0
    except Exception:
        print('DECTE review unavailable',file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
