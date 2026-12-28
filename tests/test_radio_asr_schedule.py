"""Host-only scheduler contracts; no live model inference or network."""
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest

from gobshite.geezer_media import file_hash
from gobshite import radio_asr_schedule as ras


def config_fixture(root):
    paths = {name:root/name for name in ('state','capture','receipts','model')}
    for p in paths.values():
        p.mkdir()
    plan=root/'plan.json'
    plan.write_text(json.dumps({'device':'cpu','model':{'path':str(paths['model'])}}),encoding='utf-8')
    config=root/'schedule.json'
    values={'schema':ras.INVENTORY,'root':str(paths['capture']),'plan':str(plan),
            'receipts':str(paths['receipts']),'plan_sha256':file_hash(plan),'model_fingerprint':'a'*64,
            'interval_seconds':900,'batch_limit':2,'timeout_seconds':60,'min_free_bytes':256*1024**2}
    config.write_text(json.dumps(values),encoding='utf-8')
    return config,paths,values


def test_configuration_pins_and_separation(owned_tmp):
    config,paths,values=config_fixture(owned_tmp)
    assert ras.load(config,paths['state'])['device']=='cpu'
    for changed in ({'batch_limit':6},{'interval_seconds':1},{'plan_sha256':'b'*64},
                    {'receipts':str(paths['capture'])},{'receipts':str(paths['state'])}):
        config.write_text(json.dumps({**values,**changed}),encoding='utf-8')
        with pytest.raises(ValueError):
            ras.load(config,paths['state'])


def metrics(*args,**kwargs):
    return {'disk_free_bytes':10*1024**3}


def test_persistent_batch_cadence_and_completion(owned_tmp,monkeypatch):
    config,paths,_=config_fixture(owned_tmp)
    monkeypatch.setattr(ras,'resources',metrics)
    schedule=ras.RadioASRSchedule(paths['state'],config=config)
    calls=[]
    def execute(cfg,report,start):
        assert json.loads(schedule.path.read_text())['status']=='running'
        calls.append('execute')
        return {'existing':0,'transcribed':2,'failed':0,'remaining':1}
    monkeypatch.setattr(schedule,'execute',execute)
    assert schedule.tick(lambda:calls.append('unload'))
    assert calls==['unload','execute']
    state=json.loads(schedule.path.read_text())
    assert state['status']=='waiting' and state['counts']['remaining']==1
    restarted=ras.RadioASRSchedule(paths['state'],config=config)
    assert not restarted.tick(lambda:pytest.fail('Not due'))
    monkeypatch.setattr(ras.time,'time',lambda:state['next_due_epoch']+1)
    restarted.next_check=0
    monkeypatch.setattr(restarted,'execute',lambda *a:{'existing':2,'transcribed':1,'failed':0,'remaining':0})
    assert restarted.tick(lambda:None)
    assert json.loads(schedule.path.read_text())['status']=='complete'
    restarted.next_check=0
    assert not restarted.tick(lambda:pytest.fail('Completed schedule replayed'))


@pytest.mark.parametrize('outcome',['failed','crashed'])
def test_failed_or_interrupted_batch_is_not_replayed(owned_tmp,monkeypatch,outcome):
    config,paths,_=config_fixture(owned_tmp)
    monkeypatch.setattr(ras,'resources',metrics)
    schedule=ras.RadioASRSchedule(paths['state'],config=config)
    def execute(*args):
        if outcome=='crashed':
            raise KeyboardInterrupt
        return {'existing':0,'transcribed':1,'failed':1,'remaining':1}
    monkeypatch.setattr(schedule,'execute',execute)
    if outcome=='crashed':
        with pytest.raises(KeyboardInterrupt):
            schedule.tick(lambda:None)
    else:
        assert schedule.tick(lambda:None)
    state=json.loads(schedule.path.read_text())
    assert state['status']==('running' if outcome=='crashed' else 'blocked')
    assert not ras.RadioASRSchedule(paths['state'],config=config).tick(lambda:pytest.fail('Unexpected retry'))


def test_low_disk_and_unrelated_state_not_overwritten(owned_tmp,monkeypatch):
    config,paths,_=config_fixture(owned_tmp)
    schedule=ras.RadioASRSchedule(paths['state'],config=config)
    monkeypatch.setattr(ras,'resources',lambda *a,**k:{'disk_free_bytes':0})
    assert not schedule.tick(lambda:pytest.fail('Insufficient disk'))
    assert not schedule.path.exists()
    schedule.path.write_text('{"unrelated":true}',encoding='utf-8')
    schedule.next_check=0
    monkeypatch.setattr(ras,'resources',metrics)
    assert not schedule.tick(lambda:pytest.fail('Unrelated status'))
    assert json.loads(schedule.path.read_text())=={'unrelated':True}


def test_result_counts_are_bounded_and_private():
    assert ras.counts_only({'counts':{'existing':1},'training_cases_created':0,'transcript':'private'},2)=={
        'existing':1,'transcribed':0,'failed':0,'remaining':0}
    for counts in ({},{'transcribed':3},{'existing':True},{'remaining':501},{'text':'private'}):
        with pytest.raises(ValueError):
            ras.counts_only({'counts':counts,'training_cases_created':0},2)
