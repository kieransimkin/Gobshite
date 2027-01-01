"""LibriVox acquisition-to-preparation scheduling, using synthetic chapters."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from gobshite import librivox_acquisition as lv
from gobshite import librivox_speech_pending as excerpt
from gobshite import licensed_acquisition as manager
from gobshite import licensed_acquisition_schedule as acquisition
from gobshite import licensed_collection_index as collection
from gobshite import licensed_speech_schedule as speech
from gobshite import licensed_speech_queue as queue

FP='a'*64


@pytest.fixture
def setup(owned_tmp,monkeypatch):
    state=owned_tmp/'workspace'/'.gobshite';state.mkdir(parents=True)
    source=owned_tmp/'source'
    output=owned_tmp/'output';output.mkdir()
    model=owned_tmp/'model';model.mkdir()
    gate=owned_tmp/'gate.json';gate.write_text(json.dumps({'path':str(model)}))
    inventory=owned_tmp/'inventory.json'
    inventory.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,
        'sources':[{'id':'regional','kind':'librivox-source','directory':str(source)}]}))
    acq=owned_tmp/'acq.json'
    acq.write_text(json.dumps({'schema':acquisition.SCHEMA,'inventory':str(inventory),
        'inventory_sha256':speech.file_sha(inventory),'sources':['regional'],
        'acknowledge_source_terms':True,'interval_seconds':900,'timeout_seconds':3600}))
    config=owned_tmp/'prepare.json'
    obj={'schema':speech.SCHEMA,'kind':'librivox','acquisition_config':str(acq),
         'acquisition_config_sha256':speech.file_sha(acq),'source_id':'regional',
         'output_root':str(output),'speech_config':str(gate),'speech_config_sha256':speech.file_sha(gate),
         'model_fingerprint':FP,'acknowledge_source_terms':True,'interval_seconds':900,
         'batch_limit':2,'max_batches':2,'timeout_seconds':60}
    config.write_text(json.dumps(obj))
    def metadata(item):
        files=[]
        for name in lv.WORKS[item][1]:
            raw=name.encode()
            files.append({'name':name,'source':'original','size':str(len(raw)),
                'md5':hashlib.md5(raw,usedforsecurity=False).hexdigest(),
                'sha1':hashlib.sha1(raw,usedforsecurity=False).hexdigest()})
        return json.dumps({'metadata':{'identifier':item},'files':files}).encode()
    def fetch(root,row,*,progress):
        raw=row['file'].encode()
        (root/row['file']).write_bytes(raw)
        return {**row,'actual_sha256':hashlib.sha256(raw).hexdigest()}
    monkeypatch.setattr(lv,'fetch_metadata',metadata)
    monkeypatch.setattr(lv,'fetch_original',fetch)
    monkeypatch.setattr(lv.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))
    def complete():
        lv.acquire(source,acknowledge=True)
        (state/acquisition.FILENAME).write_text(json.dumps({'schema':acquisition.STATUS,
            'config_sha256':speech.file_sha(acq),'inventory_sha256':speech.file_sha(inventory),
            'status':'complete','completed':{'regional':speech.file_sha(source/'acquisition.json')},
            'training_authorized':False}))
    return state,source,output,config,obj,complete


def counts():
    return {'source_count':2,'pending_review':1,'held_acoustic':1,
            'pending_seconds':8.,'held_seconds':8.,'results_sha256':'c'*64,'plan_sha256':'d'*64}


def test_waits_and_binds_real_acquisition_metadata(setup,monkeypatch):
    state,source,output,config,obj,complete=setup
    runner=speech.LicensedSpeechSchedule(state,config=config)
    assert not runner.tick(lambda:pytest.fail('Released model before acquisition'))
    assert not runner.path.exists()
    complete()
    runner.next_check=0
    def execute(cfg,n,stopping):
        assert cfg['source_root']==source
        assert json.loads(runner.path.read_text())['source_binding']==cfg['source_binding']
        assert speech.cohort_path(cfg,1)==output/'batch-0001'/'cohort'
        return counts()
    monkeypatch.setattr(runner,'execute',execute)
    assert runner.tick(lambda:None)
    old=json.loads(runner.path.read_text())
    assert old['completed_batches']==1 and old['status']=='waiting'
    assert old['source_binding']['receipt_sha256']==speech.file_sha(source/'acquisition.json')
    assert old['source_binding']['discovery_sha256']==speech.file_sha(source/'discovery.json')
    assert set(old['source_binding']['metadata_sha256'])==set(lv.WORKS)


@pytest.mark.parametrize('filename',['discovery.json','acquisition.json','snapshot'])
def test_live_pins_detect_mutation(setup,filename):
    state,source,_,config,_,complete=setup
    complete()
    cfg=speech.load(config,state)
    speech.check_live_pins(config,cfg)
    path=lv.snapshot_path(source,next(iter(lv.WORKS))) if filename=='snapshot' else source/filename
    path.write_bytes(path.read_bytes()+b' ')
    with pytest.raises(ValueError,match='authorization changed'):
        speech.check_live_pins(config,cfg)


def test_storage_and_exact_duration(setup,monkeypatch):
    state,source,_,config,_,complete=setup
    complete()
    cfg=speech.load(config,state)
    monkeypatch.setattr(speech.shutil,'disk_usage',lambda _:SimpleNamespace(
        free=speech.RESERVE+speech.BATCH_BYTES))
    assert not speech.disk_ready(cfg)
    runner=speech.LicensedSpeechSchedule(state,config=config)
    assert not runner.tick(lambda:pytest.fail('Released model without chapter retention space'))
    assert not runner.path.exists()
    assert speech.validate_counts(counts(),2,kind='librivox')==counts()
    with pytest.raises(ValueError,match='duration'):
        speech.validate_counts({**counts(),'held_seconds':7.9},2,kind='librivox')


def test_two_real_scheduled_batches_and_history(setup,monkeypatch):
    state,source,output,config,_,complete=setup
    complete()
    cfg=speech.load(config,state)
    # Real publisher receipt, excerpt planner, audit and collection index.
    # Only MP3 decoding and the native acoustic model are substituted.
    chapters={row['file']:i for i,row in enumerate(lv.receipt(source)['rows'],1)}
    monkeypatch.setattr(excerpt.cv,'resolve',lambda _: 'fixture-ffmpeg')
    def decode(src,dest,fmt,seconds,tool):
        assert fmt=='mp3' and seconds==64
        excerpt.write_wav(dest,bytes([chapters[src.name],0])*(64*excerpt.RATE))
    class Gate:
        fingerprint=FP
        def score(self,path):
            passed=excerpt.pcm(path)[0]%2==1
            return {'backend':'stemlab.speech_events','frames':8*excerpt.RATE,
                    'model_fingerprint':FP,'accent_confirmed':False,'training_eligible':False,
                    'passes':passed,'clean_fraction':.9 if passed else .5,'windows':1,
                    'model_id':'fixture','stemlab_version':'fixture',
                    'thresholds':{'speech_event_threshold':.5,'music_event_threshold':.25,
                                  'min_clean_fraction':.8}}
    real_prepare=excerpt.prepare
    monkeypatch.setattr(excerpt,'prepare',lambda *a,**kw:real_prepare(
        *a,**kw,gate_factory=lambda *a,**k:Gate(),decoder=decode))
    pins=[]
    with collection.locked(state) as index:
        for n in range(2):
            result=speech.run_batch(cfg,n,state,pins,collection=index)
            speech.validate_counts(result,2,kind='librivox')
            pins.append({k:result[k] for k in ('plan_sha256','results_sha256')})
        sources,groups=speech.history(cfg,2,pins)
        assert len(sources)==4 and groups==set()
        assert sources<=index.exclusions()[0]
        assert collection.summary(index.doc)['records']==4
    cohort=speech.cohort_path(cfg,1)
    assert speech.file_sha(cohort/'source-plan.json')==pins[0]['plan_sha256']
    path=cohort/'source-plan.json'
    path.write_bytes(path.read_bytes()+b' ')
    with pytest.raises(ValueError,match='manifest differs'):
        speech.history(cfg,2,pins)


def test_queue_runs_ready_cv_while_librivox_waits(setup,owned_tmp,monkeypatch):
    state,source,output,config,obj,complete=setup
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
    path=owned_tmp/'queue.json'
    path.write_text(json.dumps({'schema':queue.SCHEMA,'training_authorized':False,'schedules':[
        {'id':'lv','config':str(config),'sha256':speech.file_sha(config)},
        {'id':'cv','config':str(cv_config),'sha256':speech.file_sha(cv_config)}]}))
    digest,_=queue.inventory(path,state)
    monkeypatch.setattr(speech.LicensedSpeechSchedule,'execute',lambda *a:counts())
    runner=queue.LicensedSpeechQueue(state,config=path)
    assert runner.tick(lambda:None)
    assert not queue.status_path(state,digest,'lv').exists()
    assert json.loads(queue.status_path(state,digest,'cv').read_text())['completed_batches']==1
    complete()
    runner.next_check=0
    assert runner.tick(lambda:None)
    assert json.loads(queue.status_path(state,digest,'lv').read_text())['completed_batches']==1
