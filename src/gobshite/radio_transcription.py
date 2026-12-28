"""Local, source-bound radio ASR. No automatic accent labels or training admission."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile

from .dataset import write_jsonl
from .geezer_media import file_hash
from .radio_acoustic import RATE, read_json, REVISION
from .radio_review import clip_record
from .stemlab_audio import analyse, local_model, timing_evidence

SCHEMA='gobshite.radio-transcription-plan.v1'


def model_files(root):
    local_model(root)
    files={}
    for p in sorted(root.iterdir()):
        if p.is_symlink() or p.is_junction():
            raise ValueError('Use a complete local ASR snapshot without links')
        if p.is_file():
            files[p.name]=file_hash(p)
    return files


def load_plan(path,root):
    obj=read_json(path,limit=4*1024*1024)
    if (set(obj)!={'schema','model','device','vad_mode','clips'} or obj['schema']!=SCHEMA
            or obj['device'] not in ('cpu','cuda') or obj['vad_mode'] not in ('speech','full')
            or not isinstance(obj['clips'],list) or not 1<=len(obj['clips'])<=500):
        raise ValueError('Invalid local radio transcription plan')
    m=obj['model']
    if (not isinstance(m,dict) or set(m)!={'path','model_id','revision'}
            or not isinstance(m['path'],str) or not Path(m['path']).is_absolute()
            or not isinstance(m['model_id'],str) or not 1<=len(m['model_id'])<=160
            or not isinstance(m['revision'],str) or not REVISION.fullmatch(m['revision'])):
        raise ValueError('Require explicit local model identity and revision')
    rows=[]
    seen=set()
    for row in obj['clips']:
        if (not isinstance(row,dict) or set(row)!={'clip','audio_sha256','receipt_sha256','bootstrap_sha256','transcription_permission_evidence'}
                or not isinstance(row['clip'],str)
                or not isinstance(row['transcription_permission_evidence'],str)
                or not 10<=len(row['transcription_permission_evidence'].strip())<=2000):
            raise PermissionError('Require a reviewed recording and explicit local transcription/retention basis')
        current=clip_record(root,row['clip'])
        if any(row[k]!=current[k] for k in ('audio_sha256','receipt_sha256','bootstrap_sha256')):
            raise ValueError('Capture receipt or source audio changed')
        if current['audio_sha256'] in seen:
            raise ValueError('Duplicate recording in transcription plan')
        seen.add(current['audio_sha256'])
        rows.append((current,row['transcription_permission_evidence']))
    return obj,rows


def validate_receipt(saved, current, permission, cfg, plan_hash, fingerprint):
    """Check receipt structure and input bindings before counting completed work."""
    expected={'schema':'gobshite.radio-transcript.v1','capture':current,
              'plan_sha256':plan_hash,'model_fingerprint':fingerprint,'model':cfg['model'],
              'transcription_permission_evidence':permission,'review':'pending'}
    def invalid():
        raise ValueError('Existing transcript receipt does not match input or timing evidence')
    if (not isinstance(saved,dict) or any(saved.get(k)!=v for k,v in expected.items())
            or saved.get('training_eligible') is not False or saved.get('accent_confirmed') is not False):
        invalid()
    ev=saved.get('timing_evidence')
    if (not isinstance(ev,dict) or ev.get('schema')!='gobshite.stemlab-speech.v1'
            or ev.get('crop_sha256')!=current['audio_sha256']
            or ev.get('source_sample_rate')!=RATE or ev.get('source_start_frame')!=0
            or ev.get('device')!=cfg['device'] or ev.get('vad_mode')!=cfg['vad_mode']
            or not isinstance(ev.get('stemlab_version'),str) or not ev['stemlab_version'].strip()
            or not isinstance(ev.get('flags'),list) or any(not isinstance(f,str) for f in ev['flags'])):
        invalid()
    frames=ev.get('source_end_frame')
    if type(frames) is not int or frames<=0 or frames*1000//RATE!=current['duration_ms']:
        invalid()
    duration=frames/RATE
    def interval(row):
        if not isinstance(row,dict):
            invalid()
        a,b=row.get('start_seconds'),row.get('end_seconds')
        if (type(a) not in (int,float) or type(b) not in (int,float)
                or not math.isfinite(a) or not math.isfinite(b) or not 0<=a<=b<=duration+0.1):
            invalid()
    segments=ev.get('segments')
    if not isinstance(segments,list) or not 1<=len(segments)<=1000:
        invalid()
    texts=[]
    total_words=0
    for segment in segments:
        interval(segment)
        text=segment.get('text')
        words=segment.get('words')
        if not isinstance(text,str) or not text.strip() or not isinstance(words,list):
            invalid()
        texts.append(text.strip())
        total_words+=len(words)
        if total_words>4000:
            invalid()
        for word in words:
            interval(word)
            token,prob=word.get('word'),word.get('probability')
            if (not isinstance(token,str) or not token.strip() or len(token)>256
                    or type(prob) not in (int,float) or not math.isfinite(prob) or not 0<=prob<=1):
                invalid()
    if saved.get('transcript')!=' '.join(texts):
        invalid()


def model_fingerprint(cfg, model_hashes):
    return hashlib.sha256(json.dumps({'model':cfg['model'],'files':model_hashes,
                    'device':cfg['device'],'vad_mode':cfg['vad_mode']},sort_keys=True).encode()).hexdigest()


def receipt_identity(current, fingerprint, plan_hash):
    return hashlib.sha256(json.dumps({'capture':current,'model':fingerprint,'plan':plan_hash},
                           sort_keys=True).encode()).hexdigest()


def transcribe(root,plan,output,*,limit=20,analyser=analyse,
               expected_plan_hash=None,expected_model_fingerprint=None,min_free_bytes=0):
    root=Path(root).resolve(strict=True)
    plan=Path(plan).resolve(strict=True)
    output=Path(output).resolve()
    if type(limit) is not int or not 1<=limit<=100:
        raise ValueError('Use 1–100 clips per batch')
    if root.is_relative_to(output) or output.is_relative_to(root) or plan.is_relative_to(output):
        raise ValueError('Keep transcript output separate from capture root and plan')
    if type(min_free_bytes) is not int or min_free_bytes<0:
        raise ValueError('Invalid disk space floor')
    before=file_hash(plan)
    if expected_plan_hash is not None and before!=expected_plan_hash:
        raise ValueError('Pinned transcription plan changed')
    cfg,rows=load_plan(plan,root)
    model=Path(cfg['model']['path']).resolve(strict=True)
    if model.is_relative_to(output) or output.is_relative_to(model):
        raise ValueError('Keep transcript output separate from model snapshot')
    model_hashes=model_files(model)
    fingerprint=model_fingerprint(cfg, model_hashes)
    if expected_model_fingerprint is not None and fingerprint!=expected_model_fingerprint:
        raise ValueError('Pinned transcription model changed')
    if file_hash(plan)!=before:
        raise ValueError('Transcription plan changed')
    output.mkdir(parents=True,mode=0o700,exist_ok=True)
    counts=Counter()
    # Stable per-source + model identity: restart skips only a validated receipt.
    for current,permission in rows:
        ident=receipt_identity(current, fingerprint, before)
        dest=output/(ident+'.json')
        if dest.is_symlink() or dest.is_junction():
            raise ValueError('Existing transcript receipt must be a local regular file')
        if dest.exists():
            if not dest.is_file():
                raise ValueError('Existing transcript receipt must be a local regular file')
            saved=read_json(dest,limit=4*1024*1024)
            validate_receipt(saved,current,permission,cfg,before,fingerprint)
            counts['existing']+=1
            continue
        if counts['transcribed']+counts['failed']>=limit:
            counts['remaining']+=1
            continue
        if file_hash(plan)!=before or clip_record(root,current['clip'])!=current:
            raise ValueError('Transcription input changed')
        if min_free_bytes and shutil.disk_usage(output).free<min_free_bytes:
            raise RuntimeError('Insufficient free disk space for next ASR clip')
        if expected_model_fingerprint is not None and model_files(model)!=model_hashes:
            raise ValueError('Pinned ASR model changed before inference')
        try:
            with tempfile.TemporaryDirectory(prefix='.radio-asr-',dir=output) as tmp:
                wav=Path(tmp)/'sample.wav'
                shutil.copyfile(root/current['audio'],wav)
                if file_hash(wav)!=current['audio_sha256']:
                    raise ValueError('Capture changed while copying')
                from .radio_acoustic import read_pcm
                frames=len(read_pcm(wav))//2
                report,release=analyser(wav,model,cfg['device'],vad_mode=cfg['vad_mode'])
                transcript,evidence=timing_evidence(report,release,rate=RATE,start_frame=0,
                        end_frame=frames,audio_sha256=current['audio_sha256'])
                if not transcript.strip():
                    raise ValueError('No recognised speech')
                if file_hash(wav)!=current['audio_sha256']:
                    raise ValueError('Analysis changed source WAV')
            if file_hash(plan)!=before or clip_record(root,current['clip'])!=current:
                raise ValueError('Transcription input changed after inference')
            if model_files(model)!=model_hashes:
                raise ValueError('ASR model changed during inference')
            write_jsonl(dest,[{'schema':'gobshite.radio-transcript.v1','capture':current,
                'plan_sha256':before,'model_fingerprint':fingerprint,'model':cfg['model'],
                'transcription_permission_evidence':permission,'transcript':transcript,
                'timing_evidence':evidence,'review':'pending','accent_confirmed':False,
                'training_eligible':False}])
            counts['transcribed']+=1
        except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:
            counts['failed']+=1
            # Never log source transcript or credentials on a model failure.
            print(json.dumps({'status':'transcription-failed','clip_hash':current['audio_sha256'],
                              'reason':type(exc).__name__}),flush=True)
    return {'output':str(output),'counts':dict(counts),'training_cases_created':0}
