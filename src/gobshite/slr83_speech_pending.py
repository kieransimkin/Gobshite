"""Prepare full indexed utterances from supported OpenSLR regional archives."""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
import csv
import io
import json
from pathlib import Path
import re
import shutil
import wave
import zipfile

from . import licensed_speech_pending as cv
from . import slr83_acquisition as acq
from . import publisher_speech_pending as publisher
from .dataset import write_jsonl

SCHEMA='gobshite.openslr83-licensed-speech-pending/1'
REPORT='gobshite.openslr83-local-pending-report/1'
POLICY='slr83-midlands-full-utterance-round-robin-v1'
REGIONAL_POLICY='slr83-regional-full-utterance-round-robin-v1'
LICENCE='CC BY-SA4.0; retain attribution and applicable share-alike terms'
URL='https://creativecommons.org/licenses/by-sa/4.0/'
UTTERANCE=re.compile(r'([a-z]{3})_([0-9]{5})_([0-9]{11})')
SCRIPT=re.compile(r'[A-Za-z0-9_-]{1,64}')
MAX_ROWS=30000
MAX_SOURCE=16*1024**2
require=publisher.require


def parse_index(path):
    require(path.is_file() and path.resolve()==path and not path.is_symlink()
            and 0<path.stat().st_size<=4*1024**2,'Invalid bounded OpenSLR index')
    rows={}
    with path.open(encoding='utf-8-sig',newline='') as stream:
        for fields in csv.reader(stream,skipinitialspace=True,strict=True):
            if not fields:
                continue
            require(len(fields)==3,'Expected three OpenSLR index columns')
            script,ident,transcript=(f.strip() for f in fields)
            require(SCRIPT.fullmatch(script) and UTTERANCE.fullmatch(ident)
                    and 0<len(transcript)<=2048 and ident not in rows,
                    'Invalid or repeated OpenSLR index row')
            rows[ident]=(script,transcript)
            require(len(rows)<=MAX_ROWS,'OpenSLR index row budget exceeded')
    require(bool(rows),'Empty OpenSLR index')
    return rows


def source_rows(root):
    root=cv.canonical_dir(root)
    receipt=acq.receipt(root,verify_bytes=True)
    local=parse_index(root/'line_index.csv')
    combined=parse_index(root/'line_index_all.csv')
    name=acq.archive_name(receipt)
    prefix=acq.ARCHIVES[name][1]
    require(all(UTTERANCE.fullmatch(i)[1]==prefix and combined.get(i)==row
                for i,row in local.items()),'Archive and combined OpenSLR index disagree')
    with zipfile.ZipFile(root/acq.archive_name(receipt)) as archive:
        require({i.filename for i in archive.infolist() if i.filename.endswith('.wav')}
                =={i+'.wav' for i in local},'Archive WAV/index inventory differs')
    require(cv.file_sha(root/'line_index.csv')==receipt['archive_index_sha256']
            and cv.file_sha(root/'line_index_all.csv')==receipt['combined_index_sha256'],
            'OpenSLR index changed during validation')
    return root,receipt,local


def native_frames(raw):
    with wave.open(io.BytesIO(raw),'rb') as w:
        frames=w.getnframes()
        require((w.getframerate(),w.getnchannels(),w.getsampwidth(),w.getcomptype())
                ==(48000,1,2,'NONE') and 0<frames<=30*48000,'Unexpected OpenSLR native PCM')
        require(len(w.readframes(frames))==frames*2,'Truncated OpenSLR native PCM')
    return frames


def row_for(ident,metadata,raw,*,archive=acq.ARCHIVE):
    m=UTTERANCE.fullmatch(ident)
    acq.limits(archive)
    label,prefix,_=acq.ARCHIVES[archive]
    require(m is not None and m[1]==prefix,'Wrong OpenSLR archive group')
    script,transcript=metadata
    source=cv.sha(raw)
    opaque=cv.row_hash({'release':'slr83','source_sha256':source})[:24]
    return {'id':opaque,'source_kind':'licensed-corpus','material_kind':'scripted-read-speech',
            'source_member':ident+'.wav','source_wav':opaque+'.source.wav',
            'source_wav_sha256':source,'speaker_group_sha256':cv.sha(('slr83:'+m[1]+':'+m[2]).encode()),
            'script_sha256':cv.sha(' '.join(transcript.casefold().split()).encode()),
            'script_id_sha256':cv.sha(('slr83-script:'+script).encode()),
            'metadata_row_sha256':cv.row_hash([script,ident,transcript]),
            'transcript_sha256':cv.sha(transcript.encode()),'native_frames':native_frames(raw),
            'native_rate':48000,'accent_lead':label+' (publisher label)',
            'training_eligible':False}


def header(root,receipt):
    name=acq.archive_name(receipt)
    return {'schema':SCHEMA,'selection':POLICY if name==acq.ARCHIVE else REGIONAL_POLICY,
            **({} if name==acq.ARCHIVE else {'archive':name}),'license_url':URL,'licence':LICENCE,
            'archive_sha256':receipt['archive']['sha256'],
            'acquisition_sha256':cv.file_sha(root/'acquisition.json'),
            'archive_index_sha256':receipt['archive_index_sha256'],
            'combined_index_sha256':receipt['combined_index_sha256'],
            'training_eligible':False}


def plan(root,count=8,*,exclude=()):
    require(type(count) is int and 1<=count<=64,'Bound OpenSLR cohort to 1–64 recordings')
    excluded=set(exclude)
    require(all(isinstance(p,str) and cv.HEX.fullmatch(p) for p in excluded),'Invalid source exclusion')
    root,receipt,metadata=source_rows(root)
    buckets=defaultdict(deque)
    with zipfile.ZipFile(root/acq.archive_name(receipt)) as archive:
        for ident,meta in sorted(metadata.items()):
            raw=archive.read(ident+'.wav')
            row=row_for(ident,meta,raw,archive=acq.archive_name(receipt))
            if 3*48000<=row['native_frames']<=10*48000 and row['source_wav_sha256'] not in excluded:
                buckets[row['speaker_group_sha256']].append(row)
    rows=[]
    scripts=set()
    script_ids=set()
    groups=sorted(buckets)
    while groups and len(rows)<count:
        for group in groups:
            while buckets[group]:
                row=buckets[group].popleft()
                if (row['script_sha256'] in scripts or row['script_id_sha256'] in script_ids
                        or row['source_wav_sha256'] in excluded):
                    continue
                rows.append(row)
                scripts.add(row['script_sha256'])
                script_ids.add(row['script_id_sha256'])
                excluded.add(row['source_wav_sha256'])
                break
            if len(rows)==count:
                break
        groups=[g for g in groups if buckets[g]]
    require(len(rows)==count,'Insufficient distinct eligible OpenSLR utterances')
    require(cv.file_sha(root/acq.archive_name(receipt))==receipt['archive']['sha256'],'OpenSLR archive changed while planning')
    return {**header(root,receipt),'source_rows':rows}


def validate_plan(root,manifest):
    root,receipt,metadata=source_rows(root)
    expected=header(root,receipt)
    require(isinstance(manifest,dict) and set(manifest)==set(expected)|{'source_rows'}
            and all(manifest[k]==v for k,v in expected.items())
            and isinstance(manifest['source_rows'],list) and 1<=len(manifest['source_rows'])<=64,
            'Invalid or changed OpenSLR plan')
    seen=[set() for _ in range(4)]
    with zipfile.ZipFile(root/acq.archive_name(receipt)) as archive:
        for row in manifest['source_rows']:
            member=row['source_member']
            ident=member.removesuffix('.wav')
            require(ident in metadata and member==ident+'.wav','Unknown OpenSLR source member')
            raw=archive.read(member)
            require(row==row_for(ident,metadata[ident],raw,archive=acq.archive_name(receipt))
                    and 3*48000<=row['native_frames']<=10*48000,'OpenSLR source row changed')
            for key,used in zip(('id','source_wav_sha256','script_sha256','script_id_sha256'),seen):
                require(row[key] not in used,'Repeated OpenSLR source or script')
                used.add(row[key])
    return manifest['source_rows']


def audit(root,directory,*,fingerprint):
    root=cv.canonical_dir(root)
    directory=cv.canonical_dir(directory)
    require(directory.parent==root,'OpenSLR cohort must be directly below acquisition root')
    return publisher.audit(directory,'slr83',fingerprint=fingerprint,
                           combined_index=root/'line_index_all.csv')


def prepare(root,manifest_path,directory,*,config,fingerprint,acknowledge=False,
            gate_factory=cv.SpeechGate,decoder=cv.decode):
    if not acknowledge:
        raise PermissionError('Explicit OpenSLR CC BY-SA 4.0 acknowledgement required')
    root=cv.canonical_dir(root)
    directory=Path(directory)
    require(directory.is_absolute() and directory.resolve()==directory and directory.parent==root
            and directory.name.startswith('pending-') and not directory.exists()
            and not directory.is_symlink() and not directory.is_junction(),
            'Choose fresh pending-* cohort directly below acquisition root')
    manifest_path=Path(manifest_path)
    require(manifest_path.is_absolute() and manifest_path.resolve()==manifest_path
            and not manifest_path.is_relative_to(root),'Keep plan outside acquisition root')
    pin=cv.file_sha(manifest_path)
    manifest=cv.read_json(manifest_path)
    rows=validate_plan(root,manifest)
    config=Path(config) if config is not None else None
    if config is not None:
        require(config.is_absolute() and config.resolve()==config and config.is_file()
                and not config.is_relative_to(directory),'Invalid speech configuration path')
        model=cv.canonical_dir(cv.read_json(config,64*1024)['path'])
        require(not model.is_relative_to(directory) and not directory.is_relative_to(model),
                'Keep OpenSLR cohort separate from native model')
    require(shutil.disk_usage(root).free>=12*2**30+64*1024**2,'Insufficient disk reserve')
    require(isinstance(fingerprint,str) and cv.HEX.fullmatch(fingerprint),'Require exact native gate pin')
    gate=gate_factory(config,device='cpu')
    require(gate.fingerprint==fingerprint,'Native gate identity mismatch')
    ffmpeg=cv.resolve('ffmpeg')
    directory.mkdir(mode=0o700)
    with (directory/'input-manifest.json').open('xb') as out:
        out.write(manifest_path.read_bytes())
    require(cv.file_sha(directory/'input-manifest.json')==pin,'OpenSLR manifest changed')
    results=[]
    receipt=acq.receipt(root)
    require(cv.file_sha(root/'acquisition.json')==manifest['acquisition_sha256'],
            'OpenSLR acquisition receipt changed before decoding')
    with zipfile.ZipFile(root/acq.archive_name(receipt)) as archive:
        for row in rows:
            raw=archive.read(row['source_member'])
            require(cv.sha(raw)==row['source_wav_sha256'],'OpenSLR member changed')
            original=directory/row['source_wav']
            with original.open('xb') as out:
                out.write(raw)
            wav=directory/(row['id']+'.wav')
            decoder(original,wav,'wav',11,ffmpeg)
            with wave.open(str(wav),'rb') as stream:
                frames=stream.getnframes()
                require((stream.getframerate(),stream.getnchannels(),stream.getsampwidth(),stream.getcomptype())
                        ==(16000,1,2,'NONE') and abs(frames*3-row['native_frames'])<=3,
                        'OpenSLR decoded clock differs')
                raw_pcm=stream.readframes(frames)
            require(len(raw_pcm)==frames*2,'Truncated decoded OpenSLR PCM')
            pcm=cv.sha(raw_pcm)
            score=gate.score(wav)
            score_path=directory/(row['id']+'.score.json')
            write_jsonl(score_path,[score])
            cv.score_record(score,frames,fingerprint)
            results.append({**row,'wav':wav.name,'rate':16000,'frames':frames,
                'wav_sha256':cv.file_sha(wav),'pcm_sha256':pcm,'score_sha256':cv.file_sha(score_path),
                'speech_gate_pass':score['passes'],'review':'pending' if score['passes'] else 'held-acoustic',
                'accent_confirmed':False,'model_fingerprint':fingerprint})
    require(len({r['pcm_sha256'] for r in results})==len(results),'Duplicate decoded PCM')
    write_jsonl(directory/'results.jsonl',results)
    passed=[r for r in results if r['speech_gate_pass']]
    write_jsonl(directory/'summary.json',[{'schema':REPORT,'input_sha256':pin,
        'results_sha256':cv.file_sha(directory/'results.jsonl'),
        'distinct_scripts':len({r['script_sha256'] for r in rows}),
        'speaker_group_count':len({r['speaker_group_sha256'] for r in rows}),
        'pending_review':len(passed),'held_acoustic':len(rows)-len(passed),
        'pending_seconds':sum(r['frames'] for r in passed)/16000,
        'formal_qualification':False,'training_eligible':False}])
    return audit(root,directory,fingerprint=fingerprint)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('plan')
    p.add_argument('root',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--count',type=int,default=8);p.add_argument('--workspace',type=Path)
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
    root=cv.canonical_dir(args.root)
    from .licensed_collection_index import state_path,Index,locked
    from .licensed_acquisition import overlap
    from .pending_speech_inventory import PLAN
    if args.command=='plan':
        state=state_path(args.workspace)
        out=args.output
        require(out.is_absolute() and out.resolve()==out and not out.exists()
                and out.parent.is_dir() and not overlap(out,root) and not overlap(out,state),
                'Keep fresh plan outside source and index trees')
        manifest=plan(root,args.count,exclude=Index(state).exclusions()[0])
        write_jsonl(out,[manifest])
        result={'cases':len(manifest['source_rows']),'manifest_sha256':cv.file_sha(out),'training_eligible':False}
    elif args.command=='prepare':
        if not args.acknowledge_source_terms:
            parser.error('Explicit source terms acknowledgement required')
        state=state_path(args.workspace)
        for p in (root,args.manifest.resolve(),args.speech_config.resolve()):
            require(not overlap(state,p),'Separate source and configuration from index state')
        state=state_path(args.workspace,create=True)
        with locked(state) as index:
            index.require_room()
            sources,_,pcms=index.exclusions()
            rows=validate_plan(root,cv.read_json(args.manifest))
            require(not any(r['source_wav_sha256'] in sources for r in rows),'OpenSLR source already collected')
            result=prepare(root,args.manifest,args.output,config=args.speech_config,
                           fingerprint=args.model_fingerprint,acknowledge=True)
            collision=bool(pcms & {r['pcm_sha256'] for r in result['rows']})
            index.register({'schema':PLAN,'training_eligible':False,'cohorts':[{
                'kind':'slr83','directory':str(args.output),'combined_index':str(root/'line_index_all.csv'),
                'fingerprint':args.model_fingerprint,'results_sha256':result['results_sha256']}]})
            require(not collision,'Exact decoded PCM collision; retain cohort for inspection')
    else:
        result=audit(root,args.cohort,fingerprint=args.model_fingerprint)
    print(json.dumps({k:v for k,v in result.items() if k!='rows'},sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
