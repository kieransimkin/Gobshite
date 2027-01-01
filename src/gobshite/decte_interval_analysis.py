"""Bounded, local DECTE native-clock analysis for research review.

Publisher interval text and shared StemLab hypotheses are separate evidence.
Anonymous clusters are block-local, not publisher participants. No clip export.
"""
import argparse
import json
import math
from pathlib import Path
import wave

from . import decte_alignment_import as decte
from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from . import synthesis_acoustics as acoustics
from . import synthesis_audio as native
from . import synthesis_qualification as q
from .dataset import write_jsonl

SCHEMA='gobshite.decte-interval-analysis.v1'
MAX_BATCH=5
MAX_RECEIPT=16*1024**2
require=manager.require


def proposals(block,observation):
    """Only suggest word-bounded passages within one detected speaker region.

    Do not map publisher text to words or claim isolation or alignment.
    No-activity intervals are not verified silence.
    """
    asr=observation['asr']
    diar=observation['diarization']
    if asr['flags']:
        return []
    words=asr['words']
    require(isinstance(words,list) and len(words)<=300,'Invalid bounded ASR words')
    last=block.start
    for word in words:
        a,b=word['start'],word['end']
        require(type(a) is int and type(b) is int and last<=a<b<=block.end
                and type(word['confidence']) in (int,float)
                and math.isfinite(word['confidence']) and 0<=word['confidence']<=1,
                'Invalid native ASR word clock')
        last=b
    result=[]
    for interval in diar['intervals']:
        if interval['activity']!='single-cluster-detected':
            continue
        group=[]
        def emit():
            if group:
                first=words[group[0][0]]['start']
                end=words[group[-1][0]]['end']
                if 3*block.rate<=end-first<=20*block.rate:
                    overlapping=[r for r in observation['events']['intervals']
                                 if r['start']<end and r['end']>first]
                    if not overlapping or any(r['scores']['Speech']<.65 or
                            max(r['scores']['Music'],r['scores']['Singing'])>.20 for r in overlapping):
                        return
                    result.append({'start':first,'end':end,'word_indices':[i for i,_ in group],
                        'anonymous_cluster':interval['speakers'][0],
                        'pcm_sha256':cv.sha(block.slice(first,end)),
                        'speaker_verified':False,'alignment_verified':False,
                        'training_eligible':False})
        for i,word in enumerate(words):
            a,b=word['start'],word['end']
            if not (interval['start']<=a<b<=interval['end']):
                continue
            if (not word['inside_core'] or word['touches_block_edge'] or word['confidence']<.65):
                emit()
                group=[]
                continue
            if group and (a-words[group[-1][0]]['end']>=block.rate//4
                          or b-words[group[0][0]]['start']>20*block.rate):
                emit()
                group=[]
            group.append((i,a))
        emit()
    return result


def validate_observation(block,obs):
    require(isinstance(obs,dict) and obs.get('schema')==acoustics.SCHEMA
            and obs.get('session')==block.session
            and obs.get('native_pcm_sha256')==block.pcm_sha256
            and all(obs.get(k)==getattr(block,k) for k in
                    ('rate','channels','start','end','core_start','core_end'))
            and obs.get('training_eligible') is False
            and all(isinstance(obs.get(k),dict) for k in ('analysis','events','asr','diarization')),
            'Shared analysis does not bind the native block')
    analysis_pin=q.sha(obs['analysis']['wav_sha256'])
    for key in ('asr','diarization'):
        evidence=obs[key]
        require(evidence.get('native_pcm_sha256')==block.pcm_sha256
                and evidence.get('session')==block.session
                and evidence.get('native_start')==block.start
                and evidence.get('native_end')==block.end
                and evidence.get('analysis_wav_sha256')==analysis_pin
                and evidence.get('training_eligible') is False,
                'Shared evidence clock or input differs')
    quality=obs.get('quality')
    if quality is not None:
        from .synthesis_quality import SCHEMA as QUALITY_SCHEMA
        require(isinstance(quality,dict) and quality.get('schema')==QUALITY_SCHEMA
                and quality.get('session')==block.session
                and quality.get('native_pcm_sha256')==block.pcm_sha256
                and quality.get('native_start')==block.start and quality.get('native_end')==block.end
                and quality.get('native_rate')==block.rate
                and quality.get('analysis_wav_sha256')==analysis_pin
                and quality.get('calibrated_quality_verified') is False
                and quality.get('training_eligible') is False
                and quality.get('status') in ('estimated','insufficient-context')
                and isinstance(quality.get('intervals'),list) and len(quality['intervals'])<=100
                and bool(quality['intervals'])==(quality['status']=='estimated'),
                'Quality observations do not bind the shared input')
        for row in quality['intervals']:
            require(type(row['start']) is int and type(row['end']) is int
                    and block.start<=row['start']<row['end']<=block.end,
                    'Quality context outside native block')
    cursor=block.start
    for interval in obs['events']['intervals']:
        require(type(interval['start']) is int and type(interval['end']) is int
                and interval['start']==cursor<interval['end']<=block.end
                and set(interval['scores'])=={'Speech','Music','Singing'}
                and all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=1
                        for v in interval['scores'].values()),'Invalid speech-event partition')
        cursor=interval['end']
    require(cursor==block.end,'Incomplete speech-event coverage')
    cursor=block.start
    for interval in obs['diarization']['intervals']:
        require(type(interval['start']) is int and type(interval['end']) is int
                and interval['start']==cursor<interval['end']<=block.end
                and interval['activity'] in ('single-cluster-detected','overlap-detected','no-activity-detected')
                and isinstance(interval['speakers'],list)
                and (len(interval['speakers'])==1 if interval['activity']=='single-cluster-detected'
                     else len(interval['speakers'])>1 if interval['activity']=='overlap-detected'
                     else not interval['speakers']),
                'Invalid diarization partition')
        cursor=interval['end']
    require(cursor==block.end,'Incomplete diarization coverage')


def analyse(xml,audio,alignment,output,*,alignment_sha256,indices,scratch_root,
            events,asr,diarizer,quality=None,acknowledge=False,progress=None,observer=acoustics.observe,
            provider_config=None,provider_config_sha256=None):
    if acknowledge is not True:
        raise PermissionError('Explicit authorized local analysis required')
    require(all(x is not None for x in (events,asr,diarizer)),'Require all shared local analysis providers')
    require(isinstance(indices,list) and 1<=len(indices)<=MAX_BATCH
            and all(type(i) is int and i>=0 for i in indices)
            and indices==sorted(set(indices)),'Require sorted distinct bounded interval indices')
    xml,audio,alignment=map(manager.canonical,(xml,audio,alignment))
    output=manager.canonical(output,missing=True)
    scratch_root=manager.canonical(scratch_root,directory=True)
    require(len({xml,audio,alignment,output})==4 and not output.exists()
            and not any(manager.overlap(scratch_root,p) for p in (xml,audio,alignment,output))
            and audio.suffix.lower()=='.wav' and 0<audio.stat().st_size<=decte.MAX_AUDIO
            and 0<xml.stat().st_size<=decte.MAX_XML,'Separate bounded native WAV, TEI, alignment and writers')
    require((provider_config is None)==(provider_config_sha256 is None),'Pair provider configuration and digest')
    if provider_config is not None:
        provider_config=manager.canonical(provider_config)
        require(provider_config not in (xml,audio,alignment,output)
                and not manager.overlap(scratch_root,provider_config),'Separate provider configuration from writers')
        q.sha(provider_config_sha256)
    q.sha(alignment_sha256)
    require(cv.file_sha(alignment)==alignment_sha256,'Alignment manifest digest differs')
    doc=cv.read_json(alignment,MAX_RECEIPT)
    require(doc.get('schema')==decte.SCHEMA and doc.get('publisher')==decte.SOURCE
            and doc.get('training_authorized') is False and doc.get('training_eligible') is False
            and isinstance(doc.get('interview'),str) and decte.INTERVIEW.fullmatch(doc['interview']),
            'Invalid DECTE alignment manifest')
    def guard():
        require(cv.file_sha(xml)==q.sha(doc['tei_sha256'])
                and cv.file_sha(audio)==q.sha(doc['audio_sha256'])
                and cv.file_sha(alignment)==alignment_sha256
                and (provider_config is None or cv.file_sha(provider_config)==provider_config_sha256),
                'Local interview evidence changed')
    with native.activity('Checking pinned DECTE input evidence',progress):
        guard()
    with xml.open('rb') as stream:
        parsed=decte.parse(stream.read(decte.MAX_XML+1),interview=doc['interview'])
    require(all(doc.get(k)==v for k,v in parsed.items()),'Alignment transcript replay differs')
    require(indices[-1]<len(parsed['intervals']),'Interval index outside publisher alignment')
    results=[]
    session='decte-'+doc['audio_sha256']
    with wave.open(str(audio),'rb') as wav:
        rate,channels,frames=wav.getframerate(),wav.getnchannels(),wav.getnframes()
        require(wav.getsampwidth()==2 and wav.getcomptype()=='NONE'
                and 8000<=rate<=96000 and channels in (1,2) and frames>0,
                'Require native mono/stereo PCM16 WAV')
        for index in indices:
            if progress:
                progress(f'Analysing DECTE publisher interval {len(results)+1}/{len(indices)}')
            row=parsed['intervals'][index]
            start,end=row['start_ms']*rate//1000,row['end_ms']*rate//1000
            require(0<=start<end<=frames and end-start<=30*rate,'Publisher interval outside bounded WAV')
            wav.setpos(start)
            pcm=wav.readframes(end-start)
            require(len(pcm)==(end-start)*channels*2,'Truncated native source interval')
            block=native.Block(session,rate,channels,start,start,end,pcm)
            obs=observer(block,scratch_root=scratch_root,events=events,asr=asr,
                         diarizer=diarizer,quality=quality,progress=progress)
            validate_observation(block,obs)
            require(quality is None or isinstance(obs.get('quality'),dict),
                    'Requested quality evidence missing')
            results.append({'interval_index':index,'publisher_interval_sha256':q.digest(row),
                'publisher_speaker_count':row['speaker_count'],'publisher_flags':row['flags'],
                'observation':obs,'observation_sha256':q.digest(obs),
                'proposals':proposals(block,obs),'review':'pending-research',
                'training_eligible':False})
    report={'schema':SCHEMA,'publisher':decte.SOURCE,'alignment_sha256':alignment_sha256,
            'audio_sha256':doc['audio_sha256'],'tei_sha256':doc['tei_sha256'],
            'provider_config_sha256':provider_config_sha256,
            'proposal_policy':{'min_seconds':3,'max_seconds':20,'min_word_confidence':.65,
                'min_speech_score':.65,'max_music_or_singing_score':.20,'split_gap_ms':250},
            'results':results,'accent_confirmed':False,'training_authorized':False}
    require(len(json.dumps(report,ensure_ascii=False,allow_nan=False).encode())<MAX_RECEIPT,
            'Research analysis receipt exceeds byte budget')
    with native.activity('Rechecking pinned DECTE evidence',progress):
        guard()
    write_jsonl(output,[report])
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('xml','audio','alignment','output'):
        parser.add_argument(arg,type=Path)
    parser.add_argument('--alignment-sha256',required=True)
    parser.add_argument('--interval',type=int,action='append',required=True)
    parser.add_argument('--scratch-root',type=Path,required=True)
    parser.add_argument('--providers',type=Path,required=True)
    parser.add_argument('--providers-sha256',required=True)
    parser.add_argument('--acknowledge-source-terms',action='store_true')
    args=parser.parse_args(argv)
    if not args.acknowledge_source_terms:
        raise PermissionError('Explicit authorized local analysis required')
    path=manager.canonical(args.providers)
    require(cv.file_sha(path)==q.sha(args.providers_sha256),'Provider configuration digest differs')
    cfg=cv.read_json(path,65536)
    require(isinstance(cfg,dict) and set(cfg) in ({'device','events','asr','diarizer'},
                         {'device','events','asr','diarizer','quality'})
            and cfg['device'] in ('cpu','cuda'),'Invalid local provider configuration')
    specs={'events':{'config','expected_fingerprint'},'asr':{'model','expected_fingerprint'},
           'diarizer':{'segmentation','embedding','segmentation_sha256','embedding_sha256','runtime_version'}}
    if 'quality' in cfg:
        specs['quality']={'model_path','model_sha256','runtime_version'}
    for key,fields in specs.items():
        require(isinstance(cfg[key],dict) and set(cfg[key])==fields,'Invalid pinned provider settings')
    writers=[manager.canonical(args.scratch_root,directory=True),manager.canonical(args.output,missing=True)]
    model_inputs=[('events','config',False),('asr','model',True),
                  ('diarizer','segmentation',False),('diarizer','embedding',False)]
    if 'quality' in cfg:
        model_inputs.append(('quality','model_path',False))
    for group,key,directory in model_inputs:
        model_path=manager.canonical(cfg[group][key],directory=directory)
        require(not any(manager.overlap(model_path,w) for w in writers),'Separate model inputs from writers')
    from .synthesis_shared import PinnedASR
    from .synthesis_diarization import SherpaDiarizer
    event=acoustics.StemLabEventProvider(**cfg['events'],device=cfg['device'])
    asr=PinnedASR(**cfg['asr'],device=cfg['device'])
    diarizer=SherpaDiarizer(**cfg['diarizer'])
    quality=None
    if 'quality' in cfg:
        from .synthesis_quality import DNSMOSQuality
        quality=DNSMOSQuality(**cfg['quality'])
    require(cv.file_sha(path)==args.providers_sha256,'Provider configuration changed')
    report=analyse(args.xml,args.audio,args.alignment,args.output,
        alignment_sha256=args.alignment_sha256,indices=sorted(args.interval),
        scratch_root=args.scratch_root,events=event,asr=asr,diarizer=diarizer,quality=quality,acknowledge=True,
        provider_config=path,provider_config_sha256=args.providers_sha256)
    print(json.dumps({'intervals':len(report['results']),
        'proposals':sum(len(r['proposals']) for r in report['results']),
        'training_authorized':False},sort_keys=True))


if __name__=='__main__':
    main()
