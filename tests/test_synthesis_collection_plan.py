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
