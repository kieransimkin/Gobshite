"""Persistent, single-attempt radio sampler. Host-owned inventory, no REST access."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import time

from .dataset import write_jsonl
from .geezer_media import file_hash
from .radio_acoustic import read_json, HEX
from .radio_bootstrap import bootstrap, load_plan
from .radio_speech import SpeechGate

SCHEMA='gobshite.radio-schedule.v1'


def inventory(path):
    path=Path(path).resolve(strict=True)
    before=file_hash(path)
    obj=read_json(path)
    if (set(obj)!={'schema','speech_config','speech_sha256','device','daily_limit','plans'}
            or obj['schema']!=SCHEMA or obj['device'] not in ('cpu','cuda')
            or type(obj['daily_limit']) is not int or not 1<=obj['daily_limit']<=100
            or not isinstance(obj['plans'],list) or not 1<=len(obj['plans'])<=100):
        raise ValueError('Invalid radio schedule inventory')
    def pinned(relative,sha):
        if not isinstance(relative,str) or Path(relative).is_absolute() or not isinstance(sha,str) or not HEX.fullmatch(sha):
            raise ValueError('Expected relative inventory path and SHA-256')
        p=(path.parent/relative).resolve(strict=True)
        if not p.is_relative_to(path.parent) or not p.is_file() or file_hash(p)!=sha:
            raise ValueError('Pinned inventory file mismatch')
        return p
    speech=pinned(obj['speech_config'],obj['speech_sha256'])
    plans=[]
    seen=set()
    for r in obj['plans']:
        if not isinstance(r,dict) or set(r)!={'path','sha256'}:
            raise ValueError('Expected pinned programme plan')
        p=pinned(r['path'],r['sha256'])
        cfg,_,start,end=load_plan(p)
        if file_hash(p)!=r['sha256'] or r['sha256'] in seen:
            raise ValueError('Changed or duplicate programme plan')
        seen.add(r['sha256'])
        for old in plans:
            if old['source_id']==cfg['source_id'] and max(start,old['start'])<min(end,old['end']):
                raise ValueError('Overlapping programme plans for the same station')
        plans.append({'path':p,'sha256':r['sha256'],'start':start,'end':end,
                      **{k:cfg[k] for k in ('source_id','dialect','seconds','interval_seconds','max_clips')}})
    if file_hash(path)!=before:
        raise ValueError('Schedule changed during validation')
    return {'path':path,'sha256':before,'speech':speech,'speech_sha256':obj['speech_sha256'],
            'device':obj['device'],'daily_limit':obj['daily_limit'],'plans':plans}


def create(path,speech,plans,*,device='cpu',daily_limit=24):
    """Freeze operator-authored plans into a new local inventory; no capture."""
    path=Path(path).resolve()
    if path.exists():
        raise FileExistsError('Choose a new schedule inventory')
    if not path.parent.is_dir():
        raise FileNotFoundError('Create the private schedule directory first')
    def entry(p):
        p=Path(p).resolve(strict=True)
        if not p.is_file() or not p.is_relative_to(path.parent):
            raise ValueError('Keep configuration and plans inside the schedule directory')
        return {'path':p.relative_to(path.parent).as_posix(),'sha256':file_hash(p)}
    model=entry(speech)
    obj={'schema':SCHEMA,'speech_config':model['path'],'speech_sha256':model['sha256'],
         'device':device,'daily_limit':daily_limit,'plans':[entry(p) for p in plans]}
    import os
    fd,name=tempfile.mkstemp(prefix='.schedule-',dir=path.parent)
    os.close(fd)
    tmp=Path(name)
    try:
        write_jsonl(tmp,[obj],overwrite=True)
        inventory(tmp)
        write_jsonl(path,[obj])
    finally:
        tmp.unlink(missing_ok=True)
    return {'inventory':str(path),'plans':len(obj['plans']),'daily_limit':daily_limit,'started':False}


def connect(state):
    db=sqlite3.connect(state/'schedule.sqlite3',timeout=15)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('''CREATE TABLE IF NOT EXISTS attempts(
        id INTEGER PRIMARY KEY, plan_sha256 TEXT NOT NULL, source_id TEXT NOT NULL,
        dialect TEXT NOT NULL, day TEXT NOT NULL, started REAL NOT NULL,
        finished REAL, status TEXT NOT NULL, captured INTEGER NOT NULL DEFAULT 0,
        filtered INTEGER NOT NULL DEFAULT 0, failed INTEGER NOT NULL DEFAULT 0)''')
    db.commit()
    return db


def reserve(db,inv,now):
    """Persist the attempt before touching the network. No crash replay."""
    stamp=now.timestamp()
    day=now.date().isoformat()
    db.execute('BEGIN IMMEDIATE')
    try:
        if db.execute("SELECT 1 FROM attempts WHERE status='running' LIMIT 1").fetchone():
            raise RuntimeError('An attempt is running or interrupted; stop worker and inspect before recovery')
        today=db.execute('SELECT COUNT(*) FROM attempts WHERE day=?',(day,)).fetchone()[0]
        if today>=inv['daily_limit']:
            db.commit()
            return None
        candidates=[]
        for p in inv['plans']:
            if not p['start']<=now or (p['end']-now).total_seconds()<p['seconds']+15:
                continue
            count,last,failures=db.execute('''SELECT COUNT(*),MAX(COALESCE(finished,started)),
                  COALESCE(SUM(failed),0) FROM attempts WHERE plan_sha256=?''',(p['sha256'],)).fetchone()
            if count>=p['max_clips'] or failures>=3 or (last is not None and stamp-last<p['interval_seconds']):
                continue
            # Space repeated connections to the same broadcaster even when
            # an operator replaces a programme plan with a new pinned plan.
            last_station=db.execute('SELECT MAX(COALESCE(finished,started)) FROM attempts WHERE source_id=?',
                                    (p['source_id'],)).fetchone()[0]
            if last_station is not None and stamp-last_station<p['interval_seconds']:
                continue
            dialect_count=db.execute('SELECT COUNT(*) FROM attempts WHERE day=? AND dialect=?',
                                      (day,p['dialect'])).fetchone()[0]
            candidates.append((dialect_count,count,p['end'],p['sha256'],p))
        if not candidates:
            db.commit()
            return None
        p=min(candidates,key=lambda x:x[:4])[-1]
        cur=db.execute('''INSERT INTO attempts(plan_sha256,source_id,dialect,day,started,status)
                          VALUES (?,?,?,?,?,'running')''',(p['sha256'],p['source_id'],p['dialect'],day,stamp))
        ident=cur.lastrowid
        db.commit()
        return ident,p
    except BaseException:
        db.rollback()
        raise


def tick(state,inv,gate,*,clock=lambda:datetime.now(timezone.utc),collector=bootstrap):
    if file_hash(inv['path'])!=inv['sha256'] or file_hash(inv['speech'])!=inv['speech_sha256']:
        raise PermissionError('Schedule or speech configuration changed; restart after review')
    with closing(connect(state)) as db:
        selected=reserve(db,inv,clock())
        if selected is None:
            return {'status':'idle'}
        ident,p=selected
        # Every attempt gets a distinct directory, even if interrupted.
        dest=state/'captures'/f'attempt-{ident:08d}'
        try:
            report=collector(p['path'],dest,speech_gate=gate,attempt_limit=1,
                             expected_plan_hash=p['sha256'],clock=clock)
            captured,filtered,failed=(report[k] for k in ('captured','filtered','failed'))
            if any(type(v) is not int or v not in (0,1) for v in (captured,filtered,failed)) or captured+filtered+failed>1:
                raise ValueError('Invalid collector counters')
            status='captured' if captured else 'filtered' if filtered else 'failed' if failed else 'skipped'
        except (OSError,ValueError,RuntimeError,KeyError,TypeError):
            captured,filtered,failed,status=0,0,1,'failed'
        with db:
            db.execute('UPDATE attempts SET finished=?,status=?,captured=?,filtered=?,failed=? WHERE id=?',
                       (clock().timestamp(),status,captured,filtered,failed,ident))
        return {'status':status,'attempt':ident,'source_id':p['source_id'],'dialect':p['dialect'],
                'captured':captured,'filtered':filtered,'failed':failed,'training_cases_created':0}


def run(path,state,*,once=False):
    inv=inventory(path)
    state=Path(state).resolve()
    state.mkdir(parents=True,mode=0o700,exist_ok=True)
    gate=SpeechGate(inv['speech'],device=inv['device'])
    if file_hash(inv['speech'])!=inv['speech_sha256']:
        raise PermissionError('Speech configuration changed during model load')
    while True:
        result=tick(state,inv,gate)
        if once:
            return result
        if result['status']!='idle':
            print(json.dumps(result),flush=True)
        time.sleep(15)


def status(state):
    state=Path(state).resolve(strict=True)
    if not (state/'schedule.sqlite3').is_file():
        raise FileNotFoundError('Radio schedule state not initialized')
    with closing(connect(state)) as db:
        rows=[dict(r) for r in db.execute('''SELECT source_id,dialect,COUNT(*) AS attempts,
               SUM(captured) AS captured,SUM(filtered) AS filtered,SUM(failed) AS failed
               FROM attempts GROUP BY source_id,dialect ORDER BY source_id,dialect''')]
        running=[dict(r) for r in db.execute("SELECT id,source_id,dialect,started FROM attempts WHERE status='running'")]
        today=db.execute('SELECT COUNT(*) FROM attempts WHERE day=?',
                         (datetime.now(timezone.utc).date().isoformat(),)).fetchone()[0]
    return {'stations':rows,'running':running,'attempts_today_utc':today,
            'capture_root':str(state/'captures'),'training_cases_created':0}


def recover(state,*,confirm_stopped=False):
    if not confirm_stopped:
        raise PermissionError('Stop the radio worker before explicit interruption recovery')
    state=Path(state).resolve(strict=True)
    if not (state/'schedule.sqlite3').is_file():
        raise FileNotFoundError('Radio schedule state not initialized')
    with closing(connect(state)) as db,db:
        cur=db.execute("UPDATE attempts SET status='interrupted',failed=1,finished=? WHERE status='running'",
                       (time.time(),))
        return {'interrupted':cur.rowcount,'replayed':0}
