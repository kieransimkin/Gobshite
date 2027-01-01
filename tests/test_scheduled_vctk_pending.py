"""Acquisition-to-pending VCTK handoff contracts; no native inference."""
import json
from types import SimpleNamespace

import pytest

from gobshite import licensed_speech_schedule as schedule
from gobshite import licensed_acquisition_schedule as acquisition
from gobshite import licensed_acquisition as manager
from gobshite import vctk_speech_pending as vctk


def fixture(root,monkeypatch):
    state=root/'workspace'/'.gobshite'
    state.mkdir(parents=True)
    source=root/'acquisition'
    source.mkdir()
    corpus=source/'corpus'
    corpus.mkdir()
    (corpus/'README.txt').write_text('fixture')
    (corpus/'speaker-info.txt').write_text('fixture')
    receipt=source/'acquisition.json'
    receipt.write_text('{}')
    pin=schedule.file_sha(receipt)
    inventory=root/'inventory.json'
    inventory.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,
        'sources':[{'id':'vctk-092','kind':'vctk','directory':str(source)}]}))
    acq=root/'acquisition-config.json'
    acq.write_text(json.dumps({'schema':acquisition.SCHEMA,'inventory':str(inventory),
        'inventory_sha256':schedule.file_sha(inventory),'sources':['vctk-092'],
        'acknowledge_source_terms':True,'interval_seconds':900,'timeout_seconds':3600}))
    # Keep the real acquisition schedule and inventory pin validation; substitute
    # publisher receipt parsing for the small synthetic source.
    monkeypatch.setattr(manager,'local_status',lambda e:{
        'status':'receipt-present','receipt_sha256':schedule.file_sha(receipt)})
    monkeypatch.setattr(manager,'intake_root',lambda e:corpus)
    output=root/'output';output.mkdir()
    model=root/'model';model.mkdir()
    speech=root/'speech.json';speech.write_text(json.dumps({'path':str(model)}))
    config=root/'prepare.json'
    obj={'schema':schedule.SCHEMA,'kind':'vctk','acquisition_config':str(acq),
         'acquisition_config_sha256':schedule.file_sha(acq),'source_id':'vctk-092',
         'output_root':str(output),'speech_config':str(speech),
         'speech_config_sha256':schedule.file_sha(speech),'model_fingerprint':'a'*64,
         'acknowledge_source_terms':True,'interval_seconds':900,'batch_limit':2,
         'max_batches':2,'timeout_seconds':60}
    config.write_text(json.dumps(obj))
    def completed():
        (state/acquisition.FILENAME).write_text(json.dumps({'schema':acquisition.STATUS,
            'config_sha256':schedule.file_sha(acq),'inventory_sha256':schedule.file_sha(inventory),
            'status':'complete','completed':{'vctk-092':pin},'training_authorized':False}))
    return config,state,obj,corpus,completed


def counts():
    return {'source_count':2,'pending_review':1,'held_acoustic':1,
            'pending_seconds':3.5,'held_seconds':4.,'results_sha256':'b'*64,
            'plan_sha256':'c'*64}


def test_waits_for_completed_acquisition_then_reserves_exact_binding(owned_tmp,monkeypatch):
    config,state,obj,corpus,completed=fixture(owned_tmp,monkeypatch)
    runner=schedule.LicensedSpeechSchedule(state,config=config)
    monkeypatch.setattr(schedule.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))
    calls=[]
    def execute(cfg,n,stopping):
        reservation=json.loads(runner.path.read_text())
        assert reservation['source_binding']==cfg['source_binding']
        assert cfg['source_root']==corpus
        calls.append(n)
        return counts()
    monkeypatch.setattr(runner,'execute',execute)
    assert not runner.tick(lambda:pytest.fail('Model released before acquisition'))
    assert not runner.path.exists()
    completed()
    runner.next_check=0
    assert runner.tick(lambda:None)
    assert calls==[0]
    old=json.loads(runner.path.read_text())
    assert old['status']=='waiting'
    assert old['source_binding']['metadata_sha256']==schedule.file_sha(corpus/'speaker-info.txt')


def test_changed_acquisition_metadata_blocks_restart(owned_tmp,monkeypatch):
    config,state,_,corpus,completed=fixture(owned_tmp,monkeypatch)
    completed()
    cfg=schedule.load(config,state)
    runner=schedule.LicensedSpeechSchedule(state,config=config)
    runner.save({'schema':schedule.STATUS,'config_sha256':cfg['config_sha256'],
        'source_binding':cfg['source_binding'],'status':'waiting','completed_batches':0,
        'batch_pins':[],'next_due_epoch':0,'training_authorized':False})
    (corpus/'speaker-info.txt').write_text('changed')
    with pytest.raises(ValueError,match='authorization changed'):
        schedule.check_live_pins(config,cfg)
    assert not runner.tick(lambda:pytest.fail('Changed metadata accepted'))


def test_acquisition_config_pin_and_writer_separation(owned_tmp,monkeypatch):
    config,state,obj,corpus,completed=fixture(owned_tmp,monkeypatch)
    completed()
    for change in ({'acquisition_config_sha256':'b'*64},{'source_id':'unknown'},
                   {'output_root':str(corpus.parent)}):
        config.write_text(json.dumps({**obj,**change}))
        with pytest.raises(ValueError):
            schedule.load(config,state)


def test_vctk_result_duration_bounds():
    assert schedule.validate_counts(counts(),2,kind='vctk')==counts()
    with pytest.raises(ValueError,match='duration'):
        schedule.validate_counts(counts(),2)
    with pytest.raises(ValueError,match='duration'):
        schedule.validate_counts({**counts(),'pending_seconds':2.9},2,kind='vctk')


def test_vctk_batch_uses_namespaced_history_and_registers_audit(owned_tmp,monkeypatch):
    config,state,_,corpus,completed=fixture(owned_tmp,monkeypatch)
    completed()
    cfg=schedule.load(config,state)
    monkeypatch.setattr(schedule.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))
    calls=[]
    class Index:
        def require_room(self):
            calls.append('capacity')
        def exclusions(self):
            return {'1'*64},{'2'*64},{'3'*64}
        def vctk_groups(self):
            return {'4'*64}
        def register(self,plan):
            item=plan['cohorts'][0]
            assert item['kind']=='vctk' and item['source_root']==str(corpus)
            assert item['results_sha256']=='b'*64
            calls.append('register')
    def plan(root,count,*,exclude,exclude_groups):
        assert root==corpus and count==2
        assert exclude=={'1'*64} and exclude_groups=={'4'*64}
        calls.append('plan')
        return {'readme_sha256':cfg['readme_sha256'],'metadata_sha256':cfg['metadata_sha256']}
    def prepare(root,manifest,dest,**kwargs):
        dest.mkdir()
        (dest/'input-manifest.json').write_bytes(manifest.read_bytes())
        calls.append('prepare')
        return {**counts(),'training_eligible':False,'formal_qualification':False}
    monkeypatch.setattr(vctk,'plan',plan)
    monkeypatch.setattr(vctk,'prepare',prepare)
    monkeypatch.setattr(schedule,'audited_pcm',lambda *a:{'3'*64,'5'*64})
    with pytest.raises(ValueError,match='Exact decoded PCM collision'):
        schedule.run_batch(cfg,0,state,[],collection=Index())
    assert calls==['capacity','plan','prepare','register']
    assert (cfg['output_root']/'batch-0001'/'cohort').is_dir()


def test_vctk_history_reaudits_publisher_groups(owned_tmp,monkeypatch):
    config,state,_,_,completed=fixture(owned_tmp,monkeypatch)
    completed()
    cfg=schedule.load(config,state)
    batch=cfg['output_root']/'batch-0001'
    cohort=batch/'cohort'
    cohort.mkdir(parents=True)
    manifest={'source_rows':[{'source_sha256':'1'*64,'publisher_group_sha256':'2'*64},
                             {'source_sha256':'3'*64,'publisher_group_sha256':'4'*64}]}
    raw=json.dumps(manifest)
    (batch/'plan.json').write_text(raw)
    (cohort/'input-manifest.json').write_text(raw)
    monkeypatch.setattr(vctk,'audit',lambda *a,**kw:counts())
    pins=[{'plan_sha256':schedule.file_sha(batch/'plan.json'),'results_sha256':'b'*64}]
    assert schedule.history(cfg,1,pins)==({'1'*64,'3'*64},{'2'*64,'4'*64})
    with pytest.raises(ValueError,match='evidence changed'):
        schedule.history(cfg,1,[{**pins[0],'results_sha256':'e'*64}])
