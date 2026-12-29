"""Private, bounded prospective collection run ledger and exact-budget comparison.

A durable reservation precedes execution. Unknown/cancelled/blocked runs are
not zero exposure. No audio, text, source URL, grant or speaker is stored.
"""
import argparse
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import sqlite3

from . import synthesis_qualification as q

FILENAME='synthesis-collection-observations.sqlite'
SCHEMA='gobshite.collection-observation.v1'
MAX_RUNS=32768
ARMS=('adaptive','rotation')
REGION=re.compile(r'[a-z0-9][a-z0-9-]{0,63}')


def study(value):
    if value is None:
        return None
    if (not isinstance(value,dict) or set(value)!={'id','arm','screened_budget_seconds'}
            or value['arm'] not in ARMS or type(value['screened_budget_seconds']) is not int
            or not 1<=value['screened_budget_seconds']<=10**7):
        raise ValueError('Require a predeclared collection study, arm and screened budget')
    q.sha(value['id'])
    return dict(value)


def stamp(value):
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<10**11:
        raise ValueError('Invalid observation timestamp')
    return value


def context(plan_pin, comparison_pin, slot, region, declared):
    declared=study(declared)
    if not isinstance(region,str) or not REGION.fullmatch(region):
        raise ValueError('Invalid observation region')
    return {'plan_sha256':q.sha(plan_pin),'comparison_sha256':q.sha(comparison_pin),
            'source_slot_sha256':q.sha(slot),'region':region,
            'study':declared,'arm':declared['arm'] if declared else 'adaptive'}


def observation(ctx, cfg, status):
    from . import synthesis_schedule as schedule
    if (status.get('schema')!=schedule.STATUS or status.get('config_sha256')!=cfg['config_sha256']
            or status.get('training_authorized') is not False):
        raise ValueError('Observation does not bind the scheduled status')
    start=stamp(status['started_epoch'])
    state=status['status']
    body={'schema':SCHEMA,**ctx,'config_sha256':q.sha(cfg['config_sha256']),
          'started_epoch':start,'finished_epoch':None,'status':state,
          'counts':None,'training_authorized':False}
    if state=='running':
        return body
    if state not in ('waiting','blocked'):
        raise ValueError('Unknown collection observation status')
    end=stamp(status['finished_epoch'])
    if end<start:
        raise ValueError('Collection observation ends before start')
    body['finished_epoch']=end
    if state=='waiting':
        counts=schedule.validate_result(status['counts'],cfg)
        body['counts']={k:counts[k] for k in ('status','screened_seconds',
                         'speech_event_seconds','retained_clips')}
    return body


def key(body):
    return q.digest({k:body[k] for k in ('plan_sha256','source_slot_sha256','started_epoch')})


def _validate(body):
    fields={'schema','plan_sha256','comparison_sha256','source_slot_sha256','region',
            'study','arm','config_sha256','started_epoch','finished_epoch','status',
            'counts','training_authorized'}
    if (not isinstance(body,dict) or set(body)!=fields or body['schema']!=SCHEMA
            or body['training_authorized'] is not False):
        raise ValueError('Invalid collection observation')
    ctx=context(body['plan_sha256'],body['comparison_sha256'],body['source_slot_sha256'],
                body['region'],body['study'])
    if body['arm']!=ctx['arm']:
        raise ValueError('Observation study arm differs')
    q.sha(body['config_sha256'])
    start=stamp(body['started_epoch'])
    state=body['status']
    counts=body['counts']
    if state=='running':
        if body['finished_epoch'] is not None or counts is not None:
            raise ValueError('Unexpected running observation outcome')
    elif state in ('waiting','blocked'):
        if stamp(body['finished_epoch'])<start:
            raise ValueError('Invalid observation interval')
        if state=='blocked':
            if counts is not None:
                raise ValueError('Blocked exposure is unknown')
        else:
            from .synthesis_schedule import STOP_REASONS
            if (not isinstance(counts,dict) or set(counts)!={'status','screened_seconds',
                        'speech_event_seconds','retained_clips'} or counts['status'] not in STOP_REASONS):
                raise ValueError('Invalid observed counts')
            total,speech,retained=(counts[k] for k in ('screened_seconds','speech_event_seconds','retained_clips'))
            if (any(type(v) not in (int,float) or not math.isfinite(v) for v in (total,speech))
                    or not 0<=speech<=total<=10**7 or type(retained) is not int
                    or not 0<=3*retained<=total+1e-6):
                raise ValueError('Invalid observed exposure')
    else:
        raise ValueError('Unknown observation status')
    return body


class Ledger:
    """One local SQLite journal; never prune or overwrite unrelated data."""
    def __init__(self,path):
        self.path=Path(path)
        if (not self.path.is_absolute() or self.path.resolve()!=self.path
                or self.path.is_symlink() or self.path.is_junction()
                or not self.path.parent.is_dir()):
            raise ValueError('Invalid observation ledger path')

    @contextmanager
    def tx(self,*,write=False):
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Observation ledger must not be a link')
        if not self.path.exists():
            if not write:
                raise FileNotFoundError(self.path)
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            os.close(fd)
        if not self.path.is_file():
            raise ValueError('Require regular observation ledger')
        db=sqlite3.connect(self.path.as_uri()+('?mode=rw' if write else '?mode=ro'),
                           uri=True,timeout=5)
        try:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            version=db.execute('PRAGMA user_version').fetchone()[0]
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if version==0 and not tables and write:
                db.execute('CREATE TABLE observations (id TEXT PRIMARY KEY, body TEXT NOT NULL, sha256 TEXT NOT NULL)')
                db.execute('PRAGMA user_version=1')
            elif version!=1 or tables!={'observations'}:
                raise ValueError('Unknown observation ledger schema')
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def record(self,body):
        body=_validate(body)
        ident=key(body)
        payload=json.dumps(body,sort_keys=True,separators=(',',':'),allow_nan=False)
        digest=q.digest(body)
        with self.tx(write=True) as db:
            existing=db.execute('SELECT body,sha256 FROM observations WHERE id=?',(ident,)).fetchone()
            if body['status']=='running':
                if existing is not None:
                    raise ValueError('Repeated collection run reservation')
                if db.execute('SELECT count(*) FROM observations').fetchone()[0]>=MAX_RUNS:
                    raise ValueError('Observation ledger full; archive while stopped')
                db.execute('INSERT INTO observations VALUES (?,?,?)',(ident,payload,digest))
            else:
                if existing is None:
                    raise ValueError('Missing collection run reservation')
                old=_validate(json.loads(existing[0]))
                if q.digest(old)!=existing[1] or key(old)!=ident:
                    raise ValueError('Observation reservation digest differs')
                if old==body:
                    return
                immutable={k:v for k,v in old.items() if k not in ('status','finished_epoch','counts')}
                if old['status']!='running' or any(body[k]!=v for k,v in immutable.items()):
                    raise ValueError('Conflicting collection run outcome')
                db.execute('UPDATE observations SET body=?,sha256=? WHERE id=?',(payload,digest,ident))

    def read(self):
        with self.tx() as db:
            if db.execute("SELECT 1 FROM observations WHERE length(CAST(body AS BLOB))>8192 LIMIT 1").fetchone():
                raise ValueError('Observation exceeds record budget')
            rows=db.execute('SELECT id,body,sha256 FROM observations LIMIT ?',(MAX_RUNS+1,)).fetchall()
            if len(rows)>MAX_RUNS:
                raise ValueError('Observation ledger exceeds run budget')
        result=[]
        for ident,raw,digest in rows:
            if len(raw)>8192:
                raise ValueError('Observation exceeds record budget')
            body=_validate(json.loads(raw))
            if key(body)!=ident or q.digest(body)!=digest:
                raise ValueError('Observation digest differs')
            result.append(body)
        return result


def _prefix(rows, budget):
    exposure=speech=0.
    retained=runs=0
    regions={}
    previous=None
    seen=set()
    for row in sorted(rows,key=lambda r:r['started_epoch']):
        ident=key(row)
        if ident in seen:
            return {'status':'duplicate-run'}
        seen.add(ident)
        if previous is not None and row['started_epoch']<previous:
            return {'status':'overlapping-runs'}
        if row['status']!='waiting' or row['counts']['status']=='cancelled':
            return {'status':'unknown-exposure','attempts_before_block':runs}
        previous=row['finished_epoch']
        c=row['counts']
        exposure+=c['screened_seconds']
        speech+=c['speech_event_seconds']
        retained+=c['retained_clips']
        runs+=1
        reg=regions.setdefault(row['region'],{'screened_seconds':0.,'retained_clips':0})
        reg['screened_seconds']+=c['screened_seconds']
        reg['retained_clips']+=c['retained_clips']
        if exposure>budget+1e-6:
            return {'status':'budget-overshot','observed_screened_seconds':exposure}
        if math.isclose(exposure,budget,rel_tol=0.,abs_tol=1e-6):
            return {'status':'ready','screened_seconds':exposure,'speech_event_seconds':speech,
                    'retained_clips':retained,'successful_runs':runs,'regions':regions,
                    'speech_event_fraction':speech/exposure,
                    'retained_clips_per_screened_hour':3600*retained/exposure}
    return {'status':'insufficient-exposure','observed_screened_seconds':exposure}


def study_progress(rows, plan_pin, declared, comparison_pin):
    """Check the predeclared budget before the next authorised run."""
    declared=study(declared)
    if declared is None:
        raise ValueError('Require declared study')
    plan_pin=q.sha(plan_pin)
    comparison_pin=q.sha(comparison_pin)
    selected=[_validate(row) for row in rows if row['plan_sha256']==plan_pin]
    if any(row['study']!=declared or row['comparison_sha256']!=comparison_pin
           for row in selected):
        raise ValueError('Study observation binding changed')
    return _prefix(selected,declared['screened_budget_seconds'])


def compare(rows,adaptive_pin,rotation_pin):
    adaptive_pin,rotation_pin=q.sha(adaptive_pin),q.sha(rotation_pin)
    if adaptive_pin==rotation_pin:
        raise ValueError('Distinct predeclared study plans required')
    arms={arm:[_validate(row) for row in rows if row['plan_sha256']==pin]
          for arm,pin in (('adaptive',adaptive_pin),('rotation',rotation_pin))}
    if not all(arms.values()):
        raise ValueError('Both study arms require recorded observations')
    shared=set()
    for arm,items in arms.items():
        for row in items:
            declared=row['study']
            if declared is None or row['arm']!=arm:
                raise ValueError('Require prospectively declared matching study arms')
            shared.add((declared['id'],declared['screened_budget_seconds'],row['comparison_sha256']))
    if len(shared)!=1:
        raise ValueError('Study budget or non-arm plan configuration differs')
    _,budget,_=next(iter(shared))
    result={arm:_prefix(items,budget) for arm,items in arms.items()}
    ready=all(item['status']=='ready' for item in result.values())
    return {'schema':'gobshite.collection-screening-comparison.v1',
            'status':'ready' if ready else 'incomplete',
            'screened_budget_seconds':budget,'arms':result,
            'retained_clips_per_screened_hour_difference':(
                result['adaptive']['retained_clips_per_screened_hour']-
                result['rotation']['retained_clips_per_screened_hour'] if ready else None),
            'approved_yield_measured':False,'review_effort_measured':False,
            'randomised_trial':False,'causal_effect_established':False,'training_authorized':False}


def main():
    parser=argparse.ArgumentParser(description='Compare predeclared collection screening study arms offline')
    parser.add_argument('--ledger',required=True,type=Path)
    parser.add_argument('--adaptive-plan',required=True)
    parser.add_argument('--rotation-plan',required=True)
    parser.add_argument('--registry',type=Path,help='Existing private research corpus for current reviewed outcomes')
    parser.add_argument('--qualification',type=Path)
    parser.add_argument('--qualification-sha256')
    args=parser.parse_args()
    inputs=(args.registry,args.qualification,args.qualification_sha256)
    if any(v is not None for v in inputs) and not all(v is not None for v in inputs):
        parser.error('Corpus follow-up requires registry, qualification and qualification digest together')
    rows=Ledger(args.ledger.absolute()).read()
    result=compare(rows,args.adaptive_plan,args.rotation_plan)
    if args.registry is not None and result['status']=='ready':
        from . import synthesis_schedule as schedule
        from .synthesis_corpus import Corpus
        from .synthesis_collection_followup import report
        registry=schedule.local(str(args.registry.absolute()))
        qualification=schedule.local(str(args.qualification.absolute()))
        with qualification.open('rb') as stream:
            raw=stream.read(8*1024**2+1)
        if len(raw)>8*1024**2:
            raise ValueError('Qualification exceeds follow-up budget')
        result['corpus_followup']=report(Corpus(registry,research_only=True),rows,
            args.adaptive_plan,args.rotation_plan,qualification_report=json.loads(raw),
            qualification_sha256=args.qualification_sha256)
    print(json.dumps(result,sort_keys=True,indent=2))
    return 0 if result['status']=='ready' else 2


if __name__=='__main__':
    raise SystemExit(main())
