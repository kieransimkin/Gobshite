"""VCTK 0.92 read-speech pending intake; no inferred accent or training admission."""
import argparse
from collections import defaultdict, deque
import hashlib
import json
from pathlib import Path
import re
import shutil
import wave

from . import licensed_speech_pending as cv
from .dataset import write_jsonl
from .youtube_audio import file_sha

SCHEMA='gobshite.vctk-pending-plan.v1'
REPORT='gobshite.vctk-pending-report.v1'
DOI='https://doi.org/10.7488/ds/2645'
ATTRIBUTION='Yamagishi, Junichi; Veaux, Christophe; MacDonald, Kirsten (2019), CSTR VCTK Corpus v0.92, University of Edinburgh, CSTR; CC BY 4.0'
README_MD5='31b61beec43565e27237dbb738566a7a'
SPEAKER=re.compile(r'(?:p[0-9]{3}|s5)')
CLIP=re.compile(r'((?:p[0-9]{3}|s5))_([0-9]{3,5})_mic2\.flac')
ACCENTS={'English','British','Scottish','Welsh','NorthernIrish'}
MAX_AUDIO=8*1024**2
MAX_SCAN=100000


def require(ok,message):
    if not ok:
        raise ValueError(message)


def child(root,relative,limit):
    p=root/relative
    require(p.is_relative_to(root) and p.resolve()==p and not p.is_symlink()
            and p.is_file() and 0<p.stat().st_size<=limit,'Invalid VCTK local file')
    return p


def metadata(root):
    root=cv.canonical_dir(root)
    readme=child(root,'README.txt',65536)
    raw=readme.read_bytes()
    # The publisher exposes this checksum for its exact 0.92 README.
    require(hashlib.md5(raw,usedforsecurity=False).hexdigest()==README_MD5,
            'Require exact publisher VCTK 0.92 README')
    info=child(root,'speaker-info.txt',65536)
    lines=info.read_text(encoding='utf-8-sig').splitlines()
    require(lines and lines[0].split()[:4]==['ID','AGE','GENDER','ACCENTS'],
            'Unexpected VCTK speaker metadata header')
    speakers={}
    for line in lines[1:]:
        if not line.strip():
            continue
        fields=line.split(maxsplit=4)
        require(len(fields)>=4 and SPEAKER.fullmatch(fields[0]) and fields[0] not in speakers,
                'Invalid or repeated VCTK publisher group')
        # Age and gender are deliberately not retained or used.
        speakers[fields[0]]=(fields[3],cv.sha(line.encode()))
    require(1<=len(speakers)<=110,'Unexpected VCTK metadata size')
    return root,readme,info,speakers


def clock(path):
    """Parse native FLAC STREAMINFO without decoding or loading whole audio."""
    with path.open('rb') as f:
        header=f.read(42)
    require(len(header)==42 and header[:4]==b'fLaC' and header[4]&127==0
            and int.from_bytes(header[5:8],'big')==34,'Invalid FLAC STREAMINFO')
    word=int.from_bytes(header[18:26],'big')
    rate=word>>44
    channels=((word>>41)&7)+1
    bits=((word>>36)&31)+1
    frames=word&((1<<36)-1)
    require((rate,channels,bits)==(48000,1,16) and frames>0,'Unexpected VCTK native clock')
    return frames


def row(root,path,speaker,info):
    match=CLIP.fullmatch(path.name)
    require(match is not None and match[1]==speaker,'VCTK filename/group mismatch')
    text=child(root,f'txt/{speaker}/{speaker}_{match[2]}.txt',16384)
    frames=clock(path)
    require(3*48000<=frames<=10*48000,'VCTK duration outside intake window')
    pin=file_sha(path)
    return {'id':cv.row_hash({'release':'vctk-0.92','source':pin})[:24],
            'source_sha256':pin,'relative_source':path.relative_to(root).as_posix(),
            'transcript_sha256':file_sha(text),'metadata_row_sha256':info[1],
            'publisher_group_sha256':cv.sha(('vctk-0.92:'+speaker).encode()),
            'native_frames':frames,'native_rate':48000,'microphone':'mic2',
            'accent_lead':info[0],'material_kind':'read-speech',
            'training_eligible':False}


def plan(root,count=8,*,exclude=(),exclude_groups=()):
    require(type(count) is int and 1<=count<=64,'Bound VCTK intake to 1–64 records')
    root,readme,info,speakers=metadata(root)
    buckets=defaultdict(deque)
    scanned=0
    excluded=set(exclude)
    groups=set(exclude_groups)
    require(all(isinstance(p,str) and cv.HEX.fullmatch(p) for p in excluded|groups),
            'Require exact historical exclusion pins')
    for speaker,meta in sorted(speakers.items()):
        if meta[0] not in ACCENTS or cv.sha(('vctk-0.92:'+speaker).encode()) in groups:
            continue
        directory=root/'wav48_silence_trimmed'/speaker
        if not directory.exists():
            continue
        require(directory.is_dir() and directory.resolve()==directory,'Invalid VCTK audio directory')
        for path in sorted(directory.iterdir()):
            scanned+=1
            require(scanned<=MAX_SCAN,'VCTK scan budget exceeded')
            match=CLIP.fullmatch(path.name)
            if not match or match[1]!=speaker:
                continue
            path=child(root,path.relative_to(root),MAX_AUDIO)
            text=root/'txt'/speaker/f'{speaker}_{match[2]}.txt'
            if not text.exists():
                continue
            if not 3*48000<=clock(path)<=10*48000:
                continue
            buckets[meta[0]].append((speaker,path,meta))
            # Retain several alternatives if a previous source hash is excluded.
            if sum(r[0]==speaker for r in buckets[meta[0]])>=8:
                break
    rows=[]
    keys=sorted(buckets)
    while keys and len(rows)<count:
        for key in keys:
            bucket=buckets[key]
            while bucket:
                speaker,path,meta=bucket.popleft()
                group=cv.sha(('vctk-0.92:'+speaker).encode())
                if group in groups:
                    continue
                candidate=row(root,path,speaker,meta)
                if candidate['source_sha256'] in excluded:
                    continue
                rows.append(candidate)
                groups.add(group)
                excluded.add(candidate['source_sha256'])
                break
            if len(rows)==count:
                break
        keys=[k for k in keys if buckets[k]]
    require(len(rows)==count,'Insufficient distinct eligible VCTK groups')
    return {'schema':SCHEMA,'release':'0.92','source_url':DOI,'attribution':ATTRIBUTION,
            'license_url':'https://creativecommons.org/licenses/by/4.0/',
            'readme_sha256':file_sha(readme),'metadata_sha256':file_sha(info),
            'source_rows':rows,'training_eligible':False}


def validate_plan(root,manifest):
    root,readme,info,speakers=metadata(root)
    require(set(manifest)=={'schema','release','source_url','attribution','license_url',
            'readme_sha256','metadata_sha256','source_rows','training_eligible'}
            and manifest['schema']==SCHEMA and manifest['release']=='0.92'
            and manifest['source_url']==DOI and manifest['attribution']==ATTRIBUTION
            and manifest['license_url']=='https://creativecommons.org/licenses/by/4.0/'
            and manifest['training_eligible'] is False
            and manifest['readme_sha256']==file_sha(readme)
            and manifest['metadata_sha256']==file_sha(info)
            and isinstance(manifest['source_rows'],list)
            and 1<=len(manifest['source_rows'])<=64,'Invalid VCTK plan')
    records=[]
    groups,sources=set(),set()
    for r in manifest['source_rows']:
        rel=Path(r['relative_source'])
        require(not rel.is_absolute() and len(rel.parts)==3 and rel.parts[0]=='wav48_silence_trimmed'
                and rel.parts[1] in speakers and speakers[rel.parts[1]][0] in ACCENTS,
                'Invalid VCTK source locator')
        path=child(root,rel,MAX_AUDIO)
        require(r==row(root,path,rel.parts[1],speakers[rel.parts[1]])
                and r['publisher_group_sha256'] not in groups
                and r['source_sha256'] not in sources,'VCTK evidence changed or duplicated')
        groups.add(r['publisher_group_sha256'])
        sources.add(r['source_sha256'])
        records.append((r,path))
    return records


def result_row(r,wav,score_path,fingerprint):
    require(wav.is_file() and wav.resolve()==wav and not wav.is_symlink()
            and wav.stat().st_size<=1024**2,'Invalid prepared VCTK WAV')
    with wave.open(str(wav),'rb') as w:
        frames=w.getnframes()
        require((w.getframerate(),w.getnchannels(),w.getsampwidth(),w.getcomptype())==(16000,1,2,'NONE')
                and abs(frames*3-r['native_frames'])<=3,'VCTK decoded clock mismatch')
        pcm=w.readframes(frames)
    require(len(pcm)==frames*2,'Truncated decoded PCM')
    score=cv.score_record(cv.read_json(score_path,1024**2),frames,fingerprint)
    return {**r,'wav':wav.name,'wav_sha256':file_sha(wav),'pcm_sha256':cv.sha(pcm),
            'frames':frames,'rate':16000,'score_sha256':file_sha(score_path),
            'speech_gate_pass':score['passes'],'review':'pending' if score['passes'] else 'held-acoustic',
            'accent_confirmed':False,'model_fingerprint':fingerprint}


def audit(root,directory,*,fingerprint):
    require(isinstance(fingerprint,str) and cv.HEX.fullmatch(fingerprint),'Require exact gate pin')
    directory=cv.canonical_dir(directory)
    manifest=child(directory,'input-manifest.json',cv.MAX_METADATA)
    records=validate_plan(root,cv.read_json(manifest))
    journal=child(directory,'results.jsonl',cv.MAX_METADATA)
    raw=journal.read_bytes()
    results=[json.loads(line) for line in raw.splitlines()]
    require(len(results)==len(records),'Incomplete VCTK cohort')
    for (r,_),result in zip(records,results):
        wav=child(directory,r['id']+'.wav',1024**2)
        score=child(directory,r['id']+'.score.json',1024**2)
        require(result==result_row(r,wav,score,fingerprint),'VCTK result evidence changed')
    require(len({r['pcm_sha256'] for r in results})==len(results),'Duplicate decoded PCM')
    return {'schema':REPORT,'source_count':len(results),
            'pending_review':sum(r['speech_gate_pass'] for r in results),
            'held_acoustic':sum(not r['speech_gate_pass'] for r in results),
            'pending_seconds':sum(r['frames'] for r in results if r['speech_gate_pass'])/16000,
            'held_seconds':sum(r['frames'] for r in results if not r['speech_gate_pass'])/16000,
            'results_sha256':cv.sha(raw),'formal_qualification':False,'training_eligible':False}


def prepare(root,manifest,directory,*,config,fingerprint,acknowledge=False,
            gate_factory=cv.SpeechGate,decoder=cv.decode):
    if not acknowledge:
        raise PermissionError('Acknowledge VCTK CC BY 4.0 attribution and local research scope')
    require(isinstance(fingerprint,str) and cv.HEX.fullmatch(fingerprint),'Require exact gate pin')
    root=cv.canonical_dir(root)
    directory=Path(directory)
    require(not directory.is_relative_to(root) and not root.is_relative_to(directory),
            'Keep prepared output separate from original corpus')
    require(directory.is_absolute() and directory.resolve()==directory and not directory.exists()
            and directory.parent.is_dir(),'Choose fresh canonical cohort directory')
    data=cv.read_json(manifest)
    records=validate_plan(root,data)
    require(shutil.disk_usage(directory.parent).free>=12*2**30,'Insufficient disk reserve')
    gate=gate_factory(config,device='cpu')
    require(gate.fingerprint==fingerprint,'Native gate identity mismatch')
    ffmpeg=cv.resolve('ffmpeg')
    directory.mkdir(mode=0o700)
    write_jsonl(directory/'input-manifest.json',[data])
    results=[]
    for r,source in records:
        require(file_sha(source)==r['source_sha256'],'VCTK source changed')
        wav=directory/(r['id']+'.wav')
        decoder(source,wav,'flac',11,ffmpeg)
        score=directory/(r['id']+'.score.json')
        write_jsonl(score,[gate.score(wav)])
        results.append(result_row(r,wav,score,fingerprint))
        require(file_sha(source)==r['source_sha256'],'VCTK source changed')
    write_jsonl(directory/'results.jsonl',results)
    return audit(root,directory,fingerprint=fingerprint)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('plan')
    p.add_argument('root',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--count',type=int,default=8)
    p.add_argument('--workspace',type=Path)
    p=sub.add_parser('prepare')
    p.add_argument('root',type=Path);p.add_argument('manifest',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--speech-config',type=Path,required=True)
    p.add_argument('--model-fingerprint',required=True)
    p.add_argument('--acknowledge-source-terms',action='store_true')
    p.add_argument('--workspace',type=Path)
    p=sub.add_parser('audit')
    p.add_argument('root',type=Path);p.add_argument('cohort',type=Path)
    p.add_argument('--model-fingerprint',required=True)
    args=parser.parse_args(argv)
    if args.command=='plan':
        from .licensed_collection_index import state_path,Index
        state=state_path(args.workspace)
        require(not args.output.resolve().is_relative_to(state)
                and not state.is_relative_to(args.output.resolve()),'Keep plan outside index state')
        index=Index(state)
        sources,_,_=index.exclusions()
        result=plan(args.root,args.count,exclude=sources,exclude_groups=index.vctk_groups())
        write_jsonl(args.output,[result])
        result={'cases':len(result['source_rows']),'manifest_sha256':file_sha(args.output),'training_eligible':False}
    elif args.command=='prepare':
        from .licensed_collection_index import state_path,locked
        from .pending_speech_inventory import PLAN
        from .licensed_speech_schedule import audited_pcm
        if not args.acknowledge_source_terms:
            parser.error('Explicit source terms acknowledgement required')
        root=cv.canonical_dir(args.root)
        state=state_path(args.workspace)
        for p in (root,args.output.resolve(),args.manifest.resolve(),args.speech_config.resolve()):
            require(not p.is_relative_to(state) and not state.is_relative_to(p),
                    'Keep intake separate from index state')
        state=state_path(args.workspace,create=True)
        with locked(state) as index:
            index.require_room()
            sources,_,pcms=index.exclusions()
            groups=index.vctk_groups()
            records=validate_plan(root,cv.read_json(args.manifest))
            require(not any(r['source_sha256'] in sources or r['publisher_group_sha256'] in groups
                            for r,_ in records),'Manifest overlaps historical collection')
            result=prepare(root,args.manifest,args.output,config=args.speech_config,
                           fingerprint=args.model_fingerprint,acknowledge=True)
            collision=bool(pcms & audited_pcm(args.output,result))
            index.register({'schema':PLAN,'training_eligible':False,'cohorts':[
                {'kind':'vctk','directory':str(args.output),'source_root':str(root),
                 'fingerprint':args.model_fingerprint,'results_sha256':result['results_sha256']}]})
            require(not collision,'Exact decoded PCM collision; retain cohort for inspection')
    else:
        result=audit(args.root,args.cohort,fingerprint=args.model_fingerprint)
    print(json.dumps(result,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
