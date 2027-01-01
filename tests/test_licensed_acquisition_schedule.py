"""Offline acquisition schedule contracts; no publisher traffic or model work."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from gobshite import licensed_acquisition_schedule as schedule


PIN='a'*64


def fixture(root,*,kinds=('vctk','vctk')):
    state=root/'workspace'/'.gobshite'
    state.mkdir(parents=True)
    inventory=root/'inventory.json'
    entries=[{'id':f'source-{i}','kind':kind,'directory':str(root/f'source-{i}')}
             for i,kind in enumerate(kinds)]
    inventory.write_text(json.dumps({'schema':schedule.manager.SCHEMA,
                                     'training_eligible':False,'sources':entries}))
    config=root/'schedule.json'
    obj={'schema':schedule.SCHEMA,'inventory':str(inventory),
         'inventory_sha256':hashlib.sha256(inventory.read_bytes()).hexdigest(),
         'sources':[e['id'] for e in entries],'acknowledge_source_terms':True,
         'interval_seconds':900,'timeout_seconds':3600}
    config.write_text(json.dumps(obj))
    return state,config,obj,inventory


def ample_disk(monkeypatch):
    monkeypatch.setattr(schedule.shutil,'disk_usage',
                        lambda _:SimpleNamespace(free=48*2**30))


def fake_acquisition(monkeypatch):
    pins={}
    def local(entry):
        if entry['id'] in pins:
            return {'status':'receipt-present','receipt_sha256':pins[entry['id']]}
        return {'status':'not-provisioned'}
    monkeypatch.setattr(schedule.manager,'local_status',local)
    def acquire(cfg,ident,stopping):
        pins[ident]=PIN
        return {'id':ident,'kind':'vctk','status':'acquired',
                'receipt_sha256':PIN,'training_eligible':False}
    return pins,acquire


def test_config_requires_exact_inventory_authorization_and_limits(owned_tmp):
    state,config,obj,inventory=fixture(owned_tmp)
    assert len(schedule.load(config,state)['sources'])==2
    for change in ({'acknowledge_source_terms':False},{'inventory_sha256':'b'*64},
                   {'sources':['source-0','source-0']},{'sources':['unknown']},
                   {'timeout_seconds':28801},{'interval_seconds':1}):
        config.write_text(json.dumps({**obj,**change}))
        with pytest.raises(ValueError):
            schedule.load(config,state)
    config.write_text(json.dumps(obj))
    inventory.write_text(inventory.read_text()+' ')
    with pytest.raises(ValueError,match='inventory changed'):
        schedule.load(config,state)


def test_reject_source_without_downloader(owned_tmp):
    state,config,_,_=fixture(owned_tmp,kinds=('common-voice',))
    with pytest.raises(ValueError,match='no publisher downloader'):
        schedule.load(config,state)


def test_restart_cadence_and_terminal_completion(owned_tmp,monkeypatch):
    state,config,_,_=fixture(owned_tmp)
    ample_disk(monkeypatch)
    pins,acquire=fake_acquisition(monkeypatch)
    calls=[]
    def execute(cfg,ident,stopping):
        old=json.loads((state/schedule.FILENAME).read_text())
        assert old['status']=='running' and old['active_source']==ident
        calls.append(ident)
        return acquire(cfg,ident,stopping)
    runner=schedule.AcquisitionSchedule(state,config=config)
    monkeypatch.setattr(runner,'execute',execute)
    assert runner.tick()
    first=json.loads(runner.path.read_text())
    assert first['status']=='waiting' and first['completed']=={'source-0':PIN}
    restarted=schedule.AcquisitionSchedule(state,config=config)
    monkeypatch.setattr(restarted,'execute',execute)
    assert not restarted.tick()
    monkeypatch.setattr(schedule.time,'time',lambda:first['next_due_epoch']+1)
    restarted.next_check=0
    assert restarted.tick()
    assert calls==['source-0','source-1']
    assert json.loads(restarted.path.read_text())['status']=='complete'
    restarted.next_check=0
    assert not restarted.tick()
    assert calls==['source-0','source-1']


@pytest.mark.parametrize('interrupt',[False,True])
def test_failed_or_interrupted_attempt_not_replayed(owned_tmp,monkeypatch,interrupt):
    state,config,_,_=fixture(owned_tmp,kinds=('vctk',))
    ample_disk(monkeypatch)
    fake_acquisition(monkeypatch)
    runner=schedule.AcquisitionSchedule(state,config=config)
    def execute(*args):
        if interrupt:
            raise KeyboardInterrupt
        raise OSError('fixture')
    monkeypatch.setattr(runner,'execute',execute)
    if interrupt:
        with pytest.raises(KeyboardInterrupt):
            runner.tick()
    else:
        assert runner.tick()
    old=json.loads(runner.path.read_text())
    assert old['status']==('running' if interrupt else 'blocked')
    restarted=schedule.AcquisitionSchedule(state,config=config)
    monkeypatch.setattr(restarted,'execute',lambda *a:pytest.fail('Uncertain replay'))
    assert not restarted.tick()


def test_low_disk_defers_before_reservation(owned_tmp,monkeypatch):
    state,config,_,_=fixture(owned_tmp,kinds=('vctk',))
    monkeypatch.setattr(schedule.shutil,'disk_usage',lambda _:SimpleNamespace(free=0))
    runner=schedule.AcquisitionSchedule(state,config=config)
    monkeypatch.setattr(runner,'execute',lambda *a:pytest.fail('Unexpected acquisition'))
    assert not runner.tick()
    assert not runner.path.exists()


def test_mutated_completed_receipt_stops_next_source(owned_tmp,monkeypatch):
    state,config,_,_=fixture(owned_tmp)
    ample_disk(monkeypatch)
    pins,acquire=fake_acquisition(monkeypatch)
    runner=schedule.AcquisitionSchedule(state,config=config)
    monkeypatch.setattr(runner,'execute',acquire)
    assert runner.tick()
    old=json.loads(runner.path.read_text())
    pins['source-0']='b'*64
    monkeypatch.setattr(schedule.time,'time',lambda:old['next_due_epoch']+1)
    runner.next_check=0
    monkeypatch.setattr(runner,'execute',lambda *a:pytest.fail('Changed receipt accepted'))
    assert not runner.tick()
    assert json.loads(runner.path.read_text())==old


def test_changed_config_during_child_blocks_completion(owned_tmp,monkeypatch):
    state,config,_,inventory=fixture(owned_tmp,kinds=('vctk',))
    ample_disk(monkeypatch)
    _,acquire=fake_acquisition(monkeypatch)
    runner=schedule.AcquisitionSchedule(state,config=config)
    def execute(*args):
        result=acquire(*args)
        inventory.write_text(inventory.read_text()+' ')
        return result
    monkeypatch.setattr(runner,'execute',execute)
    assert runner.tick()
    old=json.loads(runner.path.read_text())
    assert old['status']=='blocked' and not old['completed']


def test_stop_before_launch_is_read_only(owned_tmp,monkeypatch):
    state,config,_,_=fixture(owned_tmp,kinds=('vctk',))
    runner=schedule.AcquisitionSchedule(state,config=config)
    monkeypatch.setattr(schedule,'load',lambda *a:pytest.fail('Stopped scheduler read inputs'))
    assert not runner.tick(stopping=lambda:True)
    assert not runner.path.exists()


def test_result_receipt_binding(owned_tmp,monkeypatch):
    state,config,_,_=fixture(owned_tmp,kinds=('vctk',))
    cfg=schedule.load(config,state)
    entry=cfg['entries']['source-0']
    monkeypatch.setattr(schedule.manager,'local_status',
                        lambda e:{'status':'receipt-present','receipt_sha256':PIN})
    result={'id':'source-0','kind':'vctk','status':'publisher-assets-verified',
            'receipt_sha256':PIN,'training_eligible':False}
    assert schedule.result_pin(entry,result)==PIN
    for change in ({'receipt_sha256':'b'*64},{'training_eligible':True},{'id':'other'}):
        with pytest.raises(ValueError):
            schedule.result_pin(entry,{**result,**change})


def test_daemon_configuration_and_dedicated_worker_wiring(owned_tmp,monkeypatch):
    from threading import Event
    from gobshite.daemon import JobService
    from gobshite.workbench import ModelSettings
    for key in ('GOBSHITE_RADIO_ASR_SCHEDULE','GOBSHITE_RADIO_ASR_QUEUE',
                'GOBSHITE_RADIO_PIPELINE','GOBSHITE_SYNTHESIS_SCHEDULE',
                'GOBSHITE_SYNTHESIS_COLLECTION_PLAN','GOBSHITE_LICENSED_SPEECH_SCHEDULE',
                'GOBSHITE_YOUTUBE_COLLECTION','GOBSHITE_LIBRIVOX_DISCOVERY_SCHEDULE',schedule.ENV):
        monkeypatch.delenv(key,raising=False)
    service=JobService(owned_tmp/'disabled',ModelSettings())
    try:
        assert service.licensed_acquisition_schedule is None
    finally:
        service.close()
    called=Event()
    cancelled=Event()
    class Fake:
        def __init__(self,state,*,config,discovery_config=None):
            assert state.name=='.gobshite' and config=='private-fixture'
            assert discovery_config=='private-discovery-fixture'
        def tick(self,*,stopping):
            from threading import current_thread
            import time
            assert current_thread().name=='gobshite-acquisition-worker'
            called.set()
            while not stopping():
                time.sleep(.01)
            cancelled.set()
            return False
    monkeypatch.setattr(schedule,'AcquisitionSchedule',Fake)
    monkeypatch.setenv(schedule.ENV,'private-fixture')
    monkeypatch.setenv('GOBSHITE_LIBRIVOX_DISCOVERY_SCHEDULE','private-discovery-fixture')
    service=JobService(owned_tmp/'enabled',ModelSettings())
    try:
        service.start()
        assert called.wait(5)
        # Ordinary work must complete while the acquisition callback remains blocked.
        job=service.enqueue('styles',{})
        result=service.wait(job['id'],10)
        assert result['status']=='succeeded'
        assert service.health()['acquisition_worker_alive'] is True
        assert not cancelled.is_set()
    finally:
        service.close()
    assert cancelled.is_set() and not service.acquisition_worker.is_alive()


def test_cancelled_owned_child_is_killed_and_reaped(owned_tmp,monkeypatch):
    state,config,_,_=fixture(owned_tmp,kinds=('vctk',))
    cfg=schedule.load(config,state)
    calls=[]
    class Child:
        def poll(self):
            return None
        def kill(self):
            calls.append('kill')
        def wait(self,timeout=None):
            calls.append('wait')
            return 1
    monkeypatch.setattr(schedule.subprocess,'Popen',lambda *a,**k:Child())
    runner=schedule.AcquisitionSchedule(state,config=config)
    with pytest.raises(InterruptedError):
        runner.execute(cfg,'source-0',lambda:True)
    assert calls==['kill','wait']
    assert not list(state.glob('.licensed-acquisition-*'))



def test_reject_acquisition_writes_inside_ordinary_workspace(owned_tmp):
    state,config,obj,inventory=fixture(owned_tmp,kinds=('vctk',))
    doc=json.loads(inventory.read_text())
    doc['sources'][0]['directory']=str(state.parent/'download')
    inventory.write_text(json.dumps(doc))
    obj['inventory_sha256']=hashlib.sha256(inventory.read_bytes()).hexdigest()
    config.write_text(json.dumps(obj))
    with pytest.raises(ValueError,match='writers outside'):
        schedule.load(config,state)


def test_acquisition_child_uses_independent_lease(owned_tmp,monkeypatch):
    from gobshite.daemon import Lease
    state,config,_,_=fixture(owned_tmp,kinds=('vctk',))
    cfg=schedule.load(config,state)
    ample_disk(monkeypatch)
    pins,acquire=fake_acquisition(monkeypatch)
    runner=schedule.AcquisitionSchedule(state,config=config)
    old=schedule.read_status(runner.path,cfg)
    runner.save({**old,'status':'running','active_source':'source-0'})
    result_dir=state/'.licensed-acquisition-fixture'
    result_dir.mkdir()
    dest=result_dir/'result.json'
    monkeypatch.setattr(schedule.manager,'acquire',
                        lambda entry,**kwargs:acquire(cfg,entry['id'],lambda:False))
    with Lease(state/schedule.LOCK):
        with pytest.raises(RuntimeError,match='active daemon or surviving worker'):
            schedule.run_child(config,state,cfg['config_sha256'],'source-0',dest)
    assert not dest.exists()
    with Lease(state/'worker.lock'):
        schedule.run_child(config,state,cfg['config_sha256'],'source-0',dest)
    assert json.loads(dest.read_text())['receipt_sha256']==PIN
    assert (state/schedule.LOCK).is_file()
