"""Offline integration of region rotation, source isolation and backpressure."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json

import pytest

from gobshite import synthesis_collection_plan as plan
from gobshite import synthesis_schedule as schedule
from gobshite import synthesis_qualification as q
from test_synthesis_schedule import setup, write, counts
from test_synthesis_pending import sample


@pytest.fixture
def collection(setup):
    state, path, cfg, _, grant = setup
    root = state.parent.parent
    rows = []
    for i, region in enumerate(('south-east','south-east','north-east','scotland')):
        directory = root/f'queue-{i}'
        directory.mkdir()
        permission = root/f'grant-{i}.json'
        source = root/f'source-{i}.json'
        g = {**grant, 'source_id': f'fixture-{i}'}
        write(permission,g)
        child = {**cfg, 'permission':str(permission), 'permission_sha256':q.digest(g),
                 'retention':{'directory':str(directory),'max_clips':1,'max_bytes':1024**2,'ttl_seconds':60}}
        write(source,child)
        rows.append({'region':region,'config':str(source),'config_sha256':q.digest(child)})
    obj = {'schema':plan.SCHEMA,'interval_seconds':60,'sources':rows}
    path = root/'collection.json'
    write(path,obj)
    return state,path,obj


def tick(worker):
    worker.next_check = 0
    return worker.tick(lambda: None)


def test_region_rotation_persists_and_global_cadence(collection, monkeypatch):
    state,path,obj=collection
    clock=[schedule.time.time()]
    monkeypatch.setattr(schedule.time,'time',lambda:clock[0])
    seen=[]
    def execute(self,cfg,stopping):
        assert not stopping()
        assert json.loads(self.path.read_text())['status']=='running'
        seen.append(cfg['grant']['source_id'])
        return counts(cfg)
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',execute)
    for i in range(4):
        # Instantiate a fresh controller to exercise durable source ordering.
        worker=plan.CollectionPlan(state,config=path)
        assert tick(worker)
        assert not tick(worker)
        clock[0]+=61
    assert len(set(seen))==4
    region={f'fixture-{i}':r['region'] for i,r in enumerate(obj['sources'])}
    assert len({region[s] for s in seen[:3]})==3
    assert not (state/schedule.FILENAME).exists()
    assert len(list(state.glob('synthesis-source-*.json')))==4
    from gobshite import synthesis_collection_observations as observations
    rows=observations.Ledger(state/observations.FILENAME).read()
    assert len(rows)==4
    assert all(r['status']=='waiting' and r['study'] is None and r['arm']=='adaptive' for r in rows)
    assert all(r['counts']['screened_seconds']==3. for r in rows)


def test_revoked_and_failed_source_do_not_block_other_sources(collection, monkeypatch):
    state,path,obj=collection
    clock=[schedule.time.time()]
    monkeypatch.setattr(schedule.time,'time',lambda:clock[0])
    # Make north-east revoked without changing its pinned child schedule.
    child=json.loads(open(obj['sources'][2]['config'],encoding='utf-8').read())
    grant=json.loads(open(child['permission'],encoding='utf-8').read())
    write(Path(child['permission']),{**grant,'revoked':True})
    seen=[]
    def execute(self,cfg,stopping):
        seen.append(cfg['grant']['source_id'])
        if cfg['grant']['source_id']=='fixture-3':
            raise RuntimeError('fixture source failure')
        return counts(cfg)
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',execute)
    worker=plan.CollectionPlan(state,config=path)
    assert tick(worker)
    clock[0]+=61
    assert tick(worker)
    clock[0]+=61
    assert tick(worker)
    assert set(seen)=={'fixture-0','fixture-1','fixture-3'}
    clock[0]+=61
    assert not tick(worker)


def test_full_queue_is_skipped(collection, monkeypatch):
    state,path,obj=collection
    cfg=schedule.load(obj['sources'][2]['config'],state)
    queue=plan.Pending(cfg['retention'],permission_provider=lambda:schedule._grant(cfg),
                       permission_sha256=cfg['permission_sha256'])
    assert queue.stage(*sample(cfg),cfg)==1
    assert not plan.capacity(cfg)
    seen=[]
    def execute(self,cfg,stopping):
        seen.append(cfg['grant']['source_id'])
        return counts(cfg)
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',execute)
    assert tick(plan.CollectionPlan(state,config=path))
    assert seen==['fixture-3']
    queue.discard(queue.pending()[0])
    assert plan.capacity(cfg)


def test_plan_pin_and_cross_source_paths(collection, monkeypatch):
    state,path,obj=collection
    pin,_,_=plan.inventory(path,state)
    worker=plan.CollectionPlan(state,config=path)
    worker.bind(pin)
    write(path,{**obj,'interval_seconds':61})
    assert not tick(worker)
    child=json.loads(open(obj['sources'][0]['config'],encoding='utf-8').read())
    other=json.loads(open(obj['sources'][1]['config'],encoding='utf-8').read())
    child['scratch_root']=other['retention']['directory']
    write(Path(obj['sources'][0]['config']),child)
    obj['sources'][0]['config_sha256']=q.digest(child)
    write(path,obj)
    with pytest.raises(ValueError,match='Overlapping'):
        plan.inventory(path,state)


def test_pinned_child_config_cannot_change_before_launch(collection,monkeypatch):
    state,path,obj=collection
    entry=obj['sources'][0]
    child=schedule.SynthesisSchedule(state,config=entry['config'],expected_config_sha256=entry['config_sha256'])
    cfg=json.loads(open(entry['config'],encoding='utf-8').read())
    cfg['interval_seconds']=901
    write(Path(entry['config']),cfg)
    assert not child.tick(lambda:pytest.fail('Unexpected model unload'))
    assert not child.path.exists()


def test_future_grant_waits_and_single_source_switch_requires_recovery(collection,monkeypatch):
    state,path,obj=collection
    entry=obj['sources'][2]
    cfg=json.loads(Path(entry['config']).read_text())
    grant=json.loads(Path(cfg['permission']).read_text())
    grant['valid_from_utc']=(datetime.now(timezone.utc)+timedelta(minutes=20)).isoformat()
    write(Path(cfg['permission']),grant)
    cfg['permission_sha256']=q.digest(grant)
    write(Path(entry['config']),cfg)
    entry['config_sha256']=q.digest(cfg)
    write(path,obj)
    seen=[]
    def execute(self,cfg,stopping):
        seen.append(cfg['grant']['source_id'])
        return counts(cfg)
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',execute)
    assert tick(plan.CollectionPlan(state,config=path))
    assert seen==['fixture-3']
    single=schedule.SynthesisSchedule(state,config=obj['sources'][0]['config'])
    assert not single.tick(lambda:pytest.fail('Unexpected single-source model unload'))


def test_adaptive_plan_prioritises_shortfall_then_yield(collection, monkeypatch):
    state,path,obj=collection
    now=schedule.time.time()
    monkeypatch.setattr(schedule.time,'time',lambda:now)
    obj['adaptive']={'target_pending_seconds':{'south-east':60,'north-east':30,'scotland':30},
                     'max_wait_seconds':900}
    for i,entry in enumerate(obj['sources']):
        config=Path(entry['config'])
        cfg=json.loads(config.read_text(encoding='utf-8'))
        cfg['retention']['max_clips']=2
        write(config,cfg)
        entry['config_sha256']=q.digest(cfg)
        loaded=schedule.load(config,state)
        if i in (2,3):
            queue=plan.Pending(loaded['retention'],permission_provider=lambda cfg=loaded:schedule._grant(cfg),
                               permission_sha256=loaded['permission_sha256'])
            assert queue.stage(*sample(loaded),loaded)==1
        # All sources have completed a run and are now eligible. Source 1 has
        # the strongest observed yield, but sources 2 and 3 already have PCM.
        result=counts(cfg)
        if i==1:
            result.update(retained_clips=1,speech_event_seconds=3.)
        slot=q.digest({'config':str(config)})
        write(state/f'synthesis-source-{slot}.json',{'schema':schedule.STATUS,
            'config_sha256':entry['config_sha256'],'status':'waiting',
            'started_epoch':now-120,'finished_epoch':now-90,
            'next_due_epoch':now-1,'counts':result,'training_authorized':False})
    write(path,obj)
    seen=[]
    def execute(self,cfg,stopping):
        seen.append(cfg['grant']['source_id'])
        return counts(cfg)
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',execute)
    assert tick(plan.CollectionPlan(state,config=path))
    assert seen==['fixture-1']
    report=json.loads((state/plan.COVERAGE).read_text(encoding='utf-8'))
    assert report['schema']==plan.COVERAGE_SCHEMA
    assert report['plan_sha256']==q.digest(obj)
    assert report['regions']['north-east']['pending_seconds']==3
    assert report['regions']['south-east']['shortfall_seconds']==60
    assert report['regions']['south-east']['yield_observations']==2
    efficiency=report['efficiency']
    south=efficiency['regions']['south-east']
    assert south['successful_screening_runs']==2
    assert south['screened_seconds']==6.
    assert south['speech_event_seconds']==5.
    assert south['retained_clips_per_screened_hour']==600.
    assert south['observed_matched_approved_seconds'] is None
    assert not efficiency['approval_feedback_complete']
    assert report['training_authorized'] is False


def test_adaptive_coverage_excludes_revoked_sources(collection,monkeypatch):
    state,path,obj=collection
    obj['adaptive']={'target_pending_seconds':{'south-east':60,'north-east':30,'scotland':30},
                     'max_wait_seconds':900}
    cfg=schedule.load(obj['sources'][2]['config'],state)
    queue=plan.Pending(cfg['retention'],permission_provider=lambda:schedule._grant(cfg),
                       permission_sha256=cfg['permission_sha256'])
    assert queue.stage(*sample(cfg),cfg)==1
    write(cfg['grant_path'],{**cfg['grant'],'revoked':True})
    write(path,obj)
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',lambda self,cfg,stopping:counts(cfg))
    assert tick(plan.CollectionPlan(state,config=path))
    report=json.loads((state/plan.COVERAGE).read_text(encoding='utf-8'))
    assert report['regions']['north-east']['live_sources']==0
    assert report['regions']['north-east']['pending_seconds']==0
    # Reporting never extends permission or silently deletes the revoked row.
    with queue.tx() as db:
        assert db.execute('SELECT count(*) FROM clips').fetchone()[0]==1


def test_linguistic_targets_wire_into_live_coverage(collection, monkeypatch):
    from gobshite import synthesis_linguistic_coverage as lc
    state,path,obj=collection
    target={'phrase-a':{'kind':'phrase','tokens':['how','ay'],'min_clips':3}}
    obj['adaptive']={'target_pending_seconds':{'south-east':60,'north-east':30,'scotland':30},
                     'max_wait_seconds':900,'linguistic_targets':{'north-east':target}}
    cfg=schedule.load(obj['sources'][2]['config'],state)
    spool=plan.Pending(cfg['retention'],permission_provider=lambda:schedule._grant(cfg),
                       permission_sha256=cfg['permission_sha256'])
    assert spool.stage(*sample(cfg),cfg)==1
    seen=[]
    def scan(db, entries, pin, grant_pin):
        assert entries==target
        assert pin==cfg['config_sha256'] and grant_pin==cfg['permission_sha256']
        assert db.execute('SELECT count(*) FROM clips').fetchone()[0]==1
        seen.append(True)
        return {'scanned_clips':1,'truncated':False,'hits':{'phrase-a':1}}
    monkeypatch.setattr(lc,'scan',scan)
    write(path,obj)
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',lambda self,cfg,stopping:counts(cfg))
    assert tick(plan.CollectionPlan(state,config=path))
    assert seen
    report=json.loads((state/plan.COVERAGE).read_text(encoding='utf-8'))
    ling=report['regions']['north-east']['linguistic']
    assert ling['targets']['phrase-a']['matched_clips']==1
    assert ling['hypotheses_only'] is True
    assert 'how' not in json.dumps(report)


def test_study_arm_only_changes_comparison_selection(collection,monkeypatch):
    from gobshite import synthesis_collection_observations as observations
    state,path,obj=collection
    obj['study']={'id':'f'*64,'arm':'adaptive','screened_budget_seconds':30}
    write(path,obj)
    adaptive,_,rows=plan.inventory(path,state)
    shared=rows[0]['comparison_sha256']
    obj['study']['arm']='rotation'
    write(path,obj)
    rotation,_,rows=plan.inventory(path,state)
    assert rotation!=adaptive
    assert rows[0]['comparison_sha256']==shared
    seen=[]
    original=plan.CollectionPlan.adaptive_candidates
    def ranked(self,*a,**kw):
        seen.append(kw['arm'])
        return original(self,*a,**kw)
    monkeypatch.setattr(plan.CollectionPlan,'adaptive_candidates',ranked)
    def execute(self,cfg,stopping):
        attempts=observations.Ledger(state/observations.FILENAME).read()
        assert len(attempts)==1 and attempts[0]['status']=='running'
        return counts(cfg)
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',execute)
    assert tick(plan.CollectionPlan(state,config=path))
    row,=observations.Ledger(state/observations.FILENAME).read()
    assert seen==['rotation']
    assert row['arm']=='rotation' and row['plan_sha256']==rotation
    assert row['status']=='waiting'


def test_observation_reservation_failure_does_not_capture(collection,monkeypatch):
    from gobshite import synthesis_collection_observations as observations
    state,path,obj=collection
    def fail(self,body):
        raise OSError('fixture ledger unavailable')
    monkeypatch.setattr(observations.Ledger,'record',fail)
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',lambda *a:pytest.fail('Unrecorded capture'))
    worker=plan.CollectionPlan(state,config=path)
    assert worker.tick(lambda:pytest.fail('Unrecorded release'))
    status,=state.glob('synthesis-source-*.json')
    assert json.loads(status.read_text())['status']=='blocked'


def test_declared_study_stops_at_budget(collection,monkeypatch):
    from gobshite import synthesis_collection_observations as observations
    state,path,obj=collection
    obj['study']={'id':'f'*64,'arm':'rotation','screened_budget_seconds':3}
    write(path,obj)
    clock=[schedule.time.time()]
    monkeypatch.setattr(schedule.time,'time',lambda:clock[0])
    calls=[]
    def execute(self,cfg,stopping):
        calls.append(cfg['grant']['source_id'])
        return counts(cfg)
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',execute)
    assert tick(plan.CollectionPlan(state,config=path))
    clock[0]+=61
    assert not tick(plan.CollectionPlan(state,config=path))
    assert len(calls)==1
    row,=observations.Ledger(state/observations.FILENAME).read()
    assert row['counts']['screened_seconds']==3.


def test_default_regional_targets_and_explicit_study_contract(collection,monkeypatch):
    state,path,obj=collection
    pin,_,rows=plan.inventory(path,state)
    assert pin==q.digest(obj)
    targets=rows[0]['adaptive']['linguistic_targets']
    assert set(targets)=={'south-east','north-east','scotland'}
    provenance=rows[0]['target_provenance']
    assert provenance['targets_sha256']==q.digest(targets)
    assert provenance['policy']=='bundled-regional-pilot-v1'
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',lambda self,cfg,stopping:counts(cfg))
    assert tick(plan.CollectionPlan(state,config=path))
    report=json.loads((state/plan.COVERAGE).read_text(encoding='utf-8'))
    assert report['target_provenance']==provenance
    obj['study']={'id':'f'*64,'arm':'adaptive','screened_budget_seconds':30}
    write(path,obj)
    _,_,rows=plan.inventory(path,state)
    assert 'linguistic_targets' not in rows[0]['adaptive']
    assert rows[0]['target_provenance']['policy']=='study-no-targets'
    obj.pop('study')
    custom={'north-east':{'local':{'kind':'phrase','tokens':['howay'],'min_clips':5}}}
    obj['adaptive']={'target_pending_seconds':{'south-east':60,'north-east':30,'scotland':30},
                     'max_wait_seconds':900,'linguistic_targets':custom}
    write(path,obj)
    _,_,rows=plan.inventory(path,state)
    assert rows[0]['adaptive']['linguistic_targets']==custom
    assert rows[0]['target_provenance']=={'policy':'explicit','targets_sha256':q.digest(custom)}
