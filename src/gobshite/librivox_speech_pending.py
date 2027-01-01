"""Bounded offline LibriVox chapter excerpt screening and pending review receipts."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import wave

from . import licensed_speech_pending as cv
from . import librivox_acquisition as lv
from . import publisher_speech_pending as publisher
from .dataset import write_jsonl

SCHEMA='gobshite.librivox-excerpt-plan.v1'
READER_SCHEMA='gobshite.librivox-reader-excerpt-plan.v1'
REPORT='gobshite.librivox-excerpt-pending-report.v1'
POLICY='bounded-prefix-stemlab-ranked-v1'
RATE=16000
SECONDS=8
PREFIX_SECONDS=64
STARTS=(8,24,40,56)
MAX_CASES=10
RESERVE=12*2**30
SPEECH_RULES='https://wiki.librivox.org/index.php/Music_&_Sound_Effects_Rules'
require=publisher.require


def overlap(a,b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def source_record(root,*,verify_bytes=False,metadata_only=False):
    from . import librivox_reader_acquisition as reader
    doc=cv.read_json(publisher.child(root,'acquisition.json',lv.MAX_METADATA),lv.MAX_METADATA)
    if doc.get('schema')==reader.RECEIPT:
        pin=doc['plan_sha256']
        return (reader.recorded_source(root,plan_sha256=pin) if metadata_only else
                reader.receipt(root,plan_sha256=pin,verify_bytes=verify_bytes))
    return lv.recorded_source(root) if metadata_only else lv.receipt(root,verify_bytes=verify_bytes)


def evidence_files(root,doc):
    from . import librivox_reader_acquisition as reader
    from . import librivox_reader_discovery as discovery
    if doc.get('schema')==reader.RECEIPT:
        plan=reader.read_plan(root)
        return [('acquisition.json',reader.MAX_PLAN),('plan.json',reader.MAX_PLAN),
                ('catalogue.json',discovery.MAX_BYTES),
                *((reader.snapshot_name(i),lv.MAX_METADATA) for i in plan['archive_metadata_sha256'])]
    return [(name,lv.MAX_METADATA) for name in
            ('acquisition.json','discovery.json',*(i+'.metadata.json' for i in lv.WORKS))]


def header(root,doc=None):
    from . import librivox_reader_acquisition as reader
    doc=source_record(root,metadata_only=True) if doc is None else doc
    expanded=doc.get('schema')==reader.RECEIPT
    binding=({'reader_plan_sha256':doc['plan_sha256']} if expanded else
             {'discovery_sha256':cv.file_sha(root/'discovery.json')})
    return {'schema':READER_SCHEMA if expanded else SCHEMA,'selection':POLICY,'publisher':'LibriVox Volunteers',
            'license_reference':lv.LICENSE,'speech_only_evidence':SPEECH_RULES,
            'acquisition_sha256':cv.file_sha(root/'acquisition.json'),
            **binding,
            'prefix_seconds':PREFIX_SECONDS,'excerpt_seconds':SECONDS,
            'candidate_start_seconds':list(STARTS),'training_eligible':False}


def plan(root,count=8,*,exclude=()):
    require(type(count) is int and 1<=count<=MAX_CASES,'Bound LibriVox plan to 1–10 chapters')
    excluded=set(exclude)
    require(all(isinstance(p,str) and cv.HEX.fullmatch(p) for p in excluded),
            'Invalid historical source exclusion')
    root=cv.canonical_dir(root)
    doc=source_record(root,verify_bytes=True)
    # Prefer distinct publisher dialect leads within the fixed seed catalogue.
    buckets={}
    for row in doc['rows']:
        if row['actual_sha256'] not in excluded:
            buckets.setdefault(row.get('reader_id',row.get('dialect_lead') or row.get('accent_lead')),[]).append(row)
    selected=[]
    while len(selected)<count and any(buckets.values()):
        for rows in buckets.values():
            while rows:
                row=rows.pop(0)
                if row['actual_sha256'] not in excluded:
                    selected.append(row)
                    excluded.add(row['actual_sha256'])
                    break
            if len(selected)==count:
                break
    require(len(selected)==count,'Insufficient distinct verified publisher chapters')
    return {**header(root,doc),'source_rows':selected}


def validate_plan(root,manifest):
    doc=source_record(root,metadata_only=True)
    expected=header(root,doc)
    require(isinstance(manifest,dict) and set(manifest)==set(expected)|{'source_rows'}
            and all(manifest[k]==v for k,v in expected.items())
            and isinstance(manifest['source_rows'],list) and 1<=len(manifest['source_rows'])<=MAX_CASES,
            'Invalid or changed LibriVox excerpt plan')
    originals={r['id']:r for r in doc['rows']}
    seen=set()
    for row in manifest['source_rows']:
        require(isinstance(row,dict) and originals.get(row.get('id'))==row
                and row['actual_sha256'] not in seen,'Repeated or changed publisher chapter')
        seen.add(row['actual_sha256'])
    return manifest['source_rows']


def pcm(path,*,max_seconds=PREFIX_SECONDS):
    with wave.open(str(path),'rb') as w:
        frames=w.getnframes()
        require((w.getframerate(),w.getnchannels(),w.getsampwidth(),w.getcomptype())
                ==(RATE,1,2,'NONE') and 0<frames<=RATE*max_seconds,
                'Unexpected bounded LibriVox PCM')
        raw=w.readframes(frames)
    require(len(raw)==2*frames,'Truncated LibriVox PCM')
    return raw


def windows(raw):
    require(len(raw)%2==0 and len(raw)<=2*RATE*PREFIX_SECONDS,'Invalid decoded chapter prefix')
    frames=len(raw)//2
    starts=[s for s in STARTS if (s+SECONDS)*RATE<=frames]
    if not starts and frames>=SECONDS*RATE:
        starts=[0]  # short chapter: explicit fallback, not proof that intro is speech
    require(bool(starts),'Chapter is shorter than one complete excerpt')
    return [(s*RATE,raw[2*s*RATE:2*(s+SECONDS)*RATE]) for s in starts]


def write_wav(path,raw):
    with path.open('xb') as dest:
        with wave.open(dest,'wb') as w:
            w.setparams((1,2,RATE,len(raw)//2,'NONE',''))
            w.writeframes(raw)


def candidate(start,raw,score,fingerprint):
    cv.score_record(score,SECONDS*RATE,fingerprint)
    return {'start_frame':start,'end_frame':start+SECONDS*RATE,
            'pcm_sha256':cv.sha(raw),'score':score}


def best(candidates):
    require(bool(candidates),'No candidate windows')
    return max(candidates,key=lambda c:(c['score']['passes'],c['score']['clean_fraction'],-c['start_frame']))


def checked_original(root,row):
    original=publisher.child(root,row['file'],lv.MAX_FILE)
    require(original.stat().st_size==row['size']
            and cv.file_sha(original)==row['actual_sha256']
            and publisher.digest(original,'md5')==row['published_md5']
            and publisher.digest(original,'sha1')==row['published_sha1'],
            'Publisher original differs')
    return original


def copy_pinned(source,dest,limit):
    source=publisher.child(source.parent,source.name,limit)
    pin=cv.file_sha(source)
    with dest.open('xb') as out,source.open('rb') as inp:
        shutil.copyfileobj(inp,out,1024**2)
    require(cv.file_sha(dest)==pin and cv.file_sha(source)==pin,'Copied evidence changed')


def prepare(root,manifest_path,directory,*,config,fingerprint,acknowledge=False,
            gate_factory=cv.SpeechGate,decoder=cv.decode,progress=None):
    if not acknowledge:
        raise PermissionError('Confirm applicable local rights for excerpt preparation')
    root=cv.canonical_dir(root)
    manifest_path=Path(manifest_path)
    directory=Path(directory)
    require(directory.is_absolute() and directory.resolve()==directory and directory.parent.is_dir()
            and not directory.exists() and not directory.is_symlink() and not directory.is_junction()
            and not overlap(root,directory),'Choose fresh private cohort outside source tree')
    require(manifest_path.is_absolute() and manifest_path.resolve()==manifest_path
            and not overlap(manifest_path,directory),'Separate plan and cohort')
    if config is not None:
        config=Path(config)
        require(config.is_absolute() and config.resolve()==config and config.is_file()
                and not overlap(directory,config),'Separate speech configuration and cohort')
        model=cv.canonical_dir(cv.read_json(config,64*1024)['path'])
        require(not overlap(directory,model),'Separate native model and cohort')
    manifest_pin=cv.file_sha(manifest_path)
    manifest=cv.read_json(manifest_path,lv.MAX_METADATA)
    rows=validate_plan(root,manifest)
    doc=source_record(root,verify_bytes=True)
    evidence=evidence_files(root,doc)
    budget=sum(r['size'] for r in rows)+len(rows)*(PREFIX_SECONDS+SECONDS)*RATE*2+sum(limit for _,limit in evidence)+4*lv.MAX_METADATA
    require(shutil.disk_usage(directory.parent).free>=RESERVE+budget,'Insufficient disk reserve')
    require(isinstance(fingerprint,str) and cv.HEX.fullmatch(fingerprint),'Require exact native gate pin')
    gate=gate_factory(config,device='cpu')
    require(gate.fingerprint==fingerprint,'Native gate identity mismatch')
    ffmpeg=cv.resolve('ffmpeg')
    directory.mkdir(mode=0o700)
    copy_pinned(manifest_path,directory/'source-plan.json',lv.MAX_METADATA)
    require(cv.file_sha(directory/'source-plan.json')==manifest_pin,'Input plan changed')
    for name,limit in evidence:
        copy_pinned(root/name,directory/name,limit)
    require(validate_plan(directory,manifest)==rows,'Copied publisher evidence differs')
    results=[]
    for n,row in enumerate(rows,1):
        if progress:
            progress(f'Screening publisher chapter {n}/{len(rows)}')
        require(shutil.disk_usage(directory).free>=RESERVE+budget,'Concurrent disk pressure')
        original=checked_original(root,row)
        copy_pinned(original,directory/row['file'],lv.MAX_FILE)
        checked_original(directory,row)
        ident=row['id']
        prefix=directory/(ident+'.prefix.wav')
        decoder(directory/row['file'],prefix,'mp3',PREFIX_SECONDS,ffmpeg)
        raw=pcm(prefix)
        candidates=[]
        with tempfile.TemporaryDirectory(prefix='.librivox-window-',dir=directory) as tmp:
            for start,block in windows(raw):
                path=Path(tmp)/f'{start}.wav'
                write_wav(path,block)
                score=gate.score(path)
                candidates.append(candidate(start,block,score,fingerprint))
        selected=best(candidates)
        start=selected['start_frame']
        block=raw[2*start:2*selected['end_frame']]
        wav=directory/(ident+'.wav')
        write_wav(wav,block)
        score=selected['score']
        score_path=directory/(ident+'.score.json')
        write_jsonl(score_path,[score])
        result={**row,'wav':wav.name,'rate':RATE,'frames':SECONDS*RATE,
                'wav_sha256':cv.file_sha(wav),'pcm_sha256':selected['pcm_sha256'],
                'score_sha256':cv.file_sha(score_path),'speech_gate_pass':score['passes'],
                'review':'pending' if score['passes'] else 'held-acoustic',
                'model_fingerprint':fingerprint,'accent_confirmed':False,'training_eligible':False,
                'prefix_sha256':cv.file_sha(prefix),'prefix_frames':len(raw)//2,
                'candidates':candidates,'sample_start_ms':start*1000//RATE,
                'sample_end_ms':selected['end_frame']*1000//RATE,
                'clock':'decoded-16khz-chapter-prefix; not native sample clock'}
        checked_original(directory,row)
        results.append(result)
    require(len({r['pcm_sha256'] for r in results})==len(results),'Duplicate decoded PCM')
    write_jsonl(directory/'results.jsonl',results)
    passed=[r for r in results if r['speech_gate_pass']]
    write_jsonl(directory/'summary.json',[{'schema':REPORT,'plan_sha256':manifest_pin,
        'acquisition_sha256':manifest['acquisition_sha256'],
        'results_sha256':cv.file_sha(directory/'results.jsonl'),
        'pending_review':len(passed),'held_acoustic':len(rows)-len(passed),
        'pending_seconds':len(passed)*SECONDS,'formal_qualification':False,
        'training_eligible':False,'actual_youtube_audio_download':False}])
    return publisher.audit(directory,'librivox',fingerprint=fingerprint)


def audit_rows(directory,fingerprint,plan):
    """Verify retained source evidence, candidate scoring and exact excerpt bytes.

    The retained decoder prefix is pinned, not independently re-decoded here.
    """
    rows=validate_plan(directory,plan)
    results_path=publisher.child(directory,'results.jsonl',cv.MAX_METADATA)
    results=publisher.jsonl(results_path)
    require(len(results)==len(rows),'Incomplete LibriVox excerpt cohort')
    output=[]
    for row,result in zip(rows,results):
        checked_original(directory,row)
        ident=row['id']
        prefix=publisher.child(directory,ident+'.prefix.wav',2*RATE*PREFIX_SECONDS+65536)
        raw=pcm(prefix)
        require(result['prefix_sha256']==cv.file_sha(prefix) and result['prefix_frames']==len(raw)//2,
                'Decoded chapter prefix differs')
        blocks=windows(raw)
        candidates=result['candidates']
        require(isinstance(candidates,list) and len(candidates)==len(blocks),'Incomplete candidate evidence')
        for (start,block),record in zip(blocks,candidates):
            require(record==candidate(start,block,record['score'],fingerprint),'Candidate evidence differs')
        selected=best(candidates)
        require(result['sample_start_ms']==selected['start_frame']*1000//RATE
                and result['sample_end_ms']==selected['end_frame']*1000//RATE
                and result['clock']=='decoded-16khz-chapter-prefix; not native sample clock',
                'Selected excerpt timing differs')
        expected=raw[2*selected['start_frame']:2*selected['end_frame']]
        require(pcm(publisher.child(directory,ident+'.wav'),max_seconds=SECONDS)==expected
                and cv.read_json(publisher.child(directory,ident+'.score.json'))==selected['score'],
                'Selected excerpt or score differs')
        checked=publisher.check_result(directory,row,result,fingerprint,SECONDS*RATE)
        output.append({**checked,'source_sha256':row['actual_sha256'],
                       'source_kind':'librivox-publisher-original','source_document':row['publisher_source'],
                       'sample_start_ms':result['sample_start_ms'],'sample_end_ms':result['sample_end_ms'],
                       'discovery_youtube_reference':None,'discovery_youtube_chapter':None})
    summary=cv.read_json(publisher.child(directory,'summary.json'))
    require(summary['schema']==REPORT and summary['plan_sha256']==cv.file_sha(directory/'source-plan.json')
            and summary['acquisition_sha256']==plan['acquisition_sha256']
            and summary['actual_youtube_audio_download'] is False,'Excerpt summary differs')
    return output,summary,results_path,len(rows)


def audit(root,directory,*,fingerprint):
    # Scheduled history also binds the self-contained cohort to the live
    # publisher receipt. The independent publisher audit remains portable.
    root=cv.canonical_dir(root)
    directory=cv.canonical_dir(directory)
    plan=cv.read_json(publisher.child(directory,'source-plan.json',lv.MAX_METADATA),lv.MAX_METADATA)
    validate_plan(root,plan)
    return publisher.audit(directory,'librivox',fingerprint=fingerprint)


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    commands=ap.add_subparsers(dest='command',required=True)
    p=commands.add_parser('plan')
    p.add_argument('root',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--count',type=int,default=8);p.add_argument('--workspace',type=Path)
    p=commands.add_parser('prepare')
    p.add_argument('root',type=Path);p.add_argument('manifest',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--speech-config',type=Path,required=True);p.add_argument('--model-fingerprint',required=True)
    p.add_argument('--acknowledge-source-terms',action='store_true');p.add_argument('--workspace',type=Path)
    p=commands.add_parser('audit')
    p.add_argument('cohort',type=Path);p.add_argument('--model-fingerprint',required=True)
    args=ap.parse_args(argv)
    from .licensed_collection_index import Index,locked,state_path
    from .pending_speech_inventory import PLAN
    if args.command=='audit':
        result=publisher.audit(args.cohort,'librivox',fingerprint=args.model_fingerprint)
    else:
        root=cv.canonical_dir(args.root)
        state=state_path(args.workspace)
        output=args.output
        require(output.is_absolute() and output.resolve()==output and output.parent.is_dir()
                and not output.exists() and not overlap(root,output)
                and not overlap(output,state) and not overlap(root,state),
                'Separate source, output and index trees')
        if args.command=='plan':
            manifest=plan(root,args.count,exclude=Index(state).exclusions()[0])
            write_jsonl(output,[manifest])
            result={'cases':len(manifest['source_rows']),'manifest_sha256':cv.file_sha(output),'training_eligible':False}
        else:
            if not args.acknowledge_source_terms:
                ap.error('Explicit local rights acknowledgement required')
            for path in (args.manifest,args.speech_config):
                require(not overlap(path.resolve(),state),'Separate preparation inputs from index state')
            state=state_path(args.workspace,create=True)
            with locked(state) as index:
                index.require_room()
                sources,_,pcms=index.exclusions()
                rows=validate_plan(root,cv.read_json(args.manifest,lv.MAX_METADATA))
                require(not any(r['actual_sha256'] in sources for r in rows),'Publisher chapter already collected')
                result=prepare(root,args.manifest,output,config=args.speech_config,
                    fingerprint=args.model_fingerprint,acknowledge=True,
                    progress=lambda m:print(m,file=sys.stderr,flush=True))
                collision=bool(pcms & {r['pcm_sha256'] for r in result['rows']})
                index.register({'schema':PLAN,'training_eligible':False,'cohorts':[{
                    'kind':'librivox','directory':str(output),'fingerprint':args.model_fingerprint,
                    'results_sha256':result['results_sha256']}]})
                require(not collision,'Exact decoded PCM collision; retain cohort for inspection')
    print(json.dumps({k:v for k,v in result.items() if k!='rows'},sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
