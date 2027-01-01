"""Private CC0 Common Voice spontaneous speech intake; never a radio receipt or training admission."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import wave

from .media_tools import resolve
from .radio_capture import decode
from .radio_speech import SpeechGate
from .youtube_audio import file_sha
from . import licensed_speech_priority as priority

SCHEMA='gobshite.local-licensed-speech-cohort/1'
REPORT='gobshite.local-licensed-speech-intake-report/1'
RELEASE='sps-corpus-6.0-2026-12-04-en'
PUBLISHER='Mozilla Common Voice spontaneous English 6.0'
LICENCE='CC0 1.0; do not identify speakers'
LEAD='publisher self-reported broad UK/English lead; not independently verified'
NOTE='Actual local authorized speech source preparation and native acoustic gate. Separate pending cohort, not registry admission or actual live capture.'
HEX=re.compile(r'[a-f0-9]{64}')
UK=re.compile(r'(?:\bBritish\b|\bUK\b|England|English|Scottish|Scotland|Welsh|Wales|Northern Ireland|London|Yorkshire|Liverpool|Manchester)',re.I)
MAX_CASES=64
MAX_SOURCE=16*1024*1024
MAX_METADATA=8*1024*1024
ROW_KEYS={'id','source_sha256','relative_source','speaker_group_sha256','metadata_row_sha256',
          'publisher_duration_ms','split','accent_lead','transcript_sha256','training_eligible'}
RESULT_KEYS=ROW_KEYS|{'wav','wav_sha256','pcm_sha256','frames','rate','score_sha256','speech_gate_pass',
                      'clean_fraction','review','accent_confirmed','model_fingerprint'}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def row_hash(row):
    return sha(json.dumps(row,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode())


def group_id(row):
    return sha(('cv-sps-en6-train-group:'+row['client_id']).encode())


def read_json(path,limit=MAX_METADATA):
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out: raise ValueError('Duplicate JSON key')
            out[k]=v
        return out
    if path.is_symlink() or not path.is_file():raise ValueError('Require regular evidence file')
    with path.open('rb') as f:
        raw=f.read(limit+1)
    if len(raw)>limit: raise ValueError('Bounded evidence size exceeded')
    return json.loads(raw,object_pairs_hook=unique)


def canonical_dir(root):
    root=Path(root)
    if not root.is_absolute() or root.resolve()!=root or not root.is_dir() or root.is_symlink():
        raise ValueError('Require canonical existing private corpus directory')
    return root


def source_path(root,row):
    rel=PurePosixPath(row['audio_file'])
    if rel.is_absolute() or '..' in rel.parts or not (len(rel.parts)==1 or len(rel.parts)==2 and rel.parts[0]=='audios'):
        raise ValueError('Invalid publisher audio locator')
    p=root.joinpath(*rel.parts)
    if not p.is_file(): p=root/'audios'/rel.name
    if p.is_symlink() or p.resolve()!=p or not p.is_file() or not p.is_relative_to(root) or p.suffix.lower()!='.mp3' or not 0<p.stat().st_size<=MAX_SOURCE:
        raise ValueError('Require bounded publisher local MP3')
    return p


def metadata(root):
    root=canonical_dir(root)
    readme=root/'README.md';tsv=root/'ss-corpus-en.tsv'
    if any(p.is_symlink() or not p.is_file() or p.stat().st_size>MAX_METADATA for p in (readme,tsv)):
        raise ValueError('Require bounded local publisher metadata')
    terms=readme.read_text(encoding='utf-8')
    if 'Creative Commons Zero (CC-0)' not in terms or 'not determine the identity of speakers' not in terms:
        raise PermissionError('Exact local CC0 and do-not-identify source terms required')
    with tsv.open(encoding='utf-8',newline='') as stream:
        rows=list(csv.DictReader(stream,delimiter='\t'))
    groups=defaultdict(set)
    for r in rows:
        if r['client_id']: groups[r['client_id']].add(r['split'])
    regional=priority.aliases()
    eligible=[r for r in rows if r['client_id'] and r['split']=='train' and groups[r['client_id']]=={'train'}
              and r['duration_ms'].isdigit() and 6000<=int(r['duration_ms'])<=10000 and (UK.search(r['accents']) or priority.lead(r['accents'],regional) is not None)]
    return root,readme,tsv,eligible


def source_row(root,r,path,pin):
    return {'id':row_hash(r)[:24],'source_sha256':pin,'relative_source':path.relative_to(root).as_posix(),
            'speaker_group_sha256':group_id(r),'metadata_row_sha256':row_hash(r),
            'publisher_duration_ms':int(r['duration_ms']),'split':'train','accent_lead':LEAD,
            'transcript_sha256':sha(r['transcription'].encode()),'training_eligible':False}


def plan(root,count=8,*,exclude=(),exclude_groups=(),workspace=None,prior_inventory=None,prior_writers=()):
    if type(count) is not int or not 1<=count<=MAX_CASES or any(not HEX.fullmatch(x) for x in (*exclude,*exclude_groups)):
        raise ValueError('Use bounded corpus count and exact excluded SHA-256 values')
    prior_pin=None
    if prior_inventory is not None:
        from .licensed_speech_exclusions import exclusions
        prior_sources,prior_groups,_,prior=exclusions(prior_inventory,writers=prior_writers)
        exclude=set(exclude)|prior_sources
        exclude_groups=set(exclude_groups)|prior_groups
        prior_pin=prior['inventory_sha256']
    root,readme,tsv,eligible=metadata(root)
    rows=[];groups=set(exclude_groups);pins=set(exclude)
    regional=priority.aliases()
    gaps,coverage_pin,coverage_status=priority.coverage_feedback(workspace)
    if coverage_status!='available':
        gaps,coverage_pin={},None
    elif not isinstance(coverage_pin,str) or not HEX.fullmatch(coverage_pin):
        raise ValueError('Missing approved coverage provenance')

    def accept(r):
        group=group_id(r)
        if group in groups:return False
        p=source_path(root,r);pin=file_sha(p)
        if pin in pins:return False
        rows.append(source_row(root,r,p,pin));groups.add(group);pins.add(pin)
        return True

    for _ in priority.ordered(eligible,regional,row_key=row_hash,
                              group_key=group_id,accept=accept,gaps=gaps):
        if len(rows)==count:break
    if len(rows)!=count: raise ValueError('Insufficient distinct eligible train-only source groups')
    return {'schema':SCHEMA,'source_kind':'licensed-corpus','publisher':PUBLISHER,'release':RELEASE,
            'license':LICENCE,'license_reference':'https://creativecommons.org/public-domain/cc0/',
            'readme_sha256':file_sha(readme),'metadata_sha256':file_sha(tsv),
            'selection':f'{priority.ADAPTIVE_POLICY if gaps else priority.POLICY}; alias map {row_hash(regional)}; approved coverage {coverage_status} {coverage_pin or "none"}; distinct train-only publisher pseudonymous groups, 6–10s; provisional regional leads; prior inventory {prior_pin or "none"}; no identity or qualification claims',
            'source_rows':rows,'training_eligible':False}


def validate_plan(root,manifest):
    root,readme,tsv,eligible=metadata(root)
    if (not isinstance(manifest,dict) or set(manifest)!={'schema','source_kind','publisher','release','license','license_reference','readme_sha256','metadata_sha256','selection','source_rows','training_eligible'}
            or manifest['schema']!=SCHEMA or manifest['source_kind']!='licensed-corpus' or manifest['publisher']!=PUBLISHER or manifest['release']!=RELEASE
            or manifest['license']!=LICENCE or manifest['license_reference']!='https://creativecommons.org/public-domain/cc0/'
            or manifest['readme_sha256']!=file_sha(readme) or manifest['metadata_sha256']!=file_sha(tsv)
            or manifest['training_eligible'] is not False or not isinstance(manifest['selection'],str) or not 1<=len(manifest['selection'])<=1000
            or not isinstance(manifest['source_rows'],list) or not 1<=len(manifest['source_rows'])<=MAX_CASES):
        raise ValueError('Invalid publisher-bound pending intake plan')
    lookup={row_hash(r):r for r in eligible}
    records=[];groups=set();pins=set();ids=set()
    for row in manifest['source_rows']:
        if not isinstance(row,dict) or set(row)!=ROW_KEYS: raise ValueError('Invalid pending source row')
        r=lookup.get(row['metadata_row_sha256'])
        if r is None: raise ValueError('Source not eligible train-only publisher metadata')
        path=source_path(root,r);pin=file_sha(path)
        if row!=source_row(root,r,path,pin) or row['speaker_group_sha256'] in groups or pin in pins or row['id'] in ids:
            raise ValueError('Source identity, duplicate or evidence mismatch')
        groups.add(row['speaker_group_sha256']);pins.add(pin);ids.add(row['id']);records.append((row,path))
    return records


def pcm_receipt(wav):
    if wav.is_symlink() or not wav.is_file() or wav.stat().st_size>1024*1024:
        raise ValueError('Invalid bounded prepared WAV')
    with wave.open(str(wav),'rb') as w:
        rate,channels,width,frames=w.getframerate(),w.getnchannels(),w.getsampwidth(),w.getnframes()
        if (rate,channels,width)!=(16000,1,2) or not 5.8<=frames/rate<=10.2 or w.getcomptype()!='NONE':
            raise ValueError('Invalid prepared native speech format/duration')
        pcm=w.readframes(frames)
        if len(pcm)!=frames*2: raise ValueError('Truncated PCM')
    return frames,sha(pcm)


def score_record(score,frames,fingerprint):
    if (not isinstance(score,dict) or score.get('model_fingerprint')!=fingerprint
            or score.get('backend')!='stemlab.speech_events' or score.get('frames')!=frames
            or score.get('accent_confirmed') is not False or score.get('training_eligible') is not False
            or type(score.get('passes')) is not bool or type(score.get('clean_fraction')) not in (int,float)
            or not 0<=score['clean_fraction']<=1 or type(score.get('windows')) is not int or score['windows']<1):
        raise ValueError('Invalid actual native speech-gate receipt')
    thresholds=score.get('thresholds')
    if (not isinstance(thresholds,dict) or set(thresholds)!={'speech_event_threshold','music_event_threshold','min_clean_fraction'}
            or any(type(v) not in (int,float) or not 0<v<=1 for v in thresholds.values())
            or score['passes']!=(score['clean_fraction']>=thresholds['min_clean_fraction'])
            or not isinstance(score.get('model_id'),str) or not isinstance(score.get('stemlab_version'),str)):
        raise ValueError('Native speech gate thresholds or provenance differ')
    return score


def row_result(row,wav,score_path,score,fingerprint):
    frames,pcm=pcm_receipt(wav)
    score_record(score,frames,fingerprint)
    return {**row,'wav':wav.name,'wav_sha256':file_sha(wav),'pcm_sha256':pcm,'frames':frames,'rate':16000,
            'score_sha256':file_sha(score_path),'speech_gate_pass':score['passes'],'clean_fraction':score['clean_fraction'],
            'review':'pending' if score['passes'] else 'held-acoustic','accent_confirmed':False,
            'training_eligible':False,'model_fingerprint':fingerprint}


def summary(directory,results,fingerprint):
    if len({r['pcm_sha256'] for r in results})!=len(results): raise ValueError('Duplicate decoded PCM')
    return {'schema':REPORT,'input_sha256':file_sha(directory/'input-manifest.json'),
            'results_sha256':file_sha(directory/'results.jsonl'),'source_count':len(results),'unique_pcm':len(results),
            'pending_review':sum(r['speech_gate_pass'] for r in results),'held_acoustic':sum(not r['speech_gate_pass'] for r in results),
            'native_ast_fingerprint':fingerprint,'training_eligible':False,'formal_qualification':False,'note':NOTE}


def audit(root,directory,*,fingerprint):
    if not isinstance(fingerprint,str) or not HEX.fullmatch(fingerprint):raise ValueError('Exact expected native gate fingerprint required')
    directory=canonical_dir(directory)
    plan_path=directory/'input-manifest.json'
    records=validate_plan(root,read_json(plan_path))
    results_path=directory/'results.jsonl'
    if results_path.is_symlink() or not results_path.is_file() or results_path.stat().st_size>MAX_METADATA:
        raise ValueError('Invalid bounded pending results journal')
    results=[json.loads(line) for line in results_path.read_text().splitlines()]
    if len(results)!=len(records):raise ValueError('Incomplete local pending cohort')
    for (row,_),result in zip(records,results):
        if not isinstance(result,dict) or set(result)!=RESULT_KEYS:raise ValueError('Invalid pending record')
        wav=directory/(row['id']+'.wav');score_path=directory/(row['id']+'.score.json')
        if score_path.is_symlink():raise ValueError('Invalid score path')
        score=read_json(score_path,1024*1024)
        if result!=row_result(row,wav,score_path,score,fingerprint):raise ValueError('Pending PCM or native score receipt changed')
    expected=summary(directory,results,fingerprint)
    if read_json(directory/'summary.json')!=expected:raise ValueError('Pending cohort summary differs')
    return {**expected,'pending_seconds':sum(r['frames'] for r in results if r['speech_gate_pass'])/16000,
            'held_seconds':sum(r['frames'] for r in results if not r['speech_gate_pass'])/16000,
            'source_kind':'licensed-corpus','audit_scope':'local artifact consistency, not independent qualification'}


def prepare(root,manifest_path,directory,*,fingerprint,config,acknowledge=False,gate_factory=SpeechGate,decoder=decode):
    if not acknowledge:raise PermissionError('Explicit CC0 and do-not-identify terms acknowledgement required')
    manifest_path=Path(manifest_path)
    manifest_pin=file_sha(manifest_path)
    records=validate_plan(root,read_json(manifest_path))
    directory=Path(directory)
    if not directory.is_absolute() or directory.resolve()!=directory or directory.exists() or not directory.parent.is_dir():
        raise ValueError('Choose fresh canonical private pending directory')
    if shutil.disk_usage(directory.parent).free<12*2**30:raise OSError('Insufficient disk reserve')
    if not isinstance(fingerprint,str) or not HEX.fullmatch(fingerprint):raise ValueError('Exact expected native gate fingerprint required')
    gate=gate_factory(config,device='cpu')
    if gate.fingerprint!=fingerprint:raise ValueError('Native gate identity mismatch')
    ffmpeg=resolve('ffmpeg')
    directory.mkdir(mode=0o700)
    with (directory/'input-manifest.json').open('xb') as dest:dest.write(manifest_path.read_bytes())
    if file_sha(directory/'input-manifest.json')!=manifest_pin:raise ValueError('Input plan changed')
    results=[]
    for row,source in records:
        if file_sha(source)!=row['source_sha256']:raise ValueError('Source audio changed')
        wav=directory/(row['id']+'.wav')
        decoder(source,wav,'mp3',12,ffmpeg)
        score=gate.score(wav)
        score_path=directory/(row['id']+'.score.json')
        score_path.write_text(json.dumps(score,sort_keys=True)+'\n')
        record=row_result(row,wav,score_path,score,fingerprint)
        if file_sha(source)!=row['source_sha256']:raise ValueError('Source audio changed')
        with (directory/'results.jsonl').open('a',encoding='utf-8') as f:
            f.write(json.dumps(record,sort_keys=True)+'\n');f.flush();os.fsync(f.fileno())
        results.append(record)
    (directory/'summary.json').write_text(json.dumps(summary(directory,results,fingerprint),sort_keys=True)+'\n')
    return audit(root,directory,fingerprint=fingerprint)


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    commands=ap.add_subparsers(dest='command',required=True)
    p=commands.add_parser('plan');p.add_argument('root',type=Path);p.add_argument('output',type=Path);p.add_argument('--count',type=int,default=8);p.add_argument('--exclude-source-sha256',action='append',default=[]);p.add_argument('--workspace',type=Path,help='Daemon workspace when different from the host default');p.add_argument('--prior-inventory',type=Path);p.add_argument('--prior-inventory-sha256')
    p=commands.add_parser('prepare');p.add_argument('root',type=Path);p.add_argument('manifest',type=Path);p.add_argument('output',type=Path);p.add_argument('--speech-config',type=Path,required=True);p.add_argument('--model-fingerprint',required=True);p.add_argument('--acknowledge-source-terms',action='store_true');p.add_argument('--workspace',type=Path,help='Daemon workspace for shared collection history')
    p=commands.add_parser('audit');p.add_argument('root',type=Path);p.add_argument('cohort',type=Path);p.add_argument('--model-fingerprint',required=True)
    a=ap.parse_args(argv)
    if a.command=='plan':
        if (a.prior_inventory is None)!=(a.prior_inventory_sha256 is None):
            ap.error('Supply both prior inventory path and its exact SHA-256')
        binding=None if a.prior_inventory is None else {'path':str(a.prior_inventory),'sha256':a.prior_inventory_sha256}
        from .licensed_collection_index import state_path,read,hashes
        state=state_path(a.workspace)
        if a.output.resolve().is_relative_to(state) or state.is_relative_to(a.output.resolve()):
            ap.error('Keep intake plan outside collection index state')
        index_doc=read(state)
        sources,groups,_=hashes(index_doc)
        result=plan(a.root,a.count,exclude=set(a.exclude_source_sha256)|sources,
                    exclude_groups=groups,workspace=a.workspace,
                    prior_inventory=binding,prior_writers=(a.output.resolve(),))
        result['selection']+=f'; collection index {row_hash(index_doc)}'
        fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as f:f.write(json.dumps(result,sort_keys=True)+'\n')
        result={'cases':len(result['source_rows']),'manifest_sha256':file_sha(a.output),'training_eligible':False}
    elif a.command=='prepare':
        if not a.acknowledge_source_terms:
            ap.error('Explicit source terms acknowledgement required')
        from .licensed_collection_index import state_path,locked,common_voice_plan
        root=canonical_dir(a.root)
        state=state_path(a.workspace)
        for protected in (root,a.output.resolve(),a.manifest.resolve(),a.speech_config.resolve()):
            if protected.is_relative_to(state) or state.is_relative_to(protected):
                ap.error('Keep collection index state separate from intake inputs and output')
        state=state_path(a.workspace,create=True)
        with locked(state) as collection:
            collection.require_room()
            sources,groups,pcms=collection.exclusions()
            records=validate_plan(root,read_json(a.manifest))
            if any(row['source_sha256'] in sources or row['speaker_group_sha256'] in groups for row,_ in records):
                raise ValueError('Manifest overlaps indexed historical collection; create a fresh plan')
            result=prepare(root,a.manifest,a.output,fingerprint=a.model_fingerprint,config=a.speech_config,acknowledge=True)
            from .licensed_speech_schedule import audited_pcm
            collision=bool(pcms & audited_pcm(a.output,result))
            collection.register(common_voice_plan(root,a.output,a.model_fingerprint,result))
            if collision:
                raise ValueError('Exact decoded PCM collision; retain output for operator inspection')
    else:result=audit(a.root,a.cohort,fingerprint=a.model_fingerprint)
    print(json.dumps(result,sort_keys=True))


if __name__=='__main__':
    main()
