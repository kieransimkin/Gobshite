"""Offline scheduler reservation, evidence and batch-exclusion contracts."""
import json
from types import SimpleNamespace

import pytest

from gobshite import licensed_speech_schedule as schedule


def fixture(root):
    paths={name:root/name for name in ('state','source','output','model')}
    for path in paths.values():
        path.mkdir()
    (paths['source']/'README.md').write_text('Synthetic publisher metadata')
    (paths['source']/'ss-corpus-en.tsv').write_text('Synthetic metadata')
    speech=root/'speech.json'
    speech.write_text(json.dumps({'path':str(paths['model'])}))
    config=root/'schedule.json'
    obj={'schema':schedule.SCHEMA,'source_root':str(paths['source']),
         'output_root':str(paths['output']),'speech_config':str(speech),
         'speech_config_sha256':schedule.file_sha(speech),
         'readme_sha256':schedule.file_sha(paths['source']/'README.md'),
         'metadata_sha256':schedule.file_sha(paths['source']/'ss-corpus-en.tsv'),
         'model_fingerprint':'a'*64,'acknowledge_source_terms':True,
         'interval_seconds':900,'batch_limit':2,'max_batches':2,'timeout_seconds':60}
    config.write_text(json.dumps(obj))
    return config,paths,obj


def counts():
    return {'source_count':2,'pending_review':1,'held_acoustic':1,
            'pending_seconds':8.,'held_seconds':8.,'results_sha256':'b'*64,'plan_sha256':'c'*64}


def ample_disk(monkeypatch):
    monkeypatch.setattr(schedule.shutil,'disk_usage',
                        lambda _:SimpleNamespace(free=16*2**30))


def test_config_requires_authorization_pins_and_separation(owned_tmp):
    config,paths,obj=fixture(owned_tmp)
    assert schedule.load(config,paths['state'])['source_root']==paths['source']
    for change in ({'acknowledge_source_terms':False},{'metadata_sha256':'d'*64},
                   {'batch_limit':9},{'max_batches':33},{'output_root':str(paths['source'])}):
        config.write_text(json.dumps({**obj,**change}))
        with pytest.raises(ValueError):
            schedule.load(config,paths['state'])


def test_persistent_cadence_reservation_and_limit(owned_tmp,monkeypatch):
    config,paths,_=fixture(owned_tmp)
    ample_disk(monkeypatch)
    runner=schedule.LicensedSpeechSchedule(paths['state'],config=config)
    calls=[]
    def execute(cfg,completed,stopping):
        reserved=json.loads(runner.path.read_text())
        assert reserved['status']=='running' and reserved['completed_batches']==completed
        calls.append(completed)
        return counts()
    monkeypatch.setattr(runner,'execute',execute)
    assert runner.tick(lambda:None)
    first=json.loads(runner.path.read_text())
    assert first['status']=='waiting' and first['completed_batches']==1
    assert first['batch_pins']==[{'plan_sha256':'c'*64,'results_sha256':'b'*64}]
    restarted=schedule.LicensedSpeechSchedule(paths['state'],config=config)
    assert not restarted.tick(lambda:pytest.fail('Early replay'))
    monkeypatch.setattr(schedule.time,'time',lambda:first['next_due_epoch']+1)
    restarted.next_check=0
    monkeypatch.setattr(restarted,'execute',execute)
    assert restarted.tick(lambda:None)
    assert calls==[0,1]
    assert json.loads(restarted.path.read_text())['status']=='complete'
    restarted.next_check=0
    assert not restarted.tick(lambda:pytest.fail('Completed schedule replay'))


@pytest.mark.parametrize('interrupted',[False,True])
def test_failure_or_interrupt_never_replays(owned_tmp,monkeypatch,interrupted):
    config,paths,_=fixture(owned_tmp)
    ample_disk(monkeypatch)
    runner=schedule.LicensedSpeechSchedule(paths['state'],config=config)
    def execute(*args):
        if interrupted:
            raise KeyboardInterrupt
        raise RuntimeError('Synthetic failure')
    monkeypatch.setattr(runner,'execute',execute)
    if interrupted:
        with pytest.raises(KeyboardInterrupt):
            runner.tick(lambda:None)
    else:
        assert runner.tick(lambda:None)
    assert json.loads(runner.path.read_text())['status']==('running' if interrupted else 'blocked')
    assert not schedule.LicensedSpeechSchedule(paths['state'],config=config).tick(
        lambda:pytest.fail('Uncertain batch replay'))


def test_history_pins_and_excludes_previous_sources_and_groups(owned_tmp,monkeypatch):
    config,paths,_=fixture(owned_tmp)
    cfg=schedule.load(config,paths['state'])
    batch=paths['output']/'batch-0001'
    batch.mkdir()
    cohort=batch/'cohort'
    cohort.mkdir()
    manifest={'source_rows':[{'source_sha256':'1'*64,'speaker_group_sha256':'2'*64},
                             {'source_sha256':'3'*64,'speaker_group_sha256':'4'*64}]}
    raw=json.dumps(manifest)
    (batch/'plan.json').write_text(raw)
    (cohort/'input-manifest.json').write_text(raw)
    monkeypatch.setattr(schedule.cv,'audit',lambda *a,**kw:counts())
    pins=[{'plan_sha256':schedule.file_sha(batch/'plan.json'),'results_sha256':'b'*64}]
    assert schedule.history(cfg,1,pins)==({'1'*64,'3'*64},{'2'*64,'4'*64})
    with pytest.raises(ValueError,match='evidence changed'):
        schedule.history(cfg,1,[{**pins[0],'results_sha256':'e'*64}])
    (paths['output']/'batch-0002').mkdir()
    with pytest.raises(ValueError,match='output inventory'):
        schedule.history(cfg,1,pins)


def test_low_disk_defers_without_reservation(owned_tmp,monkeypatch):
    config,paths,_=fixture(owned_tmp)
    monkeypatch.setattr(schedule.shutil,'disk_usage',lambda _:SimpleNamespace(free=0))
    runner=schedule.LicensedSpeechSchedule(paths['state'],config=config)
    assert not runner.tick(lambda:pytest.fail('Model unload on low disk'))
    assert not runner.path.exists()


@pytest.mark.parametrize('change',[{'pending_review':True},{'held_acoustic':0},
                                    {'pending_seconds':float('nan')},{'plan_sha256':'bad'},
                                    {'private_text':'do not expose'}])
def test_child_count_validation(change):
    with pytest.raises(ValueError):
        schedule.validate_counts({**counts(),**change},2)


def test_new_batch_pcm_collision_retains_artifacts(owned_tmp,monkeypatch):
    from gobshite import licensed_speech_exclusions as ex
    config,paths,obj=fixture(owned_tmp)
    cfg=schedule.load(config,paths['state'])
    cfg['prior_inventory']={'path':'private','sha256':'f'*64}
    ample_disk(monkeypatch)
    monkeypatch.setattr(ex,'exclusions',lambda *a,**kw:(
        {'1'*64},{'2'*64},{'3'*64},{}))
    calls=[]
    def plan(root,count,*,exclude,exclude_groups,workspace):
        assert exclude=={'1'*64} and exclude_groups=={'2'*64}
        calls.append('plan')
        return {'readme_sha256':obj['readme_sha256'],
                'metadata_sha256':obj['metadata_sha256'],'selection':'fixture'}
    def prepare(root,manifest,dest,**kwargs):
        dest.mkdir()
        calls.append('prepare')
        return {**counts(),'training_eligible':False,'formal_qualification':False}
    monkeypatch.setattr(schedule.cv,'plan',plan)
    monkeypatch.setattr(schedule.cv,'prepare',prepare)
    monkeypatch.setattr(schedule,'audited_pcm',lambda *a:{'3'*64,'4'*64})
    with pytest.raises(ValueError,match='Exact decoded PCM collision'):
        schedule.run_batch(cfg,0,paths['state'],[])
    assert calls==['plan','prepare']
    assert (paths['output']/'batch-0001'/'cohort').is_dir()
    with pytest.raises(ValueError,match='output inventory'):
        schedule.run_batch(cfg,0,paths['state'],[])


def test_audited_pcm_pins_complete_journal(owned_tmp):
    import hashlib
    path=owned_tmp/'results.jsonl'
    raw=(json.dumps({'pcm_sha256':'1'*64})+'\n'+
         json.dumps({'pcm_sha256':'2'*64})+'\n').encode()
    path.write_bytes(raw)
    receipt={'results_sha256':hashlib.sha256(raw).hexdigest(),'source_count':2}
    assert schedule.audited_pcm(owned_tmp,receipt)=={'1'*64,'2'*64}
    with pytest.raises(ValueError,match='Invalid audited PCM'):
        schedule.audited_pcm(owned_tmp,{**receipt,'source_count':3})
    path.write_bytes(raw+b' ')
    with pytest.raises(ValueError,match='changed'):
        schedule.audited_pcm(owned_tmp,receipt)


def test_scheduled_batch_uses_index_and_registers_collision(owned_tmp,monkeypatch):
    config,paths,obj=fixture(owned_tmp)
    cfg=schedule.load(config,paths['state'])
    ample_disk(monkeypatch)
    calls=[]
    class Index:
        doc={'schema':'fixture'}
        def require_room(self):
            calls.append('capacity')
        def exclusions(self):
            return {'1'*64},{'2'*64},{'3'*64}
        def register(self,plan):
            assert plan['cohorts'][0]['results_sha256']=='b'*64
            calls.append('register')
    def plan(root,count,*,exclude,exclude_groups,workspace):
        assert exclude=={'1'*64} and exclude_groups=={'2'*64}
        calls.append('plan')
        return {'readme_sha256':obj['readme_sha256'],
                'metadata_sha256':obj['metadata_sha256'],'selection':'fixture'}
    def prepare(root,manifest,dest,**kwargs):
        assert 'collection index' in json.loads(manifest.read_text())['selection']
        dest.mkdir()
        calls.append('prepare')
        return {**counts(),'training_eligible':False,'formal_qualification':False}
    monkeypatch.setattr(schedule.cv,'plan',plan)
    monkeypatch.setattr(schedule.cv,'prepare',prepare)
    monkeypatch.setattr(schedule,'audited_pcm',lambda *a:{'3'*64,'4'*64})
    with pytest.raises(ValueError,match='Exact decoded PCM collision'):
        schedule.run_batch(cfg,0,paths['state'],[],collection=Index())
    assert calls==['capacity','plan','prepare','register']
