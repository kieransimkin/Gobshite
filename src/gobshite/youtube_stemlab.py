"""Analyse approved local YouTube audio with shared StemLab providers.

Block-local speaker clusters and ASR timing are provisional evidence. This
host-only bridge never downloads, identifies speakers or admits training data.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import wave

from . import street_interviews as street
from . import youtube_audio as audio
from .synthesis_audio import Block
from .synthesis_linguistic_coverage import cluster

SCHEMA='gobshite.youtube-stemlab-origin-analysis.v1'
CONFIG='gobshite.youtube-stemlab-origin-config.v1'
CORE_SECONDS=20
CONTEXT_SECONDS=2
MAX_BLOCKS=30
MAX_OUTPUT_BYTES=64*1024**2


def source_binding(block, obs):
    expected={'session':block.session,'native_pcm_sha256':block.pcm_sha256,
              **{k:getattr(block,k) for k in ('rate','channels','start','end','core_start','core_end')}}
    if (not isinstance(obs,dict) or obs.get('schema')!='gobshite.synthesis-acoustic-evidence.v1'
            or obs.get('training_eligible') is not False
            or any(obs.get(k)!=v for k,v in expected.items())):
        raise ValueError('Observation differs from native source block')
    shared=obs['analysis']
    asr,diar=obs['asr'],obs['diarization']
    pin=shared['wav_sha256']
    if (not isinstance(pin,str) or not audio.HEX.fullmatch(pin)
            or shared.get('rate')!=16000 or type(shared.get('frames')) is not int
            or shared['frames']<=0 or abs(shared['frames']*block.rate-block.frames*16000)>block.rate):
        raise ValueError('Invalid analysis input hash')
    for part,schema in ((asr,'gobshite.synthesis-asr-evidence.v1'),
                        (diar,'gobshite.synthesis-diarization.v1')):
        if (part.get('schema')!=schema or part.get('training_eligible') is not False
                or part.get('session')!=block.session
                or part.get('native_pcm_sha256')!=block.pcm_sha256
                or part.get('native_start')!=block.start or part.get('native_end')!=block.end
                or part.get('native_rate')!=block.rate
                or part.get('analysis_wav_sha256')!=pin
                or part.get('analysis_frames')!=shared['frames']):
            raise ValueError('ASR or diarization source binding differs')
    if (diar.get('cluster_scope')!='block-only' or diar.get('speaker_identity_verified') is not False
            or asr.get('native_channels')!=block.channels
            or asr.get('core_start')!=block.core_start or asr.get('core_end')!=block.core_end):
        raise ValueError('Invalid anonymous speaker or core binding')
    return asr,diar


def turn_chains(block, obs):
    """Group complete safe word runs; unsafe words break question/answer chains."""
    asr,diar=source_binding(block,obs)
    intervals,words=diar['intervals'],asr['words']
    if not isinstance(intervals,list) or not 1<=len(intervals)<=8000 or not isinstance(words,list) or len(words)>300:
        raise ValueError('Unbounded analysis inventory')
    cursor=block.start
    for row in intervals:
        a,b=row['start'],row['end']
        if type(a) is not int or type(b) is not int or a!=cursor or not a<b<=block.end:
            raise ValueError('Invalid diarization partition')
        cursor=b
    if cursor!=block.end:
        raise ValueError('Incomplete diarization partition')
    cursor=block.start
    for w in words:
        a,b=w['start'],w['end']
        if type(a) is not int or type(b) is not int or not cursor<=a<b<=block.end:
            raise ValueError('Invalid ASR word clock')
        cursor=b
    if asr.get('flags')!=[]:
        return [],len(words)
    chains=[]
    chain=[]
    group=[]
    labels={}
    skipped=0
    def finish_group():
        if not group:
            return
        a,b=group[0][0],group[-1][1]
        text=' '.join(x[3] for x in group)
        if len(text)>2000 or cluster(intervals,a,b) is None:
            finish_chain()
            return
        first,last=a*1000//block.rate,b*1000//block.rate
        if first<last:
            chain.append({'cluster':group[0][2],'start_ms':first,'end_ms':last,'text':text})
        group.clear()
    def finish_chain():
        if chain:
            chains.append(list(chain))
            chain.clear()
        group.clear()
    for w in words:
        a,b=w['start'],w['end']
        speaker=cluster(intervals,a,b)
        text=w.get('text')
        confidence=w.get('confidence')
        safe=(block.core_start<=a<b<=block.core_end
              and w.get('inside_core') is True and w.get('touches_block_edge') is False
              and type(confidence) in (int,float) and math.isfinite(confidence) and .8<=confidence<=1
              and isinstance(text,str) and 0<len(text.strip())<=128 and speaker is not None)
        if not safe:
            # Discard unfinished run rather than turn a partial claim into
            # an apparently complete one; do not bridge a missing word.
            skipped+=1
            finish_chain()
            continue
        label=labels.setdefault(speaker,f'cluster-b{block.core_start}-{len(labels)+1}')
        if group and (group[-1][2]!=label or a-group[-1][1]>block.rate*3//4):
            finish_group()
        group.append((a,b,label,text.strip()))
    finish_group()
    finish_chain()
    return chains,skipped


def checked_bundle(directory, *, receipt_pin, plan_path, plan_pin):
    directory=Path(directory)
    if not directory.is_absolute() or directory.resolve()!=directory or not directory.is_dir():
        raise ValueError('Require canonical private acquisition directory')
    receipt=audio.load_json(directory/'receipt.json')
    p=audio.plan(plan_path,plan_pin)
    if (receipt.get('schema')!=audio.RECEIPT or audio.digest(receipt)!=receipt_pin
            or receipt.get('plan_sha256')!=plan_pin or receipt.get('review_required') is not True
            or receipt.get('training_authorized') is not False
            or receipt['video']['id']!=p['video_id'] or receipt['video']['channel_id']!=p['channel_id']
            or receipt.get('wav_file')!='source.wav'):
        raise ValueError('Acquisition receipt differs from approved video')
    source=directory/('source.'+receipt['video']['ext'])
    wav=directory/'source.wav'
    if (receipt['video']['ext'] not in ('m4a','webm') or receipt['source_file']!=source.name
            or {x.name for x in directory.iterdir()}!={'receipt.json',source.name,wav.name}):
        raise ValueError('Unexpected acquisition inventory')
    for path,size,pin,limit in ((source,receipt['source_bytes'],receipt['source_sha256'],p['max_encoded_bytes']),
                                (wav,receipt['wav_bytes'],receipt['wav_sha256'],audio.MAX_WAV)):
        if (path.is_symlink() or not path.is_file() or type(size) is not int
                or not 0<size<=limit or path.stat().st_size!=size or audio.file_sha(path)!=pin):
            raise ValueError('Acquisition media changed')
    with wave.open(str(wav),'rb') as stream:
        rate,channels,frames=stream.getframerate(),stream.getnchannels(),stream.getnframes()
        if ((rate,channels,frames)!=(receipt['sample_rate'],receipt['channels'],receipt['frames'])
                or not 24000<=rate<=96000 or channels not in (1,2)
                or stream.getsampwidth()!=2 or stream.getcomptype()!='NONE'
                or not 3<=frames/rate<=p['max_duration_seconds']):
            raise ValueError('Native source format differs')
        h=hashlib.sha256()
        length=0
        while raw:=stream.readframes(65536):
            h.update(raw)
            length+=len(raw)
        if length!=frames*channels*2 or h.hexdigest()!=receipt['pcm_sha256']:
            raise ValueError('Native source PCM differs')
    from .youtube_source_clock import audit_projection
    audit_projection(receipt,[0,frames])
    return receipt,wav


def blocks(wav,receipt,first,limit):
    rate,channels,frames=(receipt[k] for k in ('sample_rate','channels','frames'))
    step=rate*CORE_SECONDS
    total=(frames+step-1)//step
    if type(first) is not int or not 0<=first<total or type(limit) is not int or not 1<=limit<=MAX_BLOCKS:
        raise ValueError('Require bounded video block range')
    with wave.open(str(wav),'rb') as stream:
        for i in range(first,min(total,first+limit)):
            core=i*step
            core_end=min(frames,core+step)
            start=max(0,core-rate*CONTEXT_SECONDS)
            end=min(frames,core_end+rate*CONTEXT_SECONDS)
            stream.setpos(start)
            pcm=stream.readframes(end-start)
            if len(pcm)!=(end-start)*channels*2:
                raise ValueError('Incomplete source window')
            yield Block('youtube-'+receipt['video']['id'],rate,channels,start,core,core_end,pcm)


def config(path,pin):
    obj=audio.load_json(path,64*1024)
    if (not isinstance(obj,dict) or not {'schema','device','asr','diarizer'}<=set(obj)<={'schema','device','asr','diarizer','candidate_analysis'}
            or obj['schema']!=CONFIG or audio.digest(obj)!=pin or obj['device'] not in ('cpu','cuda')
            or not isinstance(obj['asr'],dict) or set(obj['asr'])!={'model','expected_fingerprint'}
            or not isinstance(obj['diarizer'],dict) or set(obj['diarizer'])!=
            {'segmentation','embedding','segmentation_sha256','embedding_sha256','runtime_version'}):
        raise ValueError('Require pinned local StemLab analysis configuration')
    for name,keys in (('asr',('model',)),('diarizer',('segmentation','embedding'))):
        for key in keys:
            p=Path(obj[name][key])
            if not p.is_absolute() or p.resolve()!=p or p.is_symlink() or not p.exists():
                raise ValueError('Require canonical provisioned model paths')
    from .youtube_candidate_acoustics import protected_paths
    protected_paths(obj)
    return obj


def providers(cfg):
    from .synthesis_shared import PinnedASR
    from .synthesis_diarization import SherpaDiarizer
    return {'asr':PinnedASR(**cfg['asr'],device=cfg['device']),
            'diarizer':SherpaDiarizer(**cfg['diarizer'])}


def analyse(directory,output,*,receipt_pin,plan_path,plan_pin,config_path,config_pin,
            scratch,first=0,limit=MAX_BLOCKS,factory=providers,observer=None,stopping=lambda:False):
    directory,output,plan_path,config_path,scratch=map(Path,(directory,output,plan_path,config_path,scratch))
    receipt,wav=checked_bundle(directory,receipt_pin=receipt_pin,plan_path=plan_path,plan_pin=plan_pin)
    cfg=config(config_path,config_pin)
    protected=[directory,plan_path,config_path,Path(cfg['asr']['model']),
               Path(cfg['diarizer']['segmentation']),Path(cfg['diarizer']['embedding'])]
    from . import youtube_candidate_acoustics as acoustic
    protected.extend(acoustic.protected_paths(cfg))
    def overlap(a,b):
        return a.is_relative_to(b) or b.is_relative_to(a)
    if (not output.is_absolute() or output.resolve()!=output or output.exists()
            or not output.parent.is_dir() or not scratch.is_absolute() or scratch.resolve()!=scratch
            or not scratch.is_dir() or overlap(output,scratch)
            or any(overlap(p,x) for p in protected for x in (output,scratch))):
        raise ValueError('Separate new analysis output and scratch from protected inputs')
    def guard():
        if stopping():
            raise InterruptedError('YouTube analysis stopping')
        audio.plan(plan_path,plan_pin)
        if config(config_path,config_pin)!=cfg:
            raise ValueError('Analysis configuration changed')
    guard()
    if observer is None:
        from .synthesis_acoustics import observe
        observer=observe
    models=factory(cfg)
    output.mkdir(mode=0o700)
    try:
        reports=[]
        used=0
        candidate_models=None
        for block in blocks(wav,receipt,first,limit):
            guard()
            obs=observer(block,scratch_root=scratch,**models)
            chains,skipped=turn_chains(block,obs)
            if obs['asr'].get('model_fingerprint')!=cfg['asr']['expected_fingerprint']:
                raise ValueError('ASR evidence differs from configured model pin')
            entries=[]
            for turns in chains:
                inventory={'schema':street.TURNS,'receipt_sha256':receipt_pin,
                           'wav_sha256':receipt['wav_sha256'],'turns':turns}
                result=street.leads(receipt,inventory,receipt_pin=receipt_pin,
                                    turns_pin=audio.digest(inventory))
                entries.append({'inventory':inventory,'report':result})
            from .youtube_speaker_candidates import propose
            candidates=propose(block,obs,entries,receipt_pin=receipt_pin)
            if candidates['rows'] and candidate_models is None:
                guard()
                candidate_models=acoustic.providers(cfg)
            measurements=acoustic.measure(block,candidates,cfg,candidate_models or {},
                                          scratch=scratch,guard=guard) if candidates['rows'] else {
                'schema':acoustic.SCHEMA,'proposal_sha256':audio.digest(candidates),
                'rows':[],'training_authorized':False}
            row={'candidate_acoustics':measurements,'speaker_candidates':candidates,'observation':obs,'observation_sha256':audio.digest(obs),
                 'skipped_unsafe_words':skipped,'chains':entries}
            raw=json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
            used+=len(raw)
            if used>MAX_OUTPUT_BYTES:
                raise ValueError('Analysis evidence exceeds bounded output budget')
            name=f'block-{block.core_start}.json'
            (output/name).write_bytes(raw)
            reports.append({'file':name,'sha256':hashlib.sha256(raw).hexdigest(),
                            'core_frames':[block.core_start,block.core_end],
                            'origin_leads':sum(len(e['report']['speaker_origin_leads']) for e in entries)})
        guard()
        checked_bundle(directory,receipt_pin=receipt_pin,plan_path=plan_path,plan_pin=plan_pin)
        total=(receipt['frames']+receipt['sample_rate']*CORE_SECONDS-1)//(receipt['sample_rate']*CORE_SECONDS)
        result={'schema':SCHEMA,'receipt_sha256':receipt_pin,'plan_sha256':plan_pin,
                'config_sha256':config_pin,'first_block':first,'total_blocks':total,
                'title_filming_location_lead':street.title_place(receipt['video']['title']),
                'next_block':first+len(reports) if first+len(reports)<total else None,
                'blocks':reports,'review_required':True,'training_authorized':False}
        (output/'manifest.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n',encoding='utf-8')
        return result
    except BaseException:
        shutil.rmtree(output)
        raise


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('directory','output','plan','config','scratch'):
        p.add_argument('--'+name,type=Path,required=True)
    for name in ('receipt','plan','config'):
        p.add_argument('--'+name+'-sha256',required=True)
    p.add_argument('--first-block',type=int,default=0)
    p.add_argument('--limit',type=int,default=MAX_BLOCKS)
    a=p.parse_args()
    result=analyse(a.directory,a.output,receipt_pin=a.receipt_sha256,plan_path=a.plan,
                   plan_pin=a.plan_sha256,config_path=a.config,config_pin=a.config_sha256,
                   scratch=a.scratch,first=a.first_block,limit=a.limit)
    print(json.dumps({'manifest_sha256':audio.digest(result),'blocks':len(result['blocks']),
                      'next_block':result['next_block']}))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
