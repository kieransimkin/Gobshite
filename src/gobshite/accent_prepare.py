"""Prepare explicitly reviewed speech intervals, never infer an accent or permission."""
from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
from collections import defaultdict

from .accent_training import SCHEMA, OTHER, SPLITS, MAX_CASES, GROUP, HEX, plan
from .dataset import write_jsonl
from .geezer_media import file_hash
from .radio_acoustic import read_json, read_pcm, RATE
from .style import DIALECTS

INPUT='gobshite.accent-preparation.v1'
FORMATS={'.wav':'wav','.mp3':'mp3','.flac':'flac','.ogg':'ogg'}
MAX_SOURCE=128*1024*1024


def reviewed_intervals(manifest):
    manifest=Path(manifest).resolve(strict=True)
    obj=read_json(manifest,limit=16*1024*1024)
    if (set(obj)!={'schema','labels','independence_evidence','cases'} or obj['schema']!=INPUT
            or not isinstance(obj['labels'],list) or not 2<=len(obj['labels'])<=len(DIALECTS)+1
            or any(not isinstance(l,str) or l not in (*DIALECTS,OTHER) for l in obj['labels'])
            or len(set(obj['labels']))!=len(obj['labels']) or OTHER not in obj['labels']
            or not isinstance(obj['independence_evidence'],str)
            or not 20<=len(obj['independence_evidence'].strip())<=2000
            or not isinstance(obj['cases'],list) or not 1<=len(obj['cases'])<=MAX_CASES):
        raise ValueError('Expected reviewed regional audio preparation manifest')
    records=[]
    sources={}
    speakers={}
    original_hashes={}
    intervals=defaultdict(list)
    for r in obj['cases']:
        if (not isinstance(r,dict) or set(r)!={'audio','sha256','label','split','speaker_group','source_group',
                  'reviewer','attribution_evidence','rights_evidence','allow_training',
                  'clean_speech_confirmed','start_ms','end_ms'}):
            raise ValueError('Expected reviewed clean single-speaker interval')
        if (r['allow_training'] is not True or r['clean_speech_confirmed'] is not True
                or r['label'] not in obj['labels'] or r['split'] not in SPLITS
                or any(not isinstance(r[k],str) or not GROUP.fullmatch(r[k]) for k in ('speaker_group','source_group'))
                or any(not isinstance(r[k],str) or not 10<=len(r[k].strip())<=2000
                       for k in ('attribution_evidence','rights_evidence'))
                or not isinstance(r['reviewer'],str) or not 1<=len(r['reviewer'].strip())<=100):
            raise PermissionError('Explicit reviewed accent, clean speech, rights and source/speaker groups required')
        a,b=r['start_ms'],r['end_ms']
        if type(a) is not int or type(b) is not int or not 0<=a<b<=86400000 or not 3000<=b-a<=10000:
            raise ValueError('Require a reviewed 3–10 second interval')
        if not isinstance(r['audio'],str) or not isinstance(r['sha256'],str) or not HEX.fullmatch(r['sha256']):
            raise ValueError('Source audio and SHA-256 required')
        raw=Path(r['audio'])
        audio=(manifest.parent/raw).resolve(strict=True)
        if (raw.is_absolute() or not audio.is_relative_to(manifest.parent)
                or not audio.is_file() or audio.suffix.lower() not in FORMATS
                or not 0<audio.stat().st_size<=MAX_SOURCE):
            raise ValueError('Use bounded local WAV/MP3/FLAC/Ogg files inside manifest directory')
        if audio not in original_hashes:
            original_hashes[audio]=file_hash(audio)
        if original_hashes[audio]!=r['sha256']:
            raise ValueError('Source audio hash mismatch')
        if speakers.setdefault(r['speaker_group'],(r['split'],r['label']))!=(r['split'],r['label']):
            raise ValueError('Speaker crosses split or label')
        if sources.setdefault(r['source_group'],r['split'])!=r['split']:
            raise ValueError('Source group crosses split')
        # Even a copied source with a different pathname or group alias cannot cross splits.
        key=r['sha256']
        for prev_a,prev_b,prev_split in intervals[key]:
            if prev_split!=r['split'] or max(a,prev_a)<min(b,prev_b):
                raise ValueError('Source recording crosses splits or reviewed intervals overlap')
        intervals[key].append((a,b,r['split']))
        records.append((audio,r))
    return obj,records,file_hash(manifest)


def decode_interval(executable,source,dest,start_ms,end_ms):
    # Force a local demuxer, no network protocols, no shell. Decode from the
    # beginning to avoid inaccurate compressed-audio seeking.
    try:
        subprocess.run([executable,'-nostdin','-hide_banner','-loglevel','error','-n',
                        '-protocol_whitelist','file,pipe','-f',FORMATS[source.suffix.lower()],
                        '-i',str(source),'-ss',f'{start_ms/1000:.3f}',
                        '-t',f'{(end_ms-start_ms)/1000:.3f}','-map','0:a:0',
                        '-vn','-sn','-dn','-ar',str(RATE),'-ac','1',
                        '-c:a','pcm_s16le','-f','wav',str(dest)],
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                       check=True,timeout=90)
    except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
        raise RuntimeError('Local interval decoding failed') from exc
    pcm=read_pcm(dest)
    if abs(len(pcm)//2-(end_ms-start_ms)*RATE//1000)>16:
        raise ValueError('Source interval incomplete or decoded duration mismatch')


def prepare(manifest,output,*,decoder=decode_interval):
    manifest=Path(manifest).resolve(strict=True)
    output=Path(output).resolve()
    if output.exists() or manifest.is_relative_to(output):
        raise FileExistsError('Choose a fresh output directory')
    obj,records,input_hash=reviewed_intervals(manifest)
    executable=shutil.which('ffmpeg')
    if not executable:
        raise FileNotFoundError('FFmpeg must be installed and on PATH')
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.accent-preparation-',dir=output.parent) as folder:
        staging=Path(folder)
        (staging/'clips').mkdir()
        cases=[]
        receipts=[]
        for i,(source,r) in enumerate(records):
            if file_hash(source)!=r['sha256']:
                raise ValueError('Source changed before decoding')
            name=f'clips/{i:05d}.wav'
            dest=staging/name
            decoder(executable,source,dest,r['start_ms'],r['end_ms'])
            pcm=read_pcm(dest)
            if abs(len(pcm)//2-(r['end_ms']-r['start_ms'])*RATE//1000)>16:
                raise ValueError('Prepared clip duration mismatch')
            if file_hash(source)!=r['sha256']:
                raise ValueError('Source changed during decoding')
            case={k:v for k,v in r.items() if k not in ('audio','sha256','start_ms','end_ms','clean_speech_confirmed')}
            case.update(audio=name,sha256=file_hash(dest))
            cases.append(case)
            receipts.append({'audio':name,'sha256':case['sha256'],'original_sha256':r['sha256'],
                             'start_ms':r['start_ms'],'end_ms':r['end_ms'],
                             'transform':'local ffmpeg mono PCM16 16000 Hz'})
        frozen={'schema':SCHEMA,'labels':obj['labels'],'independence_evidence':obj['independence_evidence'],'cases':cases}
        write_jsonl(staging/'manifest.json',[frozen])
        # Use the actual trainer validator, including coverage and duplicate
        # decoded audio checks. A partial or under-covered dataset is not published.
        result=plan(staging/'manifest.json')
        if file_hash(manifest)!=input_hash or any(file_hash(p)!=r['sha256'] for p,r in records):
            raise ValueError('Reviewed preparation inputs changed')
        report={**result,'preparation_manifest_sha256':input_hash,'output':str(output),
                'manifest':str(output/'manifest.json'),'radio_qualified':False}
        write_jsonl(staging/'preparation-receipts.jsonl',receipts)
        write_jsonl(staging/'summary.jsonl',[report])
        # Reserve destination; no overwrite of user-owned output.
        output.mkdir(mode=0o700,exist_ok=False)
        try:
            for child in staging.iterdir():
                child.rename(output/child.name)
        except BaseException:
            # Leave explicit incomplete output for inspection rather than delete user data.
            raise
    return report
