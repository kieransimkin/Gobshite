"""Discover local captures and stage immutable, explicitly permissioned ASR plans.

No capture, inference, grant creation, scheduler activation or training here.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import wave

from .dataset import write_jsonl
from .geezer_media import file_hash
from .radio_acoustic import read_json, REVISION
from .radio_bootstrap import load_plan as load_capture_plan, timestamp
from .radio_review import clip_record
from .radio_transcription import SCHEMA as PLAN_SCHEMA, model_files, model_fingerprint
from .daemon import Lease

SCHEMA = 'gobshite.radio-asr-permissions.v1'
HEX = re.compile(r'[0-9a-f]{64}')
PLAN_NAME = re.compile(r'plan-([0-9a-f]{64})\.json')
MAX_ENTRIES = 10000
MAX_HISTORY = 1000


def digest(value):
    if not isinstance(value, str) or not HEX.fullmatch(value):
        raise ValueError('Expected SHA-256 digest')
    return value


def regular(value, *, directory=False):
    p = Path(value)
    if p.is_symlink() or p.is_junction() or not (p.is_dir() if directory else p.is_file()):
        raise ValueError('Expected local regular permission, plan or capture path')
    return p.resolve(strict=True)


def overlap(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def evidence(value):
    if not isinstance(value, str) or not 10 <= len(value.strip()) <= 1600 or '\0' in value:
        raise PermissionError('Explicit local transcription and retention permission evidence required')
    return value.strip()


def bound_json(path, limit):
    before = file_hash(path)
    obj = read_json(path, limit=limit)
    if file_hash(path) != before:
        raise ValueError('Input changed while reading')
    return obj, before


def permissions(path):
    obj, before = bound_json(path, 4*1024*1024)
    if (set(obj) != {'schema','model','device','vad_mode','clips','capture_plans'}
            or obj['schema'] != SCHEMA or obj['device'] not in ('cpu','cuda')
            or obj['vad_mode'] not in ('speech','full')):
        raise ValueError('Invalid transcription permission inventory')
    model = obj['model']
    if (not isinstance(model,dict) or set(model) != {'path','model_id','revision'}
            or not isinstance(model['path'],str) or not Path(model['path']).is_absolute()
            or not isinstance(model['model_id'],str) or not 1 <= len(model['model_id']) <= 160
            or not isinstance(model['revision'],str) or not REVISION.fullmatch(model['revision'])):
        raise ValueError('Explicit local ASR model and immutable revision required')
    model_path = regular(model['path'], directory=True)
    exact, scopes, bindings = {}, {}, [(path,before)]
    if (not isinstance(obj['clips'],list) or len(obj['clips'])>5000
            or not isinstance(obj['capture_plans'],list) or len(obj['capture_plans'])>100):
        raise ValueError('Invalid permission entry count')
    for row in obj['clips']:
        if not isinstance(row,dict) or set(row) != {'audio_sha256','receipt_sha256','bootstrap_sha256','transcription_permission_evidence'}:
            raise ValueError('Invalid exact clip permission')
        audio, receipt = digest(row['audio_sha256']), digest(row['receipt_sha256'])
        sidecar = row['bootstrap_sha256']
        if sidecar is not None:
            digest(sidecar)
        if audio in exact:
            raise ValueError('Duplicate exact clip permission')
        exact[audio] = (receipt, sidecar, evidence(row['transcription_permission_evidence']))
    for row in obj['capture_plans']:
        if not isinstance(row,dict) or set(row) != {'path','sha256','transcription_permission_evidence'}:
            raise ValueError('Invalid capture-plan permission')
        if not isinstance(row['path'],str) or not Path(row['path']).is_absolute():
            raise ValueError('Use absolute capture plan paths')
        p = regular(row['path'])
        h = digest(row['sha256'])
        if file_hash(p) != h or h in scopes:
            raise ValueError('Capture permission plan changed or duplicated')
        cfg, _, start, end = load_capture_plan(p)
        if file_hash(p) != h:
            raise ValueError('Capture permission plan changed while reading')
        scopes[h] = (cfg,start,end,evidence(row['transcription_permission_evidence']))
        bindings.append((p,h))
    return obj, model_path, exact, scopes, bindings


def known_audio(path):
    obj, h = bound_json(path, 4*1024*1024)
    if (obj.get('schema') != PLAN_SCHEMA or not isinstance(obj.get('clips'),list)
            or not 1 <= len(obj['clips']) <= 500):
        raise ValueError('Invalid prior or held-out ASR plan')
    hashes = [digest(row['audio_sha256']) for row in obj['clips'] if isinstance(row,dict)]
    if len(hashes) != len(obj['clips']) or len(hashes) != len(set(hashes)):
        raise ValueError('Invalid or duplicate prior plan audio')
    return set(hashes), h


def capture_dirs(root):
    """Only root clips and one session level; bound even irrelevant entries."""
    count = 0
    found = []
    for p in root.iterdir():
        count += 1
        if count > MAX_ENTRIES:
            raise ValueError('Capture scan exceeds entry limit; use a smaller root')
        if p.is_symlink() or p.is_junction() or not p.is_dir():
            continue
        if p.name.startswith('clip-'):
            found.append(p)
            continue
        for q in p.iterdir():
            count += 1
            if count > MAX_ENTRIES:
                raise ValueError('Capture scan exceeds entry limit; use a smaller root')
            if q.name.startswith('clip-') and not q.is_symlink() and not q.is_junction() and q.is_dir():
                found.append(q)
    return sorted(found, key=lambda p:p.relative_to(root).as_posix())


def permission_for(root, row, exact, scopes):
    audio = row['audio_sha256']
    if audio in exact:
        receipt, sidecar, proof = exact[audio]
        if (receipt,sidecar) != (row['receipt_sha256'],row['bootstrap_sha256']):
            raise ValueError('Explicit clip permission does not match capture evidence')
        return 'Exact clip permission: ' + proof
    if row['bootstrap_sha256'] is None or not scopes:
        return None  # Monitor receipt time is not a verified programme window.
    clip = root / row['clip']
    sidecar, side_hash = bound_json(regular(clip/'bootstrap.jsonl'), 256*1024)
    if side_hash != row['bootstrap_sha256']:
        raise ValueError('Capture sidecar changed')
    plan_hash = sidecar.get('plan_sha256')
    if plan_hash not in scopes:
        return None
    cfg,start,end,proof = scopes[plan_hash]
    receipt, receipt_hash = bound_json(regular(clip/'receipt.jsonl'), 256*1024)
    if (receipt_hash != row['receipt_sha256'] or receipt.get('schema') != 'gobshite.radio-capture.v1'
            or receipt.get('source_id') != cfg['source_id'] or receipt.get('programme') != cfg['programme']
            or receipt.get('stream_url') != cfg['stream_url']
            or receipt.get('permission_evidence') != cfg['permission_evidence'].strip()
            or sidecar.get('target_dialect') != cfg['dialect']
            or sidecar.get('local_production_evidence') != cfg['local_production_evidence']
            or sidecar.get('programme_window') != {'starts_at':cfg['starts_at'],'ends_at':cfg['ends_at']}
            or not start <= timestamp(receipt.get('capture_started_utc')) < timestamp(receipt.get('capture_ended_utc')) <= end):
        raise ValueError('Capture outside exact authorised bootstrap scope')
    return 'Capture-plan SHA-256 ' + plan_hash + '; transcription permission: ' + proof


def build(root, inventory, output_dir, *, heldout, prior=(), limit=100, progress=None,
          expected_model_fingerprint=None):
    """Produce one content-addressed plan; deduplicate against the entire local spool."""
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError('Use 1–500 clips per generated plan')
    if not 1 <= len(heldout) <= 100 or len(prior)>100:
        raise ValueError('Supply held-out plans explicitly; at most 100 prior plans')
    root, inventory, output_dir = regular(root,directory=True), regular(inventory), regular(output_dir,directory=True)
    progress = progress or (lambda _:None)
    progress('Validating local transcription permission inventory')
    obj, model, exact, scopes, bindings = permissions(inventory)
    excluded, scheduled = set(), set()
    for path, dest in [(p,excluded) for p in heldout] + [(p,scheduled) for p in prior]:
        p = regular(path)
        hashes,h = known_audio(p)
        dest.update(hashes)
        bindings.append((p,h))
    if any(overlap(output_dir,p) for p in (root,model,*(p for p,_ in bindings))):
        raise ValueError('Keep plan spool separate from protected sources, model and inputs')
    if overlap(root,model):
        raise ValueError('Keep model snapshot separate from capture root')
    lock = output_dir/'.radio-plan-builder.lock'
    if lock.is_symlink() or lock.is_junction():
        raise ValueError('Plan spool lock cannot be a link')
    with Lease(lock):
        history = []
        for index,p in enumerate(output_dir.iterdir(),1):
            if index > MAX_ENTRIES:
                raise ValueError('Plan spool exceeds scan limit')
            match = PLAN_NAME.fullmatch(p.name)
            if not match:
                if p.name.startswith('plan-'):
                    raise ValueError('Unrecognised plan history filename')
                continue
            p = regular(p)
            hashes,h = known_audio(p)
            if h != match.group(1):
                raise ValueError('Generated plan history changed')
            scheduled.update(hashes)
            history.append((p,h))
            if len(history)>MAX_HISTORY:
                raise ValueError('Plan history exceeds limit; archive explicitly with prior plan references')
        progress('Discovering capture directories')
        clips = capture_dirs(root)
        chosen, counts, seen = [], Counter(), set()
        for index,clip in enumerate(clips,1):
            progress(f'Checking capture {index}/{len(clips)}')
            try:
                regular(clip/'receipt.jsonl')
                regular(clip/'sample.wav')
                sidecar = clip/'bootstrap.jsonl'
                if sidecar.exists() or sidecar.is_symlink() or sidecar.is_junction():
                    regular(sidecar)
                row = clip_record(root,clip.relative_to(root))
            except (OSError,ValueError,KeyError,TypeError,wave.Error,EOFError) as exc:
                counts['invalid_capture'] += 1
                continue
            h = row['audio_sha256']
            if h in excluded:
                counts['heldout'] += 1
            elif h in scheduled:
                counts['already_planned'] += 1
            elif h in seen:
                counts['duplicate_audio'] += 1
            else:
                proof = permission_for(root,row,exact,scopes)
                if proof is None:
                    counts['unpermissioned'] += 1
                    continue
                seen.add(h)
                if len(chosen) >= limit:
                    counts['remaining_permissioned'] += 1
                    continue
                chosen.append((row,proof))
        progress('Rechecking pinned permissions and plan history')
        if any(file_hash(p)!=h for p,h in [*bindings,*history]):
            raise ValueError('Permission or plan history changed')
        if not chosen:
            return {'status':'no-new-permissioned-clips','counts':dict(counts),'planned':0,
                    'training_authorized':False}
        progress('Hashing local ASR model snapshot')
        hashes = model_files(model)
        cfg = {k:obj[k] for k in ('model','device','vad_mode')}
        fingerprint = model_fingerprint(cfg,hashes)
        if expected_model_fingerprint is not None and fingerprint != expected_model_fingerprint:
            raise ValueError('ASR model differs from the pinned queue fingerprint')
        plan = {'schema':PLAN_SCHEMA,**cfg,'clips':[
            {**{k:row[k] for k in ('clip','audio_sha256','receipt_sha256','bootstrap_sha256')},
             'transcription_permission_evidence':('Permission inventory SHA-256 '+bindings[0][1]+'; '+proof)}
            for row,proof in chosen]}
        # Match the existing atomic writer's exact byte format.
        payload = (json.dumps(plan,ensure_ascii=False,sort_keys=True)+'\n').encode('utf-8')
        if len(payload)>4*1024*1024:
            raise ValueError('Generated plan exceeds size limit')
        plan_hash = hashlib.sha256(payload).hexdigest()
        dest = output_dir/f'plan-{plan_hash}.json'
        progress('Rechecking selected captures before plan publication')
        if (any(clip_record(root,row['clip'])!=row for row,_ in chosen)
                or any(file_hash(p)!=h for p,h in [*bindings,*history])
                or model_files(model)!=hashes):
            raise ValueError('Selected capture, permission, history or model changed')
        write_jsonl(dest,[plan])
        return {'status':'planned','plan':str(dest),'plan_sha256':plan_hash,'model_fingerprint':fingerprint,
                'planned':len(chosen),'counts':dict(counts),'training_authorized':False}
