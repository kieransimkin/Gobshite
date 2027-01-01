"""Bounded authenticated-panel backend for a single blinded IViE packet.

Host configuration selects the packet. Browser requests never contain paths.
"""
import base64
import io
import json
import os
from pathlib import Path
import sys
import wave

from . import synthesis_ivie_review as review
from . import synthesis_ivie_preflight as pre
from . import synthesis_ivie_search as search
from . import synthesis_ivie_submission as submission
from . import synthesis_prominence_benchmark as bench

MAX_BODY=256*1024
MAX_WAV=8*1024**2


def load(root,name):
    root=review.directory(root)
    packet=review.read_pinned(root,name,'timing-packet')
    if (packet['schema']!=review.PACKET or packet['training_authorized'] is not False
            or not isinstance(packet['tasks'],list) or len(packet['tasks'])>32):
        raise ValueError('Unexpected blind review packet')
    tasks={}
    for task in packet['tasks']:
        ident=bench.pin(task['task_id'])
        if (ident in tasks or task['audio']!=ident+'.wav'
                or set(task)-{'task_id','audio','audio_sha256','rate','channels','frames',
                              'transcript','transcript_sha256'}
                or ('transcript' in task)!=('transcript_sha256' in task)):
            raise ValueError('Invalid blind task')
        bench.pin(task['audio_sha256'])
        if 'transcript' in task:
            if task['transcript']!=ident+'.transcript':
                raise ValueError('Invalid transcript binding')
            bench.pin(task['transcript_sha256'])
        tasks[ident]=task
    return root,packet,tasks


def pinned(root,name,pin,limit):
    data=pre.read(root,name,limit)
    if data is None or review.sha(data)!=bench.pin(pin):
        raise ValueError('Blind task asset missing or changed')
    return data


def summary(task):
    return {k:task[k] for k in ('task_id','audio_sha256','rate','channels','frames')}


def verified_wav(root,task):
    wav=pinned(root,task['audio'],task['audio_sha256'],MAX_WAV)
    if any(task[k]!=v for k,v in search.validate('wav',wav).items()):
        raise ValueError('Blind task clock differs')
    return wav


def envelope(data):
    from array import array
    with wave.open(io.BytesIO(data),'rb') as audio:
        frames,channels=audio.getnframes(),audio.getnchannels()
        step=max(1,(frames+511)//512)
        result=[]
        for start in range(0,frames,step):
            pcm=array('h',audio.readframes(min(step,frames-start)))
            if sys.byteorder!='little':
                pcm.byteswap()
            if len(pcm)!=min(step,frames-start)*channels:
                raise ValueError('Truncated blind waveform')
            result.append([min(pcm)/32768,max(pcm)/32768])
    return result


def dispatch(root,name,req):
    root,packet,tasks=load(root,name)
    pin=bench.digest(packet)
    if not isinstance(req,dict):
        raise ValueError('Invalid request')
    op=req.get('operation')
    if op=='ivie-packet' and set(req)=={'operation'}:
        return dict(packet_sha256=pin,tasks=[summary(t) for t in tasks.values()],
                    training_authorized=False)
    if req.get('packet_sha256')!=pin:
        raise ValueError('Blind packet changed')
    if op in ('ivie-detail','ivie-audio') and set(req)=={'operation','packet_sha256','task_id'}:
        task=tasks[bench.pin(req['task_id'])]
        data=verified_wav(root,task)
        if op=='ivie-audio':
            return {'wav_base64':base64.b64encode(data).decode('ascii')}
        transcript=None
        if 'transcript' in task:
            transcript=pinned(root,task['transcript'],task['transcript_sha256'],
                              search.MAX_LABEL).decode('utf-8-sig')
            if len(transcript)>100000:
                raise ValueError('Transcript exceeds panel bound')
        return dict(**summary(task),packet_sha256=pin,waveform=envelope(data),
                    transcript=transcript,training_authorized=False)
    if op=='ivie-submit' and set(req)=={'operation','packet_sha256','submission'}:
        value=req['submission']
        if (not isinstance(value,dict) or set(value)!={'schema','packet_sha256',
                'training_authorized','independence_evidence','tasks'}):
            raise ValueError('Unexpected submission fields')
        for row in value['tasks']:
            keys={'task_id','audio_sha256','status','clips'}
            if row['status']=='unusable':
                keys.add('reason')
            if set(row)!=keys or any(set(c)!={'start','end','spans'} for c in row['clips']):
                raise ValueError('Unexpected timing review fields')
        return submission.accept(root,name,value)
    raise ValueError('Unknown bounded IViE request')


def main():
    try:
        raw=sys.stdin.buffer.read(MAX_BODY+1)
        if len(raw)>MAX_BODY:
            raise ValueError('Request too large')
        req=json.loads(raw)
        result=dispatch(os.environ['GOBSHITE_PANEL_IVIE_ROOT'],
                        os.environ['GOBSHITE_PANEL_IVIE_PACKET'],req)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')))
        return 0
    except Exception:
        print('IViE review unavailable',file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
