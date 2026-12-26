"""Operator-started, bounded spot sampling for initial acoustic review.

Unlike the qualified continuous monitor, this collects unclassified short
samples only in an explicitly authorised programme window.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import time
import tempfile

from .radio_capture import capture, stations, stream_url
from .radio_acoustic import read_json
from .dataset import write_jsonl
from .geezer_media import file_hash

SCHEMA='gobshite.radio-bootstrap.v1'


def timestamp(value):
    if not isinstance(value,str):
        raise ValueError('Expected an explicit timezone-aware programme time')
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError('Programme time must include a timezone')
    return t.astimezone(timezone.utc)


def load_plan(path):
    cfg=read_json(path)
    required={'schema','source_id','dialect','stream_url','programme','local_production_evidence',
              'permission_evidence','starts_at','ends_at','seconds','interval_seconds','max_clips'}
    if set(cfg)!=required or cfg['schema']!=SCHEMA:
        raise ValueError('Invalid radio bootstrap plan')
    source=next((r for r in stations(cfg['dialect'],confirmed_studios=True)
                 if r['id']==cfg['source_id']),None)
    if source is None:
        raise ValueError('Require a documented local studio for the chosen dialect')
    stream_url(cfg['stream_url'])
    for key in ('programme','local_production_evidence','permission_evidence'):
        v=cfg[key]
        if not isinstance(v,str) or not (1 if key=='programme' else 10)<=len(v.strip())<=(300 if key=='programme' else 2000):
            raise PermissionError('Require actual programme, local production and capture/retention evidence')
    start,end=timestamp(cfg['starts_at']),timestamp(cfg['ends_at'])
    if not 0<(end-start).total_seconds()<=4*3600:
        raise ValueError('Authorised programme window must be at most four hours')
    if (type(cfg['seconds']) is not int or not 10<=cfg['seconds']<=30
            or type(cfg['interval_seconds']) is not int or not 60<=cfg['interval_seconds']<=1800
            or type(cfg['max_clips']) is not int or not 1<=cfg['max_clips']<=20):
        raise ValueError('Use 10–30 second samples, 60–1800 second spacing and 1–20 clips')
    return cfg,source,start,end


def bootstrap(plan,output,*,capture_fn=capture,clock=lambda:datetime.now(timezone.utc),sleep=time.sleep,speech_gate=None,attempt_limit=None,expected_plan_hash=None):
    plan=Path(plan).resolve(strict=True)
    output=Path(output).resolve()
    before=file_hash(plan)
    cfg,source,start,end=load_plan(plan)
    if expected_plan_hash is not None and before!=expected_plan_hash:
        raise PermissionError('Programme plan differs from pinned schedule')
    if file_hash(plan)!=before:
        raise PermissionError('Programme plan changed during validation')
    if attempt_limit is not None and (type(attempt_limit) is not int or not 1<=attempt_limit<=cfg['max_clips']):
        raise ValueError('Invalid attempt limit')
    attempts=cfg['max_clips'] if attempt_limit is None else attempt_limit
    now=clock()
    if not start<=now<end:
        raise PermissionError('Start only during the authorised programme window')
    if (end-now).total_seconds()<cfg['seconds']+15:
        raise PermissionError('Insufficient remaining programme time')
    if output.exists() or plan.is_relative_to(output):
        raise FileExistsError('Choose a new capture directory')
    output.mkdir(parents=True,exist_ok=False,mode=0o700)
    successes=0
    attempted=0
    failures=0
    filtered=0
    status='completed'
    # No infinite reconnect or unbounded recording. Failures consume attempts.
    try:
        for i in range(attempts):
            now=clock()
            if file_hash(plan)!=before:
                status='plan-changed'
                break
            if not start<=now or (end-now).total_seconds()<cfg['seconds']+15:
                status='programme-window-ended'
                break
            attempted+=1
            dest=output/f'clip-{i+1:04d}'
            try:
                with tempfile.TemporaryDirectory(prefix='.bootstrap-',dir=output) as folder:
                    staged=Path(folder)/'capture'
                    receipt=capture_fn(cfg['source_id'],cfg['stream_url'],staged,seconds=cfg['seconds'],
                             permission_evidence=cfg['permission_evidence'],programme=cfg['programme'])
                    if (not start<=timestamp(receipt['capture_started_utc'])<=timestamp(receipt['capture_ended_utc'])<=end
                            or file_hash(plan)!=before):
                        raise PermissionError('Capture outside authorised window or changed plan')
                    speech=None
                    if speech_gate is not None:
                        speech=speech_gate.score(staged/'sample.wav')
                        if speech.get('training_eligible') is not False or speech.get('accent_confirmed') is not False or type(speech.get('passes')) is not bool:
                            raise ValueError('Invalid speech gate receipt')
                    if file_hash(plan)!=before:
                        raise PermissionError('Programme plan changed during scoring')
                    # Capture receipt is immutable; publish only checked samples.
                    write_jsonl(staged/'bootstrap.jsonl',[{
                        'schema':'gobshite.radio-bootstrap-clip.v1',
                        'plan_sha256':before,'capture_receipt_sha256':file_hash(staged/'receipt.jsonl'),
                        'target_dialect':cfg['dialect'],'local_studio':source['local_studio'],
                        'local_production_evidence':cfg['local_production_evidence'],
                        'programme_window':{'starts_at':cfg['starts_at'],'ends_at':cfg['ends_at']},
                        'selection':'speech-filtered spot sample' if speech is not None else 'unclassified spot sample',
                        'speech_gate':speech,'accent_confirmed':False,
                        'training_eligible':False}])
                    if speech is None or speech['passes']:
                        staged.rename(dest)
                        successes+=1
                    else:
                        filtered+=1
            except (OSError,ValueError,RuntimeError):
                failures+=1
                # Stop on repeated failures rather than hammer the broadcaster.
                if failures>=3:
                    status='capture-failure-limit'
                    break
            if i+1<attempts:
                remaining=(end-clock()).total_seconds()-cfg['seconds']-15
                if remaining<cfg['interval_seconds']:
                    status='programme-window-ended'
                    break
                sleep(cfg['interval_seconds'])
    except KeyboardInterrupt:
        status='operator-stopped'
    report={'schema':'gobshite.radio-bootstrap-summary.v1','plan_sha256':before,
            'source_id':cfg['source_id'],'target_dialect':cfg['dialect'],
            'attempted':attempted,'captured':successes,'filtered':filtered,'failed':failures,'status':status,
            'training_cases_created':0,'output':str(output),
            'next_action':'review actual single-speaker speech and separate training permissions'}
    write_jsonl(output/'summary.jsonl',[report])
    return report
