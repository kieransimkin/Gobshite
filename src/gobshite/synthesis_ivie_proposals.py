"""Local ASR timing proposals for development, not independent reference labels."""
import argparse
from collections import Counter
import hashlib
import io
import json
import math
from pathlib import Path
import shutil
import tempfile
import wave

from . import synthesis_ivie_review as review
from . import synthesis_ivie_preflight as pre
from . import synthesis_ivie_search as search
from . import synthesis_prominence_benchmark as bench
from .synthesis_audio import Block, _write_wave, analysis_copy, wav_info
from .synthesis_shared import PinnedASR

SCHEMA='gobshite.ivie-provisional-timing.v1'
MAX_BLOCKS=128


def blocks(task, data):
    clock=search.validate('wav',data)
    if any(task.get(k)!=v for k,v in clock.items()):
        raise ValueError('Task audio clock differs')
    rate,channels,frames=(clock[k] for k in ('rate','channels','frames'))
    with wave.open(io.BytesIO(data),'rb') as stream:
        pcm=stream.readframes(frames)
    width=channels*2
    for first in range(0,frames,20*rate):
        last=min(frames,first+20*rate)
        a,b=max(0,first-2*rate),min(frames,last+2*rate)
        yield Block(task['task_id'],rate,channels,a,first,last,pcm[a*width:b*width])


def candidates(block,receipt,model_pin,analysis_pin,device):
    expected=dict(session=block.session,native_pcm_sha256=block.pcm_sha256,
        native_rate=block.rate,native_channels=block.channels,native_start=block.start,
        native_end=block.end,core_start=block.core_start,core_end=block.core_end,
        model_fingerprint=model_pin,analysis_wav_sha256=analysis_pin,device=device,
        schema='gobshite.synthesis-asr-evidence.v1',training_eligible=False,
        independent_alignment_verified=False)
    if (any(receipt.get(k)!=v for k,v in expected.items())
            or receipt.get('training_eligible') is not False
            or receipt.get('independent_alignment_verified') is not False):
        raise ValueError('ASR proposal binding differs')
    rows=receipt['words']
    flags=receipt['flags']
    if (not isinstance(rows,list) or len(rows)>1000 or not isinstance(flags,list)
            or len(flags)>100 or any(not isinstance(f,str) or len(f)>100 for f in flags)):
        raise ValueError('Invalid bounded ASR proposal')
    if flags:
        return [],'flagged-asr'
    result=[]
    previous=block.start
    for w in rows:
        a,b=w['start'],w['end']
        conf=w['confidence']
        if (type(a) is not int or type(b) is not int or not previous<=a<b<=block.end
                or type(conf) not in (int,float) or not math.isfinite(conf)
                or not 0<=conf<=1 or type(w['inside_core']) is not bool
                or type(w['touches_block_edge']) is not bool):
            return [],'ambiguous-word-clock'
        previous=b
        if w['inside_core']!=(block.core_start<=a<b<=block.core_end):
            raise ValueError('ASR core ownership differs')
        if w['touches_block_edge'] or not w['inside_core'] or conf<.8:
            continue
        text=w['text']
        if not isinstance(text,str) or not 1<=len(text.strip())<=300:
            raise ValueError('Invalid bounded ASR word')
        result.append(dict(start=a,end=b,text=text,confidence=conf))
    return result,'proposed' if result else 'no-safe-words'


def propose(packet_root,packet_name,output_root,*,model,model_sha256,device,
            executable=None,converter=analysis_copy):
    packet_root,output_root=review.directory(packet_root),review.directory(output_root)
    if (packet_root.is_relative_to(output_root) or output_root.is_relative_to(packet_root)
            or not Path(model).is_absolute() or output_root.is_relative_to(Path(model).resolve())
            or Path(model).resolve().is_relative_to(output_root)):
        raise ValueError('Keep proposal output, model and blind review packet separate')
    packet=review.read_pinned(packet_root,packet_name,'timing-packet')
    if packet['schema']!=review.PACKET or packet['training_authorized'] is not False:
        raise ValueError('Unexpected timing packet')
    tasks=packet['tasks']
    if not isinstance(tasks,list) or len(tasks)>32:
        raise ValueError('Bound task inventory')
    provider=PinnedASR(model,device=device,expected_fingerprint=bench.pin(model_sha256))
    seen=set()
    total=0
    block_count=0
    results=[]
    for task in tasks:
        ident=bench.pin(task['task_id'])
        if ident in seen or task['audio']!=ident+'.wav':
            raise ValueError('Duplicate or invalid task audio')
        seen.add(ident)
        data=pre.read(packet_root,task['audio'],min(search.MAX_AUDIO,search.MAX_TOTAL-total))
        if data is None or hashlib.sha256(data).hexdigest()!=bench.pin(task['audio_sha256']):
            raise ValueError('Task audio missing or changed')
        total+=len(data)
        windows=[]
        for block in blocks(task,data):
            block_count+=1
            if block_count>MAX_BLOCKS:
                raise ValueError('Proposal block budget exceeded')
            with tempfile.TemporaryDirectory(prefix='.ivie-asr-',dir=output_root) as tmp:
                native,analysis=Path(tmp)/'native.wav',Path(tmp)/'analysis.wav'
                _write_wave(native,block.pcm,block.rate,block.channels)
                if (block.rate,block.channels)==(16000,1):
                    analysis=native
                else:
                    exe=executable or shutil.which('ffmpeg')
                    if not exe:
                        raise FileNotFoundError('FFmpeg required for analysis copy')
                    converter(native,analysis,exe)
                rate,channels,frames=wav_info(analysis)
                if (rate,channels)!=(16000,1) or abs(frames*block.rate-block.frames*16000)>block.rate:
                    raise ValueError('Invalid analysis copy clock')
                pin=hashlib.sha256(analysis.read_bytes()).hexdigest()
                receipt=provider.score(block,analysis)
                if hashlib.sha256(analysis.read_bytes()).hexdigest()!=pin:
                    raise ValueError('Analysis input changed')
                words,status=candidates(block,receipt,model_sha256,pin,device)
                windows.append(dict(start=block.start,end=block.end,
                    core_start=block.core_start,core_end=block.core_end,
                    native_pcm_sha256=block.pcm_sha256,analysis_wav_sha256=pin,
                    asr_receipt_sha256=bench.digest(receipt),
                    stemlab_version=receipt['stemlab_version'],status=status,words=words))
        results.append(dict(task_id=ident,audio_sha256=task['audio_sha256'],
                            windows=windows))
    report=dict(schema=SCHEMA,packet_sha256=bench.digest(packet),model_sha256=model_sha256,
        device=device,tasks=results,independent_alignment_verified=False,
        reference_eligible=False,training_authorized=False)
    name=review.write_pinned(output_root,'timing-proposals',report)
    search.store(output_root/'IVIE-TERMS.txt',search.NOTICE.encode('utf-8'))
    return dict(proposals=name,tasks=len(results),blocks=block_count,
        status_counts=dict(Counter(w['status'] for t in results for w in t['windows'])),
        independent_alignment_verified=False,reference_eligible=False,training_authorized=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packet_directory')
    parser.add_argument('packet')
    parser.add_argument('proposal_directory')
    parser.add_argument('--model',required=True)
    parser.add_argument('--model-sha256',required=True)
    parser.add_argument('--device',choices=('cpu','cuda'),required=True)
    args=parser.parse_args()
    print(json.dumps(propose(args.packet_directory,args.packet,args.proposal_directory,
        model=args.model,model_sha256=args.model_sha256,device=args.device),indent=2,sort_keys=True))


if __name__=='__main__':
    main()
