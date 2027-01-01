"""Host-selected DECTE independent listening task, no client filesystem paths."""
import base64
import io
import json
import os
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


def dispatch(config,pin,req):
    path,cfg=load(config,pin)
    require(isinstance(req,dict),'Invalid request')
    op=req.get('operation')
    expected={'operation'} if op=='decte-task' else {'operation','package_sha256'}
    if op=='decte-submit':
        expected.add('annotation')
    require(op in ('decte-task','decte-detail','decte-audio','decte-submit')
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
