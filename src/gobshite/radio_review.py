"""Local review of radio bootstrap and monitor clips; no automatic labels."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import tempfile
import wave

from .accent_prepare import INPUT, reviewed_intervals
from .accent_training import OTHER, MAX_CASES
from .dataset import write_jsonl
from .geezer_media import file_hash
from .radio_acoustic import read_json, read_pcm, RATE
from .style import DIALECTS

SCHEMA='gobshite.radio-accent-review.v1'


def clip_record(root, relative):
    raw=Path(relative)
    clip=(root/raw).resolve(strict=True)
    if raw.is_absolute() or (root/raw).is_symlink() or not clip.is_relative_to(root) or not clip.is_dir() or not clip.name.startswith('clip-'):
        raise ValueError('Expected a local clip directory inside review root')
    receipt_path=clip/'receipt.jsonl'
    receipt=read_json(receipt_path)
    kind=receipt.get('schema')
    if kind not in ('gobshite.radio-capture.v1','gobshite.radio-monitor.v1'):
        raise ValueError('Unknown radio capture receipt')
    if receipt.get('training_eligible') is not False or receipt.get('review')!='pending':
        raise ValueError('Expected immutable pending radio capture')
    receipt_hash=file_hash(receipt_path)
    sidecar_hash=None
    if kind=='gobshite.radio-capture.v1':
        sidecar=clip/'bootstrap.jsonl'
        meta=read_json(sidecar)
        if (meta.get('schema')!='gobshite.radio-bootstrap-clip.v1'
                or meta.get('capture_receipt_sha256')!=receipt_hash
                or meta.get('training_eligible') is not False):
            raise ValueError('Bootstrap source receipt mismatch')
        sidecar_hash=file_hash(sidecar)
        target=meta['target_dialect']
        production=meta['local_production_evidence']
    else:
        target=receipt['target_dialect']
        production=receipt['local_production_evidence']
    if target not in DIALECTS or not isinstance(production,str) or len(production.strip())<10:
        raise ValueError('Require documented programme provenance and a search target')
    if receipt.get('audio',{}).get('path')!='sample.wav':
        raise ValueError('Invalid capture audio locator')
    wav=clip/'sample.wav'
    if not wav.resolve(strict=True).is_relative_to(root) or wav.is_symlink():
        raise ValueError('Audio must be a local regular capture file')
    h=file_hash(wav)
    if h!=receipt['audio']['sha256']:
        raise ValueError('Capture audio hash mismatch')
    pcm=read_pcm(wav)
    if file_hash(wav)!=h or file_hash(receipt_path)!=receipt_hash or (sidecar_hash is not None and file_hash(sidecar)!=sidecar_hash):
        raise ValueError('Capture changed during verification')
    return {'clip':clip.relative_to(root).as_posix(),'audio':wav.relative_to(root).as_posix(),
            'audio_sha256':h,'receipt_sha256':receipt_hash,'bootstrap_sha256':sidecar_hash,
            'duration_ms':len(pcm)//2*1000//RATE,'source_id':receipt['source_id'],
            'target_dialect':target,'programme':receipt.get('programme'),
            'received_utc':receipt.get('received_utc',receipt.get('capture_started_utc'))}


def child_output(root,output):
    output=Path(output).resolve()
    if output.parent!=root or output.exists():
        raise FileExistsError('Choose a new output file directly inside the radio review root')
    return output


def init(root,output):
    root=Path(root).resolve(strict=True)
    output=child_output(root,output)
    dirs=[]
    # Support a single capture session or a parent of several sessions.
    # No recursive traversal of arbitrary filesystem trees.
    for p in sorted(root.iterdir()):
        if p.is_symlink() or not p.is_dir():
            continue
        if p.name.startswith('clip-'):
            dirs.append(p)
        else:
            dirs.extend(q for q in sorted(p.glob('clip-*')) if q.is_dir() and not q.is_symlink())
        if len(dirs)>MAX_CASES:
            raise ValueError('Too many clips; review smaller batches')
    cases=[]
    skipped=Counter()
    seen=set()
    for clip in dirs:
        try:
            row=clip_record(root,clip.relative_to(root))
        except (ValueError,OSError,KeyError,TypeError,wave.Error,EOFError) as exc:
            skipped[type(exc).__name__]+=1
            continue
        if row['audio_sha256'] in seen:
            skipped['duplicate-audio']+=1
            continue
        seen.add(row['audio_sha256'])
        cases.append({**row,'decision':'pending','label':None,'split':None,
                      'speaker_group':None,'source_group':None,'start_ms':None,'end_ms':None,
                      'reviewer':None,'attribution_evidence':None,'rights_evidence':None,
                      'clean_speech_confirmed':False,'allow_training':False})
    # A pretty printed file is easier to review with an ordinary text editor.
    import json
    import os
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=root,
                                     prefix='.review-',delete=False) as f:
        temp=Path(f.name)
        try:
            json.dump({'schema':SCHEMA,'independence_evidence':None,'cases':cases},f,indent=2,ensure_ascii=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.link(temp,output)
    finally:
        temp.unlink(missing_ok=True)
    return {'review_file':str(output),'pending':len(cases),'skipped':dict(skipped),'training_cases_created':0}


def export(root,review,output):
    root=Path(root).resolve(strict=True)
    output=child_output(root,output)
    review=Path(review).resolve(strict=True)
    before=file_hash(review)
    obj=read_json(review,limit=16*1024*1024)
    if (set(obj)!={'schema','independence_evidence','cases'} or obj['schema']!=SCHEMA
            or not isinstance(obj['cases'],list) or not 1<=len(obj['cases'])<=MAX_CASES):
        raise ValueError('Invalid local radio review file')
    cases=[]
    seen=set()
    status=Counter()
    for row in obj['cases']:
        if not isinstance(row,dict) or row.get('decision') not in ('pending','rejected','approved'):
            raise ValueError('Explicit review decision required')
        status[row['decision']]+=1
        if row['decision']!='approved':
            continue
        current=clip_record(root,row['clip'])
        if any(row.get(k)!=v for k,v in current.items()):
            raise ValueError('Capture or immutable review metadata changed')
        if current['audio_sha256'] in seen:
            raise ValueError('Duplicate approved capture')
        seen.add(current['audio_sha256'])
        a,b=row.get('start_ms'),row.get('end_ms')
        if type(a) is not int or type(b) is not int or not 0<=a<b<=current['duration_ms'] or not 3000<=b-a<=10000:
            raise ValueError('Select an actual reviewed 3–10 second interval inside the capture')
        case={k:row.get(k) for k in ('label','split','speaker_group','source_group','reviewer',
                'attribution_evidence','rights_evidence','allow_training','clean_speech_confirmed','start_ms','end_ms')}
        case.update(audio=current['audio'],sha256=current['audio_sha256'])
        cases.append(case)
    if not cases:
        raise ValueError('No explicitly approved training intervals')
    labels={r['label'] for r in cases}
    if any(l not in (*DIALECTS,OTHER) for l in labels) or OTHER not in labels or len(labels)<2:
        raise ValueError('Review must include target and competing-accent examples')
    manifest={'schema':INPUT,'labels':sorted(labels),'independence_evidence':obj['independence_evidence'],'cases':cases}
    # Run the actual interval validator before publishing. Coverage is checked
    # by accent-prepare; small partial batches can still be exported for audit.
    import os
    fd,name=tempfile.mkstemp(prefix='.review-export-',dir=root)
    os.close(fd)
    tmp=Path(name)
    try:
        write_jsonl(tmp,[manifest],overwrite=True)
        reviewed_intervals(tmp)
        if file_hash(review)!=before:
            raise ValueError('Review changed during export')
        write_jsonl(output,[manifest])
    finally:
        tmp.unlink(missing_ok=True)
    return {'output':str(output),'decisions':dict(status),'approved_intervals':len(cases),
            'labels':sorted(labels),'training_started':False,
            'next_action':'accent-prepare checks decoded clips and full trainer coverage'}
