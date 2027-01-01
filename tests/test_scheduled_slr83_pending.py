"""Offline OpenSLR scheduler/queue integration contracts."""
import json
from types import SimpleNamespace

import pytest

from gobshite import licensed_speech_schedule as speech
from gobshite import licensed_speech_queue as queue
from gobshite import licensed_acquisition_schedule as acquisition
from gobshite import licensed_acquisition as manager
from gobshite import slr83_acquisition as slr_acq
from gobshite import slr83_speech_pending as slr

FP='a'*64


def fixture(root,monkeypatch):
    state=root/'workspace'/'.gobshite';state.mkdir(parents=True)
    source=root/'source'
    output=root/'output';output.mkdir()
    model=root/'model';model.mkdir()
    gate=root/'gate.json';gate.write_text(json.dumps({'path':str(model)}))
    inventory=root/'inventory.json'
    inventory.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,
        'sources':[{'id':'midlands','kind':'slr83-source','directory':str(source)}]}))
    acq=root/'acq.json'
    acq.write_text(json.dumps({'schema':acquisition.SCHEMA,'inventory':str(inventory),
        'inventory_sha256':speech.file_sha(inventory),'sources':['midlands'],
        'acknowledge_source_terms':True,'interval_seconds':900,'timeout_seconds':3600}))
    config=root/'prepare.json'
    obj={'schema':speech.SCHEMA,'kind':'slr83','acquisition_config':str(acq),
         'acquisition_config_sha256':speech.file_sha(acq),'source_id':'midlands',
         'output_root':str(output),'speech_config':str(gate),'speech_config_sha256':speech.file_sha(gate),
         'model_fingerprint':FP,'acknowledge_source_terms':True,'interval_seconds':900,
         'batch_limit':2,'max_batches':2,'timeout_seconds':60}
    config.write_text(json.dumps(obj))
    def completed():
        source.mkdir()
        (source/'line_index.csv').write_text('archive fixture')
        (source/'line_index_all.csv').write_text('combined fixture')
        receipt=source/'acquisition.json'
        receipt.write_text('{}')
        pin=speech.file_sha(receipt)
        # Substitute only publisher asset inspection for this scheduling fixture.
        monkeypatch.setattr(manager,'local_status',lambda e:{
            'status':'receipt-present','receipt_sha256':speech.file_sha(receipt)})
        monkeypatch.setattr(manager,'intake_root',lambda e:source)
        monkeypatch.setattr(slr_acq,'receipt',lambda root:{
            'archive':{'sha256':'b'*64},
            'archive_index_sha256':speech.file_sha(source/'line_index.csv'),
            'combined_index_sha256':speech.file_sha(source/'line_index_all.csv')})
        (state/acquisition.FILENAME).write_text(json.dumps({'schema':acquisition.STATUS,
            'config_sha256':speech.file_sha(acq),'inventory_sha256':speech.file_sha(inventory),
            'status':'complete','completed':{'midlands':pin},'training_authorized':False}))
    return state,source,output,config,obj,completed


def ample(monkeypatch):
    monkeypatch.setattr(speech.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))


def counts():
    return {'source_count':2,'pending_review':1,'held_acoustic':1,
            'pending_seconds':3.5,'held_seconds':4.,'results_sha256':'c'*64,'plan_sha256':'d'*64}


def test_wait_and_bind_completed_open_slr_source(owned_tmp,monkeypatch):
    state,source,output,config,obj,completed=fixture(owned_tmp,monkeypatch)
    runner=speech.LicensedSpeechSchedule(state,config=config)
    ample(monkeypatch)
    assert not runner.tick(lambda:pytest.fail('Released model before acquisition'))
    assert not runner.path.exists()
    completed()
    runner.next_check=0
    def execute(cfg,n,stopping):
        assert cfg['source_root']==source
        assert json.loads(runner.path.read_text())['source_binding']==cfg['source_binding']
        assert speech.cohort_path(cfg,1).parent==source
        return counts()
    monkeypatch.setattr(runner,'execute',execute)
    assert runner.tick(lambda:None)
    old=json.loads(runner.path.read_text())
    assert old['completed_batches']==1 and old['status']=='waiting'
    assert old['source_binding']['combined_index_sha256']==speech.file_sha(source/'line_index_all.csv')


def test_both_indexes_and_receipt_are_live_pins(owned_tmp,monkeypatch):
    state,source,_,config,_,completed=fixture(owned_tmp,monkeypatch)
    completed()
    cfg=speech.load(config,state)
    speech.check_live_pins(config,cfg)
    (source/'line_index_all.csv').write_text('changed')
    with pytest.raises(ValueError,match='authorization changed'):
        speech.check_live_pins(config,cfg)


def test_two_volume_preflight(owned_tmp,monkeypatch):
    state,source,output,config,_,completed=fixture(owned_tmp,monkeypatch)
    completed()
    cfg=speech.load(config,state)
    monkeypatch.setattr(speech.shutil,'disk_usage',lambda p:SimpleNamespace(
        free=0 if p==source else 16*2**30))
    assert not speech.disk_ready(cfg)
    runner=speech.LicensedSpeechSchedule(state,config=config)
    assert not runner.tick(lambda:pytest.fail('Released model on full acquisition disk'))
    assert not runner.path.exists()


def test_split_cohort_history_allows_group_reuse_but_not_source_reuse(owned_tmp,monkeypatch):
    state,source,output,config,_,completed=fixture(owned_tmp,monkeypatch)
    completed()
    cfg=speech.load(config,state)
    batch=output/'batch-0001';batch.mkdir()
    cohort=speech.cohort_path(cfg,1);cohort.mkdir()
    rows=[{'source_wav_sha256':'1'*64,'speaker_group_sha256':'2'*64},
          {'source_wav_sha256':'3'*64,'speaker_group_sha256':'2'*64}]
    raw=json.dumps({'source_rows':rows})
    (batch/'plan.json').write_text(raw)
    (cohort/'input-manifest.json').write_text(raw)
    monkeypatch.setattr(slr,'audit',lambda *a,**k:counts())
    pins=[{'plan_sha256':speech.file_sha(batch/'plan.json'),'results_sha256':'c'*64}]
    assert speech.history(cfg,1,pins)==({'1'*64,'3'*64},{'2'*64})
    (source/'pending-manual').mkdir()
    assert speech.history(cfg,1,pins)[0]=={'1'*64,'3'*64}
    speech.cohort_path(cfg,2).mkdir()
    with pytest.raises(ValueError,match='Unexpected or incomplete scheduled OpenSLR'):
        speech.history(cfg,1,pins)


def test_batch_dispatch_registers_legacy_kind_and_held_seconds(owned_tmp,monkeypatch):
    state,source,output,config,_,completed=fixture(owned_tmp,monkeypatch)
    completed()
    cfg=speech.load(config,state)
    ample(monkeypatch)
    calls=[]
    class Index:
        def require_room(self):
            calls.append('capacity')
        def exclusions(self):
            return {'1'*64},{'2'*64},{'3'*64}
        def register(self,plan):
            item=plan['cohorts'][0]
            assert item['kind']=='slr83'
            assert item['directory']==str(speech.cohort_path(cfg,1))
            assert item['combined_index']==str(source/'line_index_all.csv')
            assert 'source_root' not in item
            calls.append('register')
    def plan(root,count,*,exclude):
        assert root==source and count==2 and exclude=={'1'*64}
        calls.append('plan')
        binding=cfg['source_binding']
        return {**{k:binding[k] for k in ('archive_sha256','archive_index_sha256','combined_index_sha256')},
                'acquisition_sha256':binding['receipt_sha256']}
    def prepare(root,manifest,dest,**kw):
        assert dest.parent==source
        dest.mkdir()
        (dest/'input-manifest.json').write_bytes(manifest.read_bytes())
        calls.append('prepare')
        return {'source_count':2,'pending_review':1,'held_acoustic':1,'pending_seconds':3.5,
                'results_sha256':'c'*64,'formal_qualification':False,'training_eligible':False,
                'rows':[{'frames':56000,'speech_gate_pass':True},{'frames':64000,'speech_gate_pass':False}]}
    monkeypatch.setattr(slr,'plan',plan)
    monkeypatch.setattr(slr,'prepare',prepare)
    monkeypatch.setattr(speech,'audited_pcm',lambda *a:{'4'*64,'5'*64})
    result=speech.run_batch(cfg,0,state,[],collection=Index())
    assert result['held_seconds']==4.
    assert speech.validate_counts(result,2,kind='slr83')==result
    assert calls==['capacity','plan','prepare','register']
    assert {p.name for p in (output/'batch-0001').iterdir()}=={'plan.json'}


def test_queue_accepts_unacquired_open_slr_and_runs_ready_cv(owned_tmp,monkeypatch):
    state,source,output,config,obj,completed=fixture(owned_tmp,monkeypatch)
    cv_source=owned_tmp/'cv';cv_source.mkdir()
    cv_output=owned_tmp/'cv-out';cv_output.mkdir()
    (cv_source/'README.md').write_text('fixture')
    (cv_source/'ss-corpus-en.tsv').write_text('fixture')
    cv_config=owned_tmp/'cv.json'
    cv_obj={k:v for k,v in obj.items() if k not in (
        'kind','acquisition_config','acquisition_config_sha256','source_id')}
    cv_obj.update(source_root=str(cv_source),output_root=str(cv_output),
                  readme_sha256=speech.file_sha(cv_source/'README.md'),
                  metadata_sha256=speech.file_sha(cv_source/'ss-corpus-en.tsv'))
    cv_config.write_text(json.dumps(cv_obj))
    q=owned_tmp/'queue.json'
    q.write_text(json.dumps({'schema':queue.SCHEMA,'training_authorized':False,'schedules':[
        {'id':'slr','config':str(config),'sha256':speech.file_sha(config)},
        {'id':'cv','config':str(cv_config),'sha256':speech.file_sha(cv_config)}]}))
    digest,_=queue.inventory(q,state)
    ample(monkeypatch)
    monkeypatch.setattr(speech.LicensedSpeechSchedule,'execute',
        lambda *a:{**counts(),'pending_seconds':8.,'held_seconds':8.})
    runner=queue.LicensedSpeechQueue(state,config=q)
    assert runner.tick(lambda:None)
    assert not queue.status_path(state,digest,'slr').exists()
    assert json.loads(queue.status_path(state,digest,'cv').read_text())['completed_batches']==1
