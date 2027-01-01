"""Offline integration of exact narrator plans with the acquisition worker."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from gobshite import librivox_acquisition as lv
from gobshite import librivox_reader_acquisition as reader
from gobshite import licensed_acquisition as manager
from gobshite import licensed_acquisition_schedule as schedule
from gobshite import licensed_speech_schedule as speech
from gobshite import licensed_speech_queue as queue
from gobshite import librivox_speech_pending as excerpt
from gobshite import licensed_collection_index as collection


@pytest.fixture
def configured(owned_tmp,monkeypatch):
    root=owned_tmp/'source'
    state=owned_tmp/'workspace'/'.gobshite'
    state.mkdir(parents=True)
    raw=json.dumps({'books':[{'id':'1','language':'English',
        'url_librivox':'https://librivox.org/fixture/',
        'url_iarchive':'https://archive.org/details/fixture',
        'sections':[{'id':'1','language':'English','file_name':'chapter.mp3',
                     'readers':[{'reader_id':'2487'}]}]}]}).encode()
    payload=b'fixture original'
    metadata=json.dumps({'metadata':{'identifier':'fixture'},'files':[{
        'name':'chapter.mp3','source':'original','size':str(len(payload)),
        'md5':hashlib.md5(payload,usedforsecurity=False).hexdigest(),
        'sha1':hashlib.sha1(payload,usedforsecurity=False).hexdigest()}]}).encode()
    monkeypatch.setattr(lv,'fetch_metadata',lambda item,**kw:metadata)
    monkeypatch.setattr(reader.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))
    reader.create_plan(root,raw)
    pin=lv.cv.file_sha(root/'plan.json')
    inventory=owned_tmp/'inventory.json'
    inventory.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,
        'sources':[{'id':'reader','kind':'librivox-reader-source','directory':str(root),
                    'plan_sha256':pin}]}))
    config=owned_tmp/'schedule.json'
    config.write_text(json.dumps({'schema':schedule.SCHEMA,'inventory':str(inventory),
        'inventory_sha256':lv.cv.file_sha(inventory),'sources':['reader'],
        'acknowledge_source_terms':True,'interval_seconds':900,'timeout_seconds':3600}))
    calls=[]
    def fetch(root,row,*,authorized,progress):
        assert authorized=={'fixture':{'chapter.mp3'}}
        (root/row['file']).write_bytes(payload)
        calls.append(row['file'])
        return {**row,'actual_sha256':hashlib.sha256(payload).hexdigest()}
    monkeypatch.setattr(lv,'fetch_original',fetch)
    return state,root,inventory,config,calls


def test_pinned_plan_ready_without_audio_and_disk_preflight(configured,monkeypatch):
    state,root,inventory,config,calls=configured
    cfg=schedule.load(config,state)
    entry=cfg['entries']['reader']
    report=manager.local_status(entry)
    assert report['status']=='not-provisioned'
    assert report['planned_originals']==1
    assert report['planned_bytes']>0
    assert schedule.enough_space(entry)
    monkeypatch.setattr(schedule.shutil,'disk_usage',lambda _:SimpleNamespace(
        free=lv.RESERVE+report['planned_bytes']+reader.MAX_PLAN-1))
    assert not schedule.enough_space(entry)
    assert calls==[]


def test_receipt_completion_and_reuse(configured,monkeypatch):
    state,root,inventory,config,calls=configured
    runner=schedule.AcquisitionSchedule(state,config=config)
    cfg=schedule.load(config,state)
    entry=cfg['entries']['reader']
    with pytest.raises(PermissionError):
        manager.acquire(entry)
    assert calls==[]
    def execute(cfg,ident,stopping):
        assert ident=='reader'
        assert schedule.read_status(runner.path,cfg)['status']=='running'
        return manager.acquire(cfg['entries'][ident],acknowledge=True)
    monkeypatch.setattr(runner,'execute',execute)
    assert runner.tick()
    old=schedule.read_status(runner.path,cfg)
    assert old['status']=='complete'
    assert old['completed']['reader']==lv.cv.file_sha(root/'acquisition.json')
    verified=manager.acquire(entry,acknowledge=True)
    assert verified['status']=='publisher-assets-verified'
    assert verified['plan_sha256']==entry['plan_sha256']
    assert calls==['chapter.mp3']


def test_metadata_mutation_defers_schedule(configured):
    state,root,inventory,config,calls=configured
    cfg=schedule.load(config,state)
    path=root/reader.snapshot_name('fixture')
    path.write_bytes(path.read_bytes()+b' ')
    with pytest.raises(ValueError,match='plan or metadata differs'):
        schedule.unchanged(config,cfg)
    runner=schedule.AcquisitionSchedule(state,config=config)
    assert not runner.tick()
    assert not runner.path.exists()
    assert calls==[]


def test_partial_source_is_not_replayed(configured):
    state,root,inventory,config,calls=configured
    cfg=schedule.load(config,state)
    entry=cfg['entries']['reader']
    (root/'chapter.mp3.part').write_bytes(b'partial')
    assert manager.local_status(entry)['status']=='uncertain-extraction'
    with pytest.raises(ValueError,match='Inspect uncertain'):
        schedule.enough_space(entry)
    assert not schedule.AcquisitionSchedule(state,config=config).tick()
    assert calls==[]


def test_inventory_pin_cannot_be_substituted(configured):
    state,root,inventory,config,calls=configured
    obj=json.loads(inventory.read_text())
    obj['sources'][0]['plan_sha256']='b'*64
    inventory.write_text(json.dumps(obj))
    with pytest.raises(ValueError,match='authorization differs'):
        manager.load(inventory)
    assert calls==[]



def preparation_config(configured,owned_tmp):
    state,root,inventory,config,calls=configured
    model=owned_tmp/'model';model.mkdir()
    gate=owned_tmp/'gate.json'
    gate.write_text(json.dumps({'path':str(model)}))
    output=owned_tmp/'output';output.mkdir()
    prepare=owned_tmp/'prepare.json'
    prepare.write_text(json.dumps({'schema':speech.SCHEMA,'kind':'librivox-reader',
        'acquisition_config':str(config),'acquisition_config_sha256':speech.file_sha(config),
        'source_id':'reader','output_root':str(output),'speech_config':str(gate),
        'speech_config_sha256':speech.file_sha(gate),'model_fingerprint':'a'*64,
        'acknowledge_source_terms':True,'interval_seconds':900,'batch_limit':1,
        'max_batches':1,'timeout_seconds':60}))
    return prepare,output


def finish_acquisition(configured):
    state,root,inventory,config,calls=configured
    cfg=schedule.load(config,state)
    result=manager.acquire(cfg['entries']['reader'],acknowledge=True)
    (state/schedule.FILENAME).write_text(json.dumps({'schema':schedule.STATUS,
        'config_sha256':cfg['config_sha256'],'inventory_sha256':cfg['inventory_sha256'],
        'status':'complete','completed':{'reader':result['receipt_sha256']},
        'training_authorized':False}))


def test_reader_queue_waits_and_checks_completed_metadata(configured,owned_tmp):
    state,root,_,_,calls=configured
    config,output=preparation_config(configured,owned_tmp)
    with pytest.raises(speech.AwaitingAcquisition):
        speech.load(config,state)
    q=owned_tmp/'queue.json'
    q.write_text(json.dumps({'schema':queue.SCHEMA,'training_authorized':False,
        'schedules':[{'id':'reader','config':str(config),'sha256':speech.file_sha(config)}]}))
    digest,_=queue.inventory(q,state)
    runner=queue.LicensedSpeechQueue(state,config=q)
    assert not runner.tick(lambda:pytest.fail('Released model before acquisition'))
    assert not queue.status_path(state,digest,'reader').exists()
    finish_acquisition(configured)
    cfg=speech.load(config,state)
    assert cfg['kind']=='librivox-reader'
    assert cfg['source_binding']['reader_plan_sha256']==speech.file_sha(root/'plan.json')
    speech.check_live_pins(config,cfg)
    (root/'catalogue.json').write_bytes((root/'catalogue.json').read_bytes()+b' ')
    with pytest.raises(ValueError,match='authorization changed'):
        speech.check_live_pins(config,cfg)


def test_scheduled_reader_preparation_and_portable_audit(configured,owned_tmp,monkeypatch):
    state,root,inventory,_,calls=configured
    config,output=preparation_config(configured,owned_tmp)
    config.write_text(json.dumps({**json.loads(config.read_text()),'max_batches':2}))
    finish_acquisition(configured)
    cfg=speech.load(config,state)
    assert speech.disk_ready(cfg)
    entry=manager.load(inventory)[1]['reader']
    assert manager.intake_root(entry)==root
    manifest=excerpt.plan(root,1)
    assert manifest['schema']==excerpt.READER_SCHEMA
    assert manifest['reader_plan_sha256']==entry['plan_sha256']
    assert manifest['source_rows'][0]['reader_id']=='2487'
    assert manifest['source_rows'][0]['accent_confirmed'] is False
    monkeypatch.setattr(excerpt.cv,'resolve',lambda _: 'fixture-ffmpeg')
    def decode(src,dest,fmt,seconds,tool):
        assert fmt=='mp3' and seconds==64
        excerpt.write_wav(dest,b'\x01\x00'*(64*excerpt.RATE))
    class Gate:
        fingerprint='a'*64
        def score(self,path):
            return {'backend':'stemlab.speech_events','frames':8*excerpt.RATE,
                'model_fingerprint':self.fingerprint,'accent_confirmed':False,
                'training_eligible':False,'passes':True,'clean_fraction':.9,
                'windows':1,'model_id':'fixture','stemlab_version':'fixture',
                'thresholds':{'speech_event_threshold':.5,'music_event_threshold':.25,
                              'min_clean_fraction':.8}}
    real_prepare=excerpt.prepare
    monkeypatch.setattr(excerpt,'prepare',lambda *a,**kw:real_prepare(
        *a,**kw,gate_factory=lambda *a,**k:Gate(),decoder=decode))
    with collection.locked(state) as index:
        result=speech.run_batch(cfg,0,state,[],collection=index)
        assert result['pending_seconds']==8 and result['held_seconds']==0
        speech.validate_counts(result,1,kind='librivox-reader')
        pins=[{k:result[k] for k in ('plan_sha256','results_sha256')}]
        sources,groups=speech.history(cfg,1,pins)
        assert groups==set() and sources=={manifest['source_rows'][0]['actual_sha256']}
        assert sources<=index.exclusions()[0]
    cohort=speech.cohort_path(cfg,1)
    audit=excerpt.publisher.audit(cohort,'librivox',fingerprint='a'*64)
    assert audit['training_eligible'] is False and audit['pending_review']==1
    from gobshite import librivox_acoustic_history as acoustic
    history=owned_tmp/'acoustic-history.json'
    history.write_text(json.dumps({'schema':acoustic.SCHEMA,'fingerprint':'a'*64,
        'training_authorized':False,'cohorts':[{'directory':str(cohort),
            'source_plan_sha256':speech.file_sha(cohort/'source-plan.json'),
            'results_sha256':audit['results_sha256']}]}))
    pin=speech.file_sha(history)
    assert acoustic.feedback(history,pin)==({'2487':{'checked':1,'accepted':1}},'a'*64)
    from gobshite import librivox_review_feedback as human
    review=owned_tmp/'human-history.json'
    observation=audit['rows'][0]
    decision={'id':observation['id'],'pcm_sha256':observation['pcm_sha256'],
              'decision':'not-useful','evidence_sha256':'b'*64}
    doc={'schema':human.SCHEMA,'fingerprint':'a'*64,'training_authorized':False,
        'cohorts':[{'directory':str(cohort),'source_plan_sha256':speech.file_sha(cohort/'source-plan.json'),
                    'results_sha256':audit['results_sha256'],'decisions':[decision]}]}
    review.write_text(json.dumps(doc))
    review_pin=speech.file_sha(review)
    assert human.feedback(review,review_pin)==({'2487':{'checked':1,'accepted':0}},'a'*64)
    decision['pcm_sha256']='0'*64
    review.write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='excerpt binding differs'):
        human.feedback(review,speech.file_sha(review))
    decision['pcm_sha256']=observation['pcm_sha256']
    review.write_text(json.dumps(doc))
    assert speech.file_sha(review)==review_pin
    from gobshite import panel_licensed_review as panel
    import base64
    store=owned_tmp/'panel-review-store.json'
    packet=panel.dispatch(history,pin,store,{'operation':'licensed-review-list'})
    assert len(packet['tasks'])==1 and packet['tasks'][0]['decision'] is None
    task=packet['tasks'][0]
    bound={'history_sha256':pin,'task_id':task['task_id'],'pcm_sha256':task['pcm_sha256']}
    assert str(cohort) not in json.dumps(packet)
    wav=panel.dispatch(history,pin,store,{'operation':'licensed-review-audio',**bound})
    assert base64.b64decode(wav['wav_base64'])==(cohort/(observation['id']+'.wav')).read_bytes()
    request={'operation':'licensed-review-save',**bound,'confirmed':True,'decision':'not-useful'}
    with pytest.raises(ValueError):
        panel.dispatch(history,pin,store,{**request,'confirmed':False})
    with pytest.raises(ValueError):
        panel.dispatch(history,pin,store,{**request,'pcm_sha256':'0'*64})
    assert not store.exists()
    audit_calls=[]
    real_audit=human.publisher.audit
    def count_audit(directory,*args,**kwargs):
        audit_calls.append(directory)
        return real_audit(directory,*args,**kwargs)
    monkeypatch.setattr(human.publisher,'audit',count_audit)
    saved=panel.dispatch(history,pin,store,request)
    assert audit_calls==[cohort]
    assert saved['decision']=='not-useful' and saved['training_authorized'] is False
    store_pin=speech.file_sha(store)
    assert panel.dispatch(history,pin,store,request)==saved
    assert speech.file_sha(store)==store_pin
    with pytest.raises(ValueError,match='Existing judgment differs'):
        panel.dispatch(history,pin,store,{**request,'decision':'useful'})
    assert panel.dispatch(history,pin,store,{'operation':'licensed-review-list'})['tasks'][0]['decision']=='not-useful'
    audit_calls.clear()
    indexed,model=human.observation_index(store,store_pin,verify_audio=False)
    assert indexed=={manifest['source_rows'][0]['actual_sha256']:
                     ('2487','not-useful',observation['pcm_sha256'])}
    assert model=='a'*64 and audit_calls==[]
    journal=cohort/'results.jsonl'
    raw_journal=journal.read_bytes()
    raw_rows=human.pinned_journal(journal,speech.file_sha(journal))
    assert raw_rows[0]['actual_sha256']==manifest['source_rows'][0]['actual_sha256']
    assert 'source_sha256' not in raw_rows[0]
    with pytest.raises(ValueError,match='Pinned review evidence differs'):
        human.pinned_journal(journal,'0'*64)
    # The decoder must reject duplicate keys even if the supplied pin matches.
    malformed=owned_tmp/'duplicate-key.json'
    malformed.write_bytes(b'{"id":1,"id":2}')
    with pytest.raises(ValueError,match='Duplicate JSON key'):
        human.pinned_json(malformed,speech.file_sha(malformed))
    assert journal.read_bytes()==raw_journal

    assert human.feedback(store,store_pin)==({'2487':{'checked':1,'accepted':0}},'a'*64)
    assert audit_calls==[cohort]
    # Historical metadata validation is deliberately not an audio audit.
    audio_file=cohort/(observation['id']+'.wav')
    original=audio_file.read_bytes()
    audio_file.write_bytes(original[:-1])
    try:
        assert human.observation_index(store,store_pin,verify_audio=False)==(indexed,model)
        with pytest.raises(ValueError):
            human.feedback(store,store_pin)
    finally:
        audio_file.write_bytes(original)
    monkeypatch.setattr(human.publisher,'audit',real_audit)
    monkeypatch.delenv(human.ENV,raising=False)
    monkeypatch.delenv(human.PIN_ENV,raising=False)
    monkeypatch.setenv(human.STORE_ENV,str(store))
    scan,scan_pin=ranking_scan(owned_tmp,monkeypatch)
    rank=owned_tmp/'acoustic-ranking.json'
    manager.rank_reader_pages(inventory,scan,rank,inventory_sha256=speech.file_sha(inventory),
         scan_sha256=scan_pin,acoustic_history_path=history,acoustic_history_sha256=pin)
    ranking=json.loads(rank.read_bytes())
    assert ranking['acoustic_pass_counts']=={'2487':{'checked':1,'accepted':1}}
    assert ranking['acoustic_model_fingerprint']=='a'*64
    assert ranking['acoustic_history_sha256']==pin
    with pytest.raises(ValueError,match='history digest'):
        acoustic.feedback(history,'b'*64)
    from gobshite import librivox_scheduled_acoustic_feedback as scheduled
    from gobshite import librivox_discovery_schedule as recurring
    from gobshite import librivox_reader_discovery as catalogue
    monkeypatch.setenv(speech.ENV,str(config))
    monkeypatch.delenv(queue.ENV,raising=False)
    state_path=state/speech.FILENAME
    committed={'schema':speech.STATUS,'config_sha256':cfg['config_sha256'],
        'source_binding':cfg['source_binding'],'status':'waiting','completed_batches':1,
        'batch_pins':pins,'finished_epoch':10000,'last_completed_epoch':10000,
        'next_due_epoch':10900,'training_authorized':False}
    state_path.write_text(json.dumps({**committed,'status':'running','completed_batches':0,
                                      'batch_pins':[],'started_epoch':9000}))
    auto=owned_tmp/'auto-history.json'
    assert scheduled.snapshot(state,auto)==(None,None) and not auto.exists()
    monkeypatch.delenv(panel.HISTORY,raising=False)
    monkeypatch.delenv(panel.PIN,raising=False)
    monkeypatch.setenv(panel.STATE,str(state))
    listing={'operation':'licensed-review-list'}
    empty=panel.configured_dispatch(listing)
    assert empty['tasks']==[] and empty['training_authorized'] is False
    with pytest.raises(ValueError,match='No completed'):
        panel.configured_dispatch({'operation':'licensed-review-audio',**bound})
    state_path.write_text(json.dumps(committed))
    path,auto_pin=scheduled.snapshot(state,auto)
    assert path==auto and acoustic.feedback(path,auto_pin)==({'2487':{'checked':1,'accepted':1}},'a'*64)
    automatic=panel.configured_dispatch(listing)
    assert automatic['history_sha256']==auto_pin and automatic['history_sha256']!=empty['history_sha256']
    assert automatic['tasks']==[{**task,'decision':'not-useful'}]
    assert panel.configured_dispatch(listing)==automatic
    # A child can create an uncommitted batch directory before its parent
    # publishes a new pin. Neither running nor blocked attempts admit it.
    partial=output/'batch-0002'
    partial.mkdir()
    (partial/'plan.json').write_text('{}')
    for status in ('running','blocked'):
        state_path.write_text(json.dumps({**committed,'status':status,'started_epoch':11000,
                                          'finished_epoch':12000}))
        assert panel.configured_dispatch(listing)==automatic
        target=owned_tmp/f'{status}-history.json'
        assert scheduled.snapshot(state,target)==(target,auto_pin)
    state_path.write_text(json.dumps({**committed,'status':'complete'}))
    with pytest.raises(ValueError,match='Invalid committed preparation state'):
        panel.configured_dispatch(listing)
    state_path.write_text(json.dumps(committed))
    auto_bound={**bound,'history_sha256':auto_pin}
    assert panel.configured_dispatch({'operation':'licensed-review-audio',**auto_bound})==wav
    assert panel.configured_dispatch({**request,'history_sha256':auto_pin})==saved
    with pytest.raises(ValueError,match='history changed'):
        panel.configured_dispatch({**request,'history_sha256':empty['history_sha256']})
    assert speech.file_sha(store)==store_pin
    # The same committed evidence is discoverable via the actual queue binding.
    q=owned_tmp/'feedback-queue.json'
    q.write_text(json.dumps({'schema':queue.SCHEMA,'training_authorized':False,
        'schedules':[{'id':'reader','config':str(config),'sha256':speech.file_sha(config)}]}))
    qpin,_=queue.inventory(q,state)
    queue.status_path(state,qpin,'reader').write_text(json.dumps(committed))
    monkeypatch.delenv(speech.ENV)
    monkeypatch.setenv(queue.ENV,str(q))
    assert panel.configured_dispatch(listing)==automatic
    monkeypatch.setenv(panel.HISTORY,str(history))
    monkeypatch.setenv(panel.PIN,pin)
    assert panel.configured_dispatch(listing)['history_sha256']==pin
    monkeypatch.delenv(panel.PIN)
    with pytest.raises(ValueError,match='Pair the explicit'):
        panel.configured_dispatch(listing)
    monkeypatch.delenv(panel.HISTORY)
    # The committed index survives removal of the preparation configuration.
    from gobshite import librivox_committed_cohorts as archive
    _,index_path,_=archive.paths(state)
    index_pin=speech.file_sha(index_path)
    assert len(archive.read(state,index_path)['cohorts'])==1
    monkeypatch.delenv(queue.ENV)
    assert panel.configured_dispatch(listing)==automatic
    assert panel.configured_dispatch({'operation':'licensed-review-audio',**auto_bound})==wav
    assert panel.configured_dispatch({**request,'history_sha256':auto_pin})==saved
    retained=owned_tmp/'retained-history.json'
    assert scheduled.snapshot(state,retained)==(retained,auto_pin)
    assert speech.file_sha(index_path)==index_pin and speech.file_sha(store)==store_pin
    other=owned_tmp/'other-model.json'
    assert scheduled.snapshot(state,other,fingerprint='b'*64)==(None,None)
    assert not other.exists()
    monkeypatch.setenv(panel.PAGE,'1')
    assert panel.configured_dispatch(listing)['tasks']==[]
    monkeypatch.delenv(panel.PAGE)
    monkeypatch.setenv(panel.MODEL,'b'*64)
    assert panel.configured_dispatch(listing)['tasks']==[]
    monkeypatch.delenv(panel.MODEL)
    catalogue_request={'operation':'licensed-review-catalogue'}
    assert panel.configured_dispatch(catalogue_request)=={
        'models':[{'model_sha256':'a'*64,'cohorts':1,'pages':1,
                   'eligible_excerpts':1,'unreviewed_excerpts':0,'unavailable_cohorts':0}],
        'default_model':'a'*64,'training_authorized':False}
    from gobshite import librivox_review_catalogue as review_catalogue
    archived=archive.read(state,index_path)['cohorts']
    stats={'hits':0,'misses':0,'metadata_bytes':0,'invalid_shards':0}
    assert review_catalogue.summarize(state,archived,stats=stats)=={
        'a'*64:{'task_ids':{task['task_id']},'unavailable_cohorts':0}}
    assert stats['hits']==1 and stats['misses']==0 and stats['metadata_bytes']>0
    cache=state/review_catalogue.DIRECTORY
    shards=list(cache.glob('*.json'))
    assert len(shards)==1
    # Invalid advisory shards fall back to the original pinned journal.
    shards[0].write_text('{}')
    stats={'hits':0,'misses':0,'metadata_bytes':0,'invalid_shards':0}
    assert review_catalogue.summarize(state,archived,stats=stats)['a'*64]['task_ids']=={task['task_id']}
    assert stats['invalid_shards']==1 and stats['misses']==1
    shards[0].unlink()
    review_catalogue.summarize(state,archived)
    journal=cohort/'results.jsonl'
    original_journal=journal.read_bytes()
    try:
        journal.write_bytes(original_journal+b' ')
        summary=review_catalogue.summarize(state,archived)['a'*64]
        assert summary=={'task_ids':set(),'unavailable_cohorts':1}
    finally:
        journal.write_bytes(original_journal)
    scope={'model_sha256':'a'*64,'page':0}
    assert panel.configured_dispatch({**listing,**scope})==automatic
    assert panel.configured_dispatch({'operation':'licensed-review-audio',**auto_bound,**scope})==wav
    assert panel.configured_dispatch({**request,'history_sha256':auto_pin,**scope})==saved
    assert panel.configured_dispatch({**listing,**scope,'page':1})['tasks']==[]
    with pytest.raises(ValueError,match='No completed'):
        panel.configured_dispatch({**request,'history_sha256':auto_pin,**scope,'page':1})
    assert human.model_store(store,'a'*64)==store
    other_store=human.model_store(store,'b'*64)
    assert other_store!=store and not other_store.exists()
    assert human.snapshot(owned_tmp/'wrong-model-review.json',fingerprint='b'*64)==(None,None)
    assert speech.file_sha(store)==store_pin
    monkeypatch.setenv(panel.HISTORY,str(history))
    monkeypatch.setenv(panel.PIN,pin)
    assert panel.configured_dispatch(catalogue_request)['models']==[]
    with pytest.raises(ValueError,match='Explicit history'):
        panel.configured_dispatch({**listing,**scope})
    monkeypatch.delenv(panel.HISTORY)
    monkeypatch.delenv(panel.PIN)
    # An old queue can be removed without losing its previously archived tasks.
    # Drive a recurring discovery tick using real retained metadata fixtures.
    pages=[(scan/f'catalogue-{i:07d}.json').read_bytes() for i in range(2)]
    monkeypatch.setattr(catalogue,'fetch',lambda offset,limit:pages[offset])
    monkeypatch.setattr(lv,'fetch_metadata',ranked_metadata)
    destination=owned_tmp/'feedback-discovery'
    destination.mkdir()
    spec=owned_tmp/'feedback-discovery.json'
    spec.write_text(json.dumps({'schema':recurring.SCHEMA,'output_root':str(destination),
        'acknowledge_metadata_requests':True,'start_offset':0,'page_limit':1,'scan_pages':2,
        'plan_pages':1,'candidate_count':1,'max_runs':1,'interval_seconds':900,'timeout_seconds':60}))
    runner=schedule.AcquisitionSchedule(state,config=configured[3],discovery_config=spec)
    monkeypatch.setattr(runner.discovery,'execute',
        lambda cfg,acq,number,stopping:recurring.run_once(spec,state,acq,number))
    assert runner.tick()
    discovery_cfg=recurring.load(spec,state)
    assert recurring.read_status(state,discovery_cfg)['status']=='awaiting-review'
    run=recurring.run_path(discovery_cfg,1)
    generated=json.loads((run/'plans'/'ranking.json').read_bytes())
    assert generated['acoustic_pass_counts']=={'2487':{'checked':1,'accepted':1}}
    assert generated['acoustic_history_sha256']==speech.file_sha(run/'acoustic-history.json')
    assert generated['review_usefulness_counts']=={'2487':{'checked':1,'accepted':0}}
    assert generated['review_history_sha256']==speech.file_sha(run/'review-history.json')==store_pin
    novel=json.loads((run/'novel-narrators.json').read_bytes())
    receipt=json.loads((run/'result.json').read_bytes())
    assert novel['novel_reader_ids_observed']==0
    assert novel['known_reader_ids_observed']==2
    assert novel['scan_sha256']==receipt['scan_sha256']
    assert receipt['novel_narrators_sha256']==speech.file_sha(run/'novel-narrators.json')
    assert novel['training_authorized'] is False
    attributed=json.loads((run/'narrator-attribution.json').read_bytes())
    assert attributed['matched_shortlist_ids']==0 and len(attributed['leads'])==5
    assert attributed['scan_sha256']==receipt['scan_sha256']
    assert receipt['narrator_attribution_sha256']==speech.file_sha(run/'narrator-attribution.json')
    assert attributed['training_authorized'] is False
    targets=json.loads((run/'demonstration-targets.json').read_bytes())
    assert targets['exact_matches']==0 and targets['targets']==[]
    assert targets['scan_sha256']==receipt['scan_sha256']
    assert receipt['demonstration_targets_sha256']==speech.file_sha(run/'demonstration-targets.json')
    assert targets['audio_downloaded'] is False and targets['training_authorized'] is False
    proposal_path=run/'demonstration-plans'/'proposals.json'
    proposal_report=json.loads(proposal_path.read_bytes())
    assert proposal_report['proposals']==[] and proposal_report['decisions']==[]
    assert proposal_report['scan_sha256']==receipt['scan_sha256']
    assert receipt['demonstration_proposals_sha256']==speech.file_sha(proposal_path)
    community_path=run/'community-narrator-research.json'
    community=json.loads(community_path.read_bytes())
    assert receipt['community_narrator_research_sha256']==speech.file_sha(community_path)
    assert community['matched_readers']==0 and len(community['leads'])==7
    assert community['training_authorized'] is False
    assert proposal_report['audio_downloaded'] is False and proposal_report['training_authorized'] is False
    assert calls==['chapter.mp3']
    root.rename(owned_tmp/'moved-source')
    assert acoustic.feedback(history,pin)==({'2487':{'checked':1,'accepted':1}},'a'*64)
    assert excerpt.publisher.audit(cohort,'librivox',fingerprint='a'*64)==audit
    path=cohort/'catalogue.json'
    path.write_bytes(path.read_bytes()+b' ')
    with pytest.raises(ValueError,match='plan or metadata differs'):
        excerpt.publisher.audit(cohort,'librivox',fingerprint='a'*64)


def ranking_scan(owned_tmp,monkeypatch):
    from gobshite import librivox_reader_discovery as discovery
    def page(ident,reader_id):
        return json.dumps({'books':[{'id':str(ident),'language':'English',
            'url_librivox':f'https://librivox.org/book-{ident}/',
            'url_iarchive':f'https://archive.org/details/book-{ident}',
            'sections':[{'id':str(ident),'language':'English',
                         'file_name':f'chapter-{ident}.mp3',
                         'readers':[{'reader_id':reader_id}]}]}]}).encode()
    pages=[page(10,'2487'),page(11,'7315')]
    monkeypatch.setattr(discovery,'fetch',lambda offset,limit:pages[offset])
    scan=owned_tmp/'scan'
    discovery.scan(scan,limit=1,pages=2)
    monkeypatch.setattr(discovery,'fetch',lambda *a:pytest.fail('Unexpected network'))
    monkeypatch.delenv('GOBSHITE_SYNTHESIS_COLLECTION_PLAN',raising=False)
    return scan,lv.cv.file_sha(scan/'scan.json')


def test_manager_ranking_reuses_real_completed_receipt(configured,owned_tmp,monkeypatch,capsys):
    state,root,inventory,config,calls=configured
    scan,pin=ranking_scan(owned_tmp,monkeypatch)
    output=owned_tmp/'rank.json'
    args=['rank-reader-pages',str(inventory),str(scan),str(output),
          '--inventory-sha256',lv.cv.file_sha(inventory),'--scan-sha256',pin]
    capsys.readouterr()
    manager.main(args)
    report=json.loads(output.read_bytes())
    assert report['historical_reader_counts']=={}
    assert report['unprovisioned_reader_sources']==1
    assert report['ranked_pages'][0]['offset']==0
    assert calls==[]
    finish_acquisition(configured)
    second=owned_tmp/'rank2.json'
    args[3]=str(second)
    capsys.readouterr()
    manager.main(args)
    report=json.loads(second.read_bytes())
    assert report['historical_reader_counts']=={'2487':1}
    assert report['ranked_pages'][0]['offset']==1
    assert report['managed_history_sources'][0]['receipt_sha256']==lv.cv.file_sha(root/'acquisition.json')
    out=capsys.readouterr().out
    assert json.loads(out)['historical_sources']==1
    assert '2487' not in out and str(root) not in out
    assert calls==['chapter.mp3']


def test_manager_ranking_fails_closed_on_uncertain_state(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    scan,pin=ranking_scan(owned_tmp,monkeypatch)
    output=owned_tmp/'rank.json'
    (root/'chapter.mp3.part').write_bytes(b'partial')
    with pytest.raises(ValueError,match='uncertain narrator'):
        manager.rank_reader_pages(inventory,scan,output,
                    inventory_sha256=lv.cv.file_sha(inventory),scan_sha256=pin)
    assert not output.exists() and calls==[]
    with pytest.raises(ValueError,match='inventory digest'):
        manager.rank_reader_pages(inventory,scan,output,
                    inventory_sha256='a'*64,scan_sha256=pin)
    assert not output.exists()


def ranked_metadata(item,*,authorized):
    name=next(iter(authorized[item]))
    payload=name.encode()
    return json.dumps({'metadata':{'identifier':item},'files':[{
        'name':name,'source':'original','size':str(len(payload)),
        'md5':hashlib.md5(payload,usedforsecurity=False).hexdigest(),
        'sha1':hashlib.sha1(payload,usedforsecurity=False).hexdigest()}]}).encode()


def test_generate_ranked_plans_without_acquiring(configured,owned_tmp,monkeypatch,capsys):
    state,root,inventory,config,calls=configured
    finish_acquisition(configured)
    scan,pin=ranking_scan(owned_tmp,monkeypatch)
    inventory_pin=lv.cv.file_sha(inventory)
    requests=[]
    def metadata(item,*,authorized):
        requests.append(item)
        return ranked_metadata(item,authorized=authorized)
    monkeypatch.setattr(lv,'fetch_metadata',metadata)
    output=owned_tmp/'plans'
    capsys.readouterr()
    manager.main(['plan-reader-pages',str(inventory),str(scan),str(output),
                  '--inventory-sha256',inventory_pin,'--scan-sha256',pin,'--max-pages','1'])
    batch=json.loads((output/'batch.json').read_bytes())
    assert requests==['book-11'] and calls==['chapter.mp3']
    assert batch['plans'][0]['offset']==1
    proposal=batch['proposed_sources'][0]
    assert manager.reader_plan(proposal)['source_rows'][0]['reader_id']=='7315'
    assert not (output/proposal['id']/'acquisition.json').exists()
    assert lv.cv.file_sha(inventory)==inventory_pin
    assert json.loads(capsys.readouterr().out)['proposed_sources']==1
    # Register the proposed plan explicitly; the identical snapshot must now be skipped.
    updated=json.loads(inventory.read_bytes())
    updated['sources'].append(proposal)
    inventory.write_text(json.dumps(updated))
    result=manager.plan_reader_pages(inventory,scan,owned_tmp/'second',
                    inventory_sha256=lv.cv.file_sha(inventory),scan_sha256=pin,max_pages=2)
    assert result['skipped_registered_snapshots']==1
    assert requests==['book-11','book-10']
    assert result['plans']==1 and calls==['chapter.mp3']


def test_ranked_planning_preserves_partial_failure(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    scan,pin=ranking_scan(owned_tmp,monkeypatch)
    def metadata(item,*,authorized):
        raise OSError('fixture unavailable')
    monkeypatch.setattr(lv,'fetch_metadata',metadata)
    output=owned_tmp/'plans'
    with pytest.raises(OSError,match='fixture unavailable'):
        manager.plan_reader_pages(inventory,scan,output,
                    inventory_sha256=lv.cv.file_sha(inventory),scan_sha256=pin,max_pages=1)
    assert (output/'ranking.json').is_file()
    assert not (output/'batch.json').exists()
    assert calls==[]
    with pytest.raises(ValueError,match='fresh canonical output'):
        manager.plan_reader_pages(inventory,scan,output,
                    inventory_sha256=lv.cv.file_sha(inventory),scan_sha256=pin,max_pages=1)


def test_ranked_plan_bounds_before_metadata(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    scan,pin=ranking_scan(owned_tmp,monkeypatch)
    monkeypatch.setattr(lv,'fetch_metadata',lambda *a,**kw:pytest.fail('Unexpected metadata'))
    output=owned_tmp/'plans'
    with pytest.raises(ValueError,match='1–4 pages'):
        manager.plan_reader_pages(inventory,scan,output,
                    inventory_sha256=lv.cv.file_sha(inventory),scan_sha256=pin,max_pages=5)
    assert not output.exists() and calls==[]


def registration_batch(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    scan,pin=ranking_scan(owned_tmp,monkeypatch)
    monkeypatch.setattr(lv,'fetch_metadata',ranked_metadata)
    batch=owned_tmp/'plans'
    inv_pin=lv.cv.file_sha(inventory)
    result=manager.plan_reader_pages(inventory,scan,batch,
                  inventory_sha256=inv_pin,scan_sha256=pin,max_pages=1)
    return batch,inv_pin,result['batch_sha256']


def test_register_reader_plans_and_validate_fresh_schedule(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    batch,inv_pin,batch_pin=registration_batch(configured,owned_tmp,monkeypatch)
    original_config=config.read_bytes()
    output=owned_tmp/'registration'
    result=manager.register_reader_plans(inventory,batch,output,
              inventory_sha256=inv_pin,batch_sha256=batch_pin,state=state,acknowledge=True)
    _,entries=manager.load(output/'inventory.json')
    assert len(entries)==2 and 'reader' in entries
    cfg=schedule.load(output/'acquisition-schedule.json',state)
    assert len(cfg['sources'])==1 and cfg['sources'][0]!='reader'
    assert schedule.read_status(state/schedule.FILENAME,cfg)['status']=='waiting'
    assert result['registered_sources']==1 and result['schedule_activated'] is False
    assert result['inventory_sha256']==cfg['inventory_sha256']
    assert not (state/schedule.FILENAME).exists() and config.read_bytes()==original_config
    assert lv.cv.file_sha(inventory)==inv_pin and calls==[]


def test_registration_requires_exact_batch_and_preserves_schedule_state(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    batch,inv_pin,batch_pin=registration_batch(configured,owned_tmp,monkeypatch)
    output=owned_tmp/'registration'
    kwargs={'inventory_sha256':inv_pin,'batch_sha256':batch_pin}
    with pytest.raises(PermissionError):
        manager.register_reader_plans(inventory,batch,output,state=state,**kwargs)
    with pytest.raises(ValueError,match='batch digest'):
        manager.register_reader_plans(inventory,batch,output,
                           inventory_sha256=inv_pin,batch_sha256='a'*64)
    status=state/schedule.FILENAME
    status.write_bytes(b'old reservation')
    with pytest.raises(ValueError,match='operator handoff'):
        manager.register_reader_plans(inventory,batch,output,state=state,acknowledge=True,**kwargs)
    assert not output.exists() and status.read_bytes()==b'old reservation'
    result=manager.register_reader_plans(inventory,batch,output,**kwargs)
    assert result['schedule_sha256'] is None and not (output/'acquisition-schedule.json').exists()
    assert calls==[]


def test_registration_rejects_mutated_generated_plan(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    batch,inv_pin,batch_pin=registration_batch(configured,owned_tmp,monkeypatch)
    doc=json.loads((batch/'batch.json').read_bytes())
    plan=batch/doc['plans'][0]['id']/'plan.json'
    plan.write_bytes(plan.read_bytes()+b' ')
    output=owned_tmp/'registration'
    with pytest.raises(ValueError,match='authorization differs'):
        manager.register_reader_plans(inventory,batch,output,
                       inventory_sha256=inv_pin,batch_sha256=batch_pin)
    assert not output.exists() and calls==[]


def successor_setup(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    finish_acquisition(configured)
    batch,inv_pin,batch_pin=registration_batch(configured,owned_tmp,monkeypatch)
    old_config_pin=lv.cv.file_sha(config)
    old_status=state/schedule.FILENAME
    old_pin=lv.cv.file_sha(old_status)
    output=owned_tmp/'registration'
    result=manager.register_reader_plans(inventory,batch,output,
             inventory_sha256=inv_pin,batch_sha256=batch_pin,state=state,acknowledge=True,
             previous_schedule=config,previous_sha256=old_config_pin,previous_status_sha256=old_pin)
    successor=output/'acquisition-schedule.json'
    assert result['schedule_sha256']==lv.cv.file_sha(successor)
    assert lv.cv.file_sha(old_status)==old_pin
    return successor,old_config_pin,old_pin


def test_schedule_succession_preserves_old_preparation(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    successor,old_config_pin,old_pin=successor_setup(configured,owned_tmp,monkeypatch)
    prepare,output=preparation_config(configured,owned_tmp)
    before=speech.load(prepare,state)['source_binding']
    previous=schedule.load(config,state)
    old_bytes=(state/schedule.FILENAME).read_bytes()
    result=schedule.succeed(state,config,successor,previous_sha256=old_config_pin,
                            status_sha256=old_pin,new_sha256=lv.cv.file_sha(successor))
    assert result['status']=='waiting' and result['daemon_started'] is False
    archived=schedule.completed_path(state,previous)
    assert archived.read_bytes()==old_bytes
    assert speech.load(prepare,state)['source_binding']==before
    current=schedule.load(successor,state)
    assert schedule.read_status(state/schedule.FILENAME,current)['completed']=={}
    assert not schedule.AcquisitionSchedule(state,config=config).tick()
    assert calls==['chapter.mp3']


def test_succession_requires_idle_daemon_and_exact_terminal_pins(configured,owned_tmp,monkeypatch):
    from gobshite.daemon import Lease
    state,root,inventory,config,calls=configured
    successor,old_config_pin,old_pin=successor_setup(configured,owned_tmp,monkeypatch)
    kwargs={'previous_sha256':old_config_pin,'status_sha256':old_pin,
            'new_sha256':lv.cv.file_sha(successor)}
    active=state/schedule.FILENAME
    old_bytes=active.read_bytes()
    with Lease(state/'daemon.lock'):
        with pytest.raises(RuntimeError,match='active daemon'):
            schedule.succeed(state,config,successor,**kwargs)
    with pytest.raises(ValueError,match='status digest'):
        schedule.succeed(state,config,successor,**{**kwargs,'status_sha256':'a'*64})
    assert active.read_bytes()==old_bytes
    assert not schedule.completed_path(state,schedule.load(config,state)).exists()


def test_succession_recovers_exact_archive_before_replacement(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    successor,old_config_pin,old_pin=successor_setup(configured,owned_tmp,monkeypatch)
    previous=schedule.load(config,state)
    archive=schedule.completed_path(state,previous)
    archive.write_bytes((state/schedule.FILENAME).read_bytes())
    result=schedule.succeed(state,config,successor,previous_sha256=old_config_pin,
                            status_sha256=old_pin,new_sha256=lv.cv.file_sha(successor))
    assert result['status']=='waiting'
    assert lv.cv.file_sha(archive)==old_pin
    assert calls==['chapter.mp3']


def test_live_successor_and_restart_with_original_configuration(configured,owned_tmp,monkeypatch):
    from gobshite.daemon import Lease
    state,root,inventory,config,calls=configured
    successor,old_config_pin,old_pin=successor_setup(configured,owned_tmp,monkeypatch)
    new_pin=lv.cv.file_sha(successor)
    old_bytes=(state/schedule.FILENAME).read_bytes()
    with Lease(state/'daemon.lock'):
        result=schedule.queue_successor(state,config,successor,previous_sha256=old_config_pin,
                                     status_sha256=old_pin,new_sha256=new_pin)
        assert result['status']=='queued'
        assert (state/schedule.FILENAME).read_bytes()==old_bytes
        runner=schedule.AcquisitionSchedule(state,config=config)
        assert runner.tick()
        assert runner.config==str(successor)
        assert schedule.completed_path(state,schedule.load(config,state)).read_bytes()==old_bytes
        assert schedule.read_status(state/schedule.FILENAME,schedule.load(successor,state))['status']=='waiting'
        # Restart from original environment config resolves the queued chain.
        restart=schedule.AcquisitionSchedule(state,config=config)
        assert restart.tick() and restart.config==str(successor)
        assert restart.expected_config_sha256==new_pin
        assert calls==['chapter.mp3']


def test_live_successor_no_clobber_and_mutated_config_blocks(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    successor,old_config_pin,old_pin=successor_setup(configured,owned_tmp,monkeypatch)
    kwargs={'previous_sha256':old_config_pin,'status_sha256':old_pin,
            'new_sha256':lv.cv.file_sha(successor)}
    schedule.queue_successor(state,config,successor,**kwargs)
    with pytest.raises(FileExistsError):
        schedule.queue_successor(state,config,successor,**kwargs)
    successor.write_bytes(successor.read_bytes()+b' ')
    runner=schedule.AcquisitionSchedule(state,config=config)
    assert not runner.tick()
    assert lv.cv.file_sha(state/schedule.FILENAME)==old_pin
    assert not schedule.completed_path(state,schedule.load(config,state)).exists()
    assert calls==['chapter.mp3']


def test_live_successor_recovers_archive_without_state_replacement(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    successor,old_config_pin,old_pin=successor_setup(configured,owned_tmp,monkeypatch)
    schedule.queue_successor(state,config,successor,previous_sha256=old_config_pin,
                             status_sha256=old_pin,new_sha256=lv.cv.file_sha(successor))
    archive=schedule.completed_path(state,schedule.load(config,state))
    archive.write_bytes((state/schedule.FILENAME).read_bytes())
    runner=schedule.AcquisitionSchedule(state,config=config)
    assert runner.tick() and runner.config==str(successor)
    assert lv.cv.file_sha(archive)==old_pin and calls==['chapter.mp3']


def discovery_configuration(configured,owned_tmp,monkeypatch):
    from gobshite import librivox_reader_discovery as catalogue
    from gobshite import librivox_discovery_schedule as recurring
    state,root,inventory,config,calls=configured
    finish_acquisition(configured)
    # Reuse fixture catalogue pages, but provide the live metadata-only fixture transport.
    scan,pin=ranking_scan(owned_tmp,monkeypatch)
    pages=[(scan/f'catalogue-{i:07d}.json').read_bytes() for i in range(2)]
    requests=[]
    def fetch(offset,limit):
        requests.append(offset)
        return pages[offset] if offset<len(pages) else b'{"books":[]}'
    monkeypatch.setattr(catalogue,'fetch',fetch)
    monkeypatch.setattr(lv,'fetch_metadata',ranked_metadata)
    output=owned_tmp/'discovery-output'
    output.mkdir()
    spec=owned_tmp/'discovery-config.json'
    spec.write_text(json.dumps({'schema':recurring.SCHEMA,'output_root':str(output),
        'acknowledge_metadata_requests':True,'start_offset':0,'page_limit':1,'scan_pages':2,
        'plan_pages':1,'candidate_count':1,'max_runs':3,'interval_seconds':900,'timeout_seconds':60}))
    runner=schedule.AcquisitionSchedule(state,config=config,discovery_config=spec)
    monkeypatch.setattr(runner.discovery,'execute',
        lambda cfg,acq,number,stopping:recurring.run_once(spec,state,acq,number))
    return recurring,spec,runner,requests


def test_recurring_discovery_waits_for_review_and_retains_cursor(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    recurring,spec,runner,requests=discovery_configuration(configured,owned_tmp,monkeypatch)
    original=(state/schedule.FILENAME).read_bytes()
    assert runner.tick()
    cfg=recurring.load(spec,state)
    status=recurring.read_status(state,cfg)
    assert status['status']=='awaiting-review' and status['next_offset']==2
    assert requests==[0,1] and calls==['chapter.mp3']
    batch=recurring.verify_batch(recurring.run_path(cfg,1),batch_sha256=status['batch_sha256'])
    assert len(batch['proposed_sources'])==1
    assert (state/schedule.FILENAME).read_bytes()==original
    assert schedule.read_successor(state,schedule.load(config,state)) is None
    runner.next_check=0
    assert not runner.tick()
    assert requests==[0,1]


def test_recurring_discovery_empty_scan_exhausts(configured,owned_tmp,monkeypatch):
    from gobshite import librivox_reader_discovery as catalogue
    state,root,inventory,config,calls=configured
    recurring,spec,runner,requests=discovery_configuration(configured,owned_tmp,monkeypatch)
    monkeypatch.setattr(catalogue,'fetch',lambda *a:b'{"books":[]}')
    assert runner.tick()
    status=recurring.read_status(state,recurring.load(spec,state))
    assert status['status']=='exhausted' and status['next_offset'] is None
    runner.next_check=0
    assert not runner.tick() and calls==['chapter.mp3']


def test_recurring_discovery_failure_is_not_replayed(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    recurring,spec,runner,requests=discovery_configuration(configured,owned_tmp,monkeypatch)
    def failure(*a,**kw):
        raise OSError('metadata unavailable')
    monkeypatch.setattr(lv,'fetch_metadata',failure)
    assert runner.tick()
    cfg=recurring.load(spec,state)
    status=recurring.read_status(state,cfg)
    assert status['status']=='blocked' and status['attempts']==1
    assert not (recurring.run_path(cfg,1)/'result.json').exists()
    runner.next_check=0
    assert not runner.tick() and requests==[0,1]


def test_retained_backlog_drains_empty_plans_without_refetch(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    recurring,spec,runner,requests=discovery_configuration(configured,owned_tmp,monkeypatch)
    checked=[]
    def empty(item,*,authorized):
        checked.append(item)
        return json.dumps({'metadata':{'identifier':item},'files':[]}).encode()
    monkeypatch.setattr(lv,'fetch_metadata',empty)
    now=10000
    monkeypatch.setattr(recurring.time,'time',lambda:now)
    assert runner.tick()
    cfg=recurring.load(spec,state)
    old=recurring.read_status(state,cfg)
    assert old['status']=='waiting' and old['next_offset']==2
    assert old['backlog']['scan_attempt']==1 and len(old['backlog']['remaining'])==1
    assert requests==[0,1] and checked==['book-11']
    # Reconstruct the worker as after a restart, and reuse the first scan.
    restart=schedule.AcquisitionSchedule(state,config=config,discovery_config=spec)
    monkeypatch.setattr(restart.discovery,'execute',
        lambda cfg,acq,number,stopping:recurring.run_once(spec,state,acq,number))
    now+=901
    assert restart.tick()
    new=recurring.read_status(state,cfg)
    assert new['status']=='waiting' and new['backlog'] is None and new['next_offset']==2
    assert requests==[0,1] and checked==['book-11','book-10']
    assert not (recurring.run_path(cfg,2)/'scan').exists()
    now+=901
    restart.next_check=0
    assert restart.tick()
    assert requests==[0,1,2]
    assert recurring.read_status(state,cfg)['status']=='exhausted'
    assert calls==['chapter.mp3']


def test_retained_backlog_waits_at_end_of_catalogue(configured,owned_tmp,monkeypatch):
    from gobshite import librivox_reader_discovery as catalogue
    state,root,inventory,config,calls=configured
    recurring,spec,runner,requests=discovery_configuration(configured,owned_tmp,monkeypatch)
    obj=json.loads(spec.read_bytes())
    obj['scan_pages']=3
    spec.write_text(json.dumps(obj))
    monkeypatch.setattr(lv,'fetch_metadata',lambda item,**kw:
                        json.dumps({'metadata':{'identifier':item},'files':[]}).encode())
    now=10000
    monkeypatch.setattr(recurring.time,'time',lambda:now)
    assert runner.tick()
    cfg=recurring.load(spec,state)
    status=recurring.read_status(state,cfg)
    assert status['status']=='waiting' and status['next_offset'] is None and status['backlog']
    assert requests==[0,1,2]
    now+=901
    runner.next_check=0
    assert runner.tick()
    assert recurring.read_status(state,cfg)['status']=='exhausted'
    assert requests==[0,1,2]


def test_mutated_backlog_snapshot_blocks_without_network(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    recurring,spec,runner,requests=discovery_configuration(configured,owned_tmp,monkeypatch)
    monkeypatch.setattr(lv,'fetch_metadata',lambda item,**kw:
                        json.dumps({'metadata':{'identifier':item},'files':[]}).encode())
    now=10000
    monkeypatch.setattr(recurring.time,'time',lambda:now)
    assert runner.tick()
    cfg=recurring.load(spec,state)
    path=recurring.run_path(cfg,1)/'scan'/'catalogue-0000000.json'
    path.write_bytes(path.read_bytes()+b' ')
    monkeypatch.setattr(lv,'fetch_metadata',lambda *a,**kw:pytest.fail('Unexpected metadata request'))
    now+=901
    runner.next_check=0
    assert runner.tick()
    assert recurring.read_status(state,cfg)['status']=='blocked'
    assert requests==[0,1]


def duplicate_metadata(item,*,authorized):
    # Distinct publisher names and locators, identical published byte evidence.
    name=next(iter(authorized[item]))
    payload=b'fixture original'
    return json.dumps({'metadata':{'identifier':item},'files':[{
        'name':name,'source':'original','size':str(len(payload)),
        'md5':hashlib.md5(payload,usedforsecurity=False).hexdigest(),
        'sha1':hashlib.sha1(payload,usedforsecurity=False).hexdigest()}]}).encode()


def test_registered_original_exclusion_across_catalogue_snapshots(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    scan,pin=ranking_scan(owned_tmp,monkeypatch)
    monkeypatch.setattr(lv,'fetch_metadata',duplicate_metadata)
    output=owned_tmp/'dedup-plans'
    result=manager.plan_reader_pages(inventory,scan,output,
        inventory_sha256=lv.cv.file_sha(inventory),scan_sha256=pin,max_pages=2)
    assert result['plans']==2 and result['proposed_sources']==0
    batch=json.loads((output/'batch.json').read_bytes())
    for row in batch['plans']:
        plan=reader.read_plan(output/row['id'])
        assert plan['schema']==reader.BACKFILL_PLAN
        assert plan['omitted']=={'duplicate-registered-original':1}
        assert plan['source_rows']==[] and plan['original_bytes']==0
    assert calls==[]  # Even unprovisioned registered originals are excluded.


def test_batch_excludes_original_planned_on_earlier_page(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    scan,pin=ranking_scan(owned_tmp,monkeypatch)
    def duplicate(item,*,authorized):
        name=next(iter(authorized[item]))
        payload=b'new identical recording'
        return json.dumps({'metadata':{'identifier':item},'files':[{
            'name':name,'source':'original','size':str(len(payload)),
            'md5':hashlib.md5(payload,usedforsecurity=False).hexdigest(),
            'sha1':hashlib.sha1(payload,usedforsecurity=False).hexdigest()}]}).encode()
    monkeypatch.setattr(lv,'fetch_metadata',duplicate)
    output=owned_tmp/'dedup-plans'
    inv_pin=lv.cv.file_sha(inventory)
    result=manager.plan_reader_pages(inventory,scan,output,
        inventory_sha256=inv_pin,scan_sha256=pin,max_pages=2)
    assert result['plans']==2 and result['proposed_sources']==1
    batch=json.loads((output/'batch.json').read_bytes())
    first,second=[reader.read_plan(output/row['id']) for row in batch['plans']]
    assert len(first['source_rows'])==1 and not second['source_rows']
    assert reader.original_key(first['source_rows'][0]) in second['excluded_originals']
    assert second['omitted']=={'duplicate-registered-original':1}
    registered=manager.register_reader_plans(inventory,output,owned_tmp/'registered',
        inventory_sha256=inv_pin,batch_sha256=result['batch_sha256'])
    assert registered['registered_sources']==1 and calls==[]


def test_registration_rechecks_exclusion_history(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    batch,inv_pin,batch_pin=registration_batch(configured,owned_tmp,monkeypatch)
    doc=json.loads((batch/'batch.json').read_bytes())
    row=doc['plans'][0]
    plan_path=batch/row['id']/'plan.json'
    plan=json.loads(plan_path.read_bytes())
    # A self-consistent but falsely empty exclusion set must not register.
    assert plan['excluded_originals']
    plan['excluded_originals']=[]
    plan_path.write_text(json.dumps(plan))
    row['plan_sha256']=lv.cv.file_sha(plan_path)
    doc['proposed_sources'][0]['plan_sha256']=row['plan_sha256']
    batch_path=batch/'batch.json'
    batch_path.write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='exclusion history differs'):
        manager.register_reader_plans(inventory,batch,owned_tmp/'registered',
              inventory_sha256=inv_pin,batch_sha256=lv.cv.file_sha(batch_path))
    assert calls==[]


def test_empty_discovery_batches_supply_negative_feedback(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    recurring,spec,runner,requests=discovery_configuration(configured,owned_tmp,monkeypatch)
    monkeypatch.setattr(lv,'fetch_metadata',lambda item,**kw:
                        json.dumps({'metadata':{'identifier':item},'files':[]}).encode())
    now=10000
    monkeypatch.setattr(recurring.time,'time',lambda:now)
    assert runner.tick()
    cfg=recurring.load(spec,state)
    first=recurring.read_status(state,cfg)
    assert first['status']=='waiting' and len(first['completed_batches'])==1
    history=recurring.completed_yield_sources(cfg,first)
    assert len(history)==1 and not reader.read_plan(history[0]['directory'])['source_rows']
    assert recurring.priority.planning_yield(history)=={'7315':{'checked':1,'accepted':0}}
    now+=901
    runner.next_check=0
    assert runner.tick()
    second=recurring.read_status(state,cfg)
    assert len(second['completed_batches'])==2
    report=json.loads((recurring.run_path(cfg,2)/'plans'/'ranking.json').read_bytes())
    assert report['planning_yield_counts']['7315']=={'checked':1,'accepted':0}
    assert report['planning_yield_counts']['2487']=={'checked':1,'accepted':1}
    assert requests==[0,1] and calls==['chapter.mp3']


def test_changed_completed_batch_blocks_new_discovery(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    recurring,spec,runner,requests=discovery_configuration(configured,owned_tmp,monkeypatch)
    monkeypatch.setattr(lv,'fetch_metadata',lambda item,**kw:
                        json.dumps({'metadata':{'identifier':item},'files':[]}).encode())
    now=10000
    monkeypatch.setattr(recurring.time,'time',lambda:now)
    assert runner.tick()
    cfg=recurring.load(spec,state)
    path=recurring.run_path(cfg,1)/'plans'/'batch.json'
    path.write_bytes(path.read_bytes()+b' ')
    now+=901
    runner.next_check=0
    assert runner.tick()
    status=recurring.read_status(state,cfg)
    assert status['status']=='blocked' and len(status['completed_batches'])==1
    assert requests==[0,1]


def test_unfinished_discovery_never_commits_feedback(configured,owned_tmp,monkeypatch):
    state,root,inventory,config,calls=configured
    recurring,spec,runner,requests=discovery_configuration(configured,owned_tmp,monkeypatch)
    def failure(*a,**kw):
        raise OSError('metadata unavailable')
    monkeypatch.setattr(lv,'fetch_metadata',failure)
    assert runner.tick()
    status=recurring.read_status(state,recurring.load(spec,state))
    assert status['status']=='blocked' and status['completed_batches']==[]


def test_committed_epoch_stable_across_attempts():
    assert speech.committed_epoch({'status':'waiting','finished_epoch':100})==100
    assert speech.committed_epoch({'status':'running','started_epoch':200})==200
    for status in ('waiting','running','blocked','complete'):
        assert speech.committed_epoch({'status':status,'last_completed_epoch':100,
                                      'started_epoch':200,'finished_epoch':300})==100
    with pytest.raises(ValueError,match='Invalid committed preparation time'):
        speech.committed_epoch({'status':'running','last_completed_epoch':float('nan')})


def test_committed_cohort_selection_is_model_specific_and_paged():
    from gobshite import librivox_committed_cohorts as archive
    rows=[{'directory':f'/cohort-{i}','source_plan_sha256':'a'*64,
           'results_sha256':'b'*64,'fingerprint':'c'*64 if i<33 else 'd'*64,
           'config_sha256':'e'*64,'committed_epoch':i} for i in range(34)]
    model,first=archive.select(rows)
    assert model=='d'*64 and [r['directory'] for r in first]==['/cohort-33']
    model,first=archive.select(rows,fingerprint='c'*64)
    assert model=='c'*64 and len(first)==32 and first[0]['directory']=='/cohort-32'
    _,second=archive.select(rows,fingerprint='c'*64,page=1)
    assert [r['directory'] for r in second]==['/cohort-0']
    assert not archive.select(rows,fingerprint='f'*64)[1]
    with pytest.raises(ValueError,match='Invalid historical cohort page'):
        archive.select(rows,page=32)


@pytest.mark.parametrize('terminal',[True,False])
def test_demo_only_discovery_waits_for_exact_completed_local_successor(configured,owned_tmp,monkeypatch,terminal):
    from gobshite import librivox_demonstration_acquisition as demo
    from gobshite import librivox_reader_discovery as catalogue
    state,root,inventory,config,calls=configured
    narrator,item,name=demo.FILES[0]
    fixed=owned_tmp/'fixed'
    fixed.mkdir()
    payload=name.encode()
    metadata={}
    for key in lv.WORKS:
        files=[{'name':name,'source':'original','size':str(len(payload)),
                'md5':hashlib.md5(payload,usedforsecurity=False).hexdigest(),
                'sha1':hashlib.sha1(payload,usedforsecurity=False).hexdigest()}] if key==item else []
        metadata[key]=json.dumps({'metadata':{'identifier':key},'files':files}).encode()
        lv.snapshot_path(fixed,key).write_bytes(metadata[key])
    fixed_plan=lv.discover(metadata)
    (fixed/'discovery.json').write_text(json.dumps(fixed_plan))
    (fixed/'acquisition.json').write_text(json.dumps({'schema':lv.SCHEMA,
        'discovery_sha256':lv.cv.file_sha(fixed/'discovery.json'),
        'rows':[{**row,'actual_sha256':hashlib.sha256(payload).hexdigest()}
                for row in fixed_plan['source_rows']],'training_eligible':False}))
    (fixed/name).write_bytes(payload)
    inv=json.loads(inventory.read_bytes())
    inv['sources'].append({'id':'fixed','kind':'librivox-source','directory':str(fixed)})
    inventory.write_text(json.dumps(inv))
    cfg_obj=json.loads(config.read_bytes())
    cfg_obj['inventory_sha256']=lv.cv.file_sha(inventory)
    config.write_text(json.dumps(cfg_obj))
    recurring,spec,runner,_=discovery_configuration(configured,owned_tmp,monkeypatch)
    if not terminal:
        settings=json.loads(spec.read_bytes())
        settings['scan_pages']=1
        spec.write_text(json.dumps(settings))
    now=10000
    monkeypatch.setattr(recurring.time,'time',lambda:now)
    expected_requests=[0,1] if terminal else [0]
    page=json.dumps({'books':[{'id':'20','language':'English',
        'url_librivox':lv.WORKS[item][0],'url_iarchive':'https://archive.org/details/'+item,
        'sections':[{'id':'20','language':'English','file_name':name,
                     'readers':[{'reader_id':narrator}]}]}]}).encode()
    requests=[]
    def fetch(offset,limit):
        requests.append(offset)
        return page if offset==0 else b'{"books":[]}'
    monkeypatch.setattr(catalogue,'fetch',fetch)
    monkeypatch.setattr(lv,'fetch_metadata',lambda *a,**kw:pytest.fail('Unexpected metadata request'))
    monkeypatch.setattr(lv,'fetch_original',lambda *a,**kw:pytest.fail('Unexpected audio download'))
    assert runner.tick()
    cfg=recurring.load(spec,state)
    status=recurring.read_status(state,cfg)
    assert status['status']=='awaiting-review' and status['next_offset']==(None if terminal else 1)
    run=recurring.run_path(cfg,1)
    batch=recurring.verify_batch(run,batch_sha256=status['batch_sha256'])
    assert batch['proposed_sources']==[]
    pin=status['demonstration_proposals_sha256']
    assert pin==status['completed_batches'][0]['demonstration_proposals_sha256']
    doc=recurring.verify_demo_proposals(run,batch,pin)
    ident=doc['proposals'][0]['id']
    assert len(doc['proposals'])==1 and calls==['chapter.mp3']
    assert not recurring.DiscoverySchedule(state,config=spec).tick(config,schedule.load(config,state))
    assert requests==expected_requests
    old_config=lv.cv.file_sha(config)
    old_status=lv.cv.file_sha(state/schedule.FILENAME)
    dest=owned_tmp/'demo-registration'
    manager.register_reader_plans(inventory,run/'plans',dest,
        inventory_sha256=lv.cv.file_sha(inventory),batch_sha256=status['batch_sha256'],
        demonstration_proposals_sha256=pin,state=state,acknowledge=True,
        previous_schedule=config,previous_sha256=old_config,previous_status_sha256=old_status)
    successor=dest/'acquisition-schedule.json'
    current=schedule.load(successor,state)
    with pytest.raises(ValueError,match='Awaiting reviewed'):
        recurring.require_reviewed_sources(run,batch,pin,current['entries'],{})
    wrong={**current['entries'],ident:{**current['entries'][ident],'fixed_receipt_sha256':'0'*64}}
    with pytest.raises(ValueError,match='Awaiting reviewed'):
        recurring.require_reviewed_sources(run,batch,pin,wrong,{ident:'a'*64})
    schedule.succeed(state,config,successor,previous_sha256=old_config,
        status_sha256=old_status,new_sha256=lv.cv.file_sha(successor))
    worker=schedule.AcquisitionSchedule(state,config=successor)
    monkeypatch.setattr(worker,'execute',lambda cfg,ident,stopping:
                        manager.acquire(cfg['entries'][ident],acknowledge=True))
    assert worker.tick()
    assert schedule.read_status(state/schedule.FILENAME,current)['status']=='complete'
    proposal_path=run/'demonstration-plans'/'proposals.json'
    original=proposal_path.read_bytes()
    proposal_path.write_bytes(original+b' ')
    gate=recurring.DiscoverySchedule(state,config=spec)
    assert not gate.tick(successor,current)
    assert recurring.read_status(state,cfg)['status']=='awaiting-review'
    proposal_path.write_bytes(original)
    assert not gate.tick(successor,current)
    released=recurring.read_status(state,cfg)
    assert released['status']==('exhausted' if terminal else 'waiting')
    assert released['attempts']==1 and released['next_offset']==status['next_offset']
    assert released['next_due_epoch']==status['next_due_epoch']
    assert released['completed_batches']==status['completed_batches']
    # Restart before the interval elapses; neither a fresh catalogue request
    # nor an accidental second review gate should occur.
    assert not recurring.DiscoverySchedule(state,config=spec).tick(successor,current)
    assert recurring.read_status(state,cfg)==released
    assert requests==expected_requests and calls==['chapter.mp3']


def test_recurring_combined_reader_policy_includes_new_and_legacy_pages(configured,owned_tmp,monkeypatch):
    from gobshite import librivox_reader_discovery as catalogue
    from gobshite import librivox_reader_priority as priority
    state,root,inventory,config,calls=configured
    recurring,spec,runner,_=discovery_configuration(configured,owned_tmp,monkeypatch)
    settings=json.loads(spec.read_bytes())
    settings.update({'plan_pages':2,'candidate_count':2})
    spec.write_text(json.dumps(settings))
    def page(ident,readers):
        return json.dumps({'books':[{'id':str(ident),'language':'English',
            'url_librivox':f'https://librivox.org/book-{ident}/',
            'url_iarchive':f'https://archive.org/details/book-{ident}',
            'sections':[{'id':str(ident*10+i),'language':'English',
                         'file_name':f'chapter-{ident}-{i}.mp3',
                         'readers':[{'reader_id':rid}]} for i,rid in enumerate(readers)]}]}).encode()
    pages=[page(20,['2623']),page(21,['2487','2198'])]
    requests=[]
    def fetch(offset,limit):
        requests.append(offset)
        return pages[offset]
    monkeypatch.setattr(catalogue,'fetch',fetch)
    metadata_calls=[]
    def metadata(item,*,authorized):
        metadata_calls.append(item)
        return json.dumps({'metadata':{'identifier':item},'files':[
            {'name':name,'source':'original','size':str(len(name.encode())),
             'md5':hashlib.md5(name.encode(),usedforsecurity=False).hexdigest(),
             'sha1':hashlib.sha1(name.encode(),usedforsecurity=False).hexdigest()}
             for name in sorted(authorized[item])]}).encode()
    monkeypatch.setattr(lv,'fetch_metadata',metadata)
    monkeypatch.setattr(lv,'fetch_original',lambda *a,**kw:pytest.fail('Unexpected audio acquisition'))
    assert runner.tick()
    cfg=recurring.load(spec,state)
    status=recurring.read_status(state,cfg)
    assert status['status']=='awaiting-review'
    run=recurring.run_path(cfg,1)
    ranking=json.loads((run/'plans'/'ranking.json').read_bytes())
    assert ranking['schema']==priority.REVISIT_SCHEMA
    assert ranking['candidate_reader_counts']=={'2487':1,'2198':1,'2623':1}
    assert ranking['regional_lead_weights']['south-east']>=1
    batch=recurring.verify_batch(run,batch_sha256=status['batch_sha256'])
    assert len(batch['proposed_sources'])==2
    assert len(metadata_calls)==2 and requests==[0,1] and calls==['chapter.mp3']
    plans=[manager.reader_plan(entry) for entry in batch['proposed_sources']]
    assert all(plan['schema']==reader.COMBINED_PLAN for plan in plans)
    assert {row['reader_id'] for plan in plans for row in plan['source_rows']}=={'2487','2198','2623'}
    assert sum(len(plan['source_rows']) for plan in plans)==3
    assert all(not row['accent_confirmed'] and not row['training_eligible']
               for plan in plans for row in plan['source_rows'])
    history=recurring.completed_yield_sources(cfg,status)
    assert priority.planning_yield(history)=={
        '2487':{'checked':1,'accepted':1},'2198':{'checked':1,'accepted':1},
        '2623':{'checked':1,'accepted':1}}
    legacy,_=priority.replay(run/'scan',scan_sha256=batch['scan_sha256'],count=2)
    assert len(legacy)==1 and legacy[0]['reader_candidate_counts']=={'2487':1}
    report=manager.register_reader_plans(inventory,run/'plans',owned_tmp/'combined-registration',
        inventory_sha256=lv.cv.file_sha(inventory),batch_sha256=status['batch_sha256'])
    assert report['registered_sources']==2 and report['schedule_activated'] is False


def test_combined_revisit_recovers_new_lead_on_registered_legacy_page(configured,owned_tmp,monkeypatch,capsys):
    from gobshite import librivox_reader_discovery as catalogue
    from gobshite import librivox_reader_priority as priority
    state,root,inventory,config,calls=configured
    raw=json.dumps({'books':[{'id':'20','language':'English',
        'url_librivox':'https://librivox.org/book-20/',
        'url_iarchive':'https://archive.org/details/book-20',
        'sections':[{'id':str(i),'language':'English','file_name':name,
                     'readers':[{'reader_id':rid}]}
                    for i,name,rid in [(20,'legacy.mp3','2487'),(21,'new.mp3','2623')]]}]}).encode()
    scan=owned_tmp/'revisit-scan'
    monkeypatch.setattr(catalogue,'fetch',lambda offset,limit:raw)
    catalogue.scan(scan,offset=0,limit=2,pages=1)
    scan_pin=lv.cv.file_sha(scan/'scan.json')
    monkeypatch.setattr(catalogue,'fetch',lambda *a:pytest.fail('Unexpected catalogue request'))
    requests=[]
    def metadata(item,*,authorized):
        requests.append((item,sorted(authorized[item])))
        return json.dumps({'metadata':{'identifier':item},'files':[
            {'name':name,'source':'original','size':str(len(name.encode())),
             'md5':hashlib.md5(name.encode(),usedforsecurity=False).hexdigest(),
             'sha1':hashlib.sha1(name.encode(),usedforsecurity=False).hexdigest()}
             for name in sorted(authorized[item])]}).encode()
    monkeypatch.setattr(lv,'fetch_metadata',metadata)
    monkeypatch.setattr(lv,'fetch_original',lambda *a,**kw:pytest.fail('Unexpected audio acquisition'))
    inv_pin=lv.cv.file_sha(inventory)
    first=owned_tmp/'legacy-plans'
    old=manager.plan_reader_pages(inventory,scan,first,inventory_sha256=inv_pin,
                                  scan_sha256=scan_pin,count=2,max_pages=1)
    old_batch=json.loads((first/'batch.json').read_bytes())
    old_entry=old_batch['proposed_sources'][0]
    assert old_entry['id']==priority.source_id(scan_pin,0,priority.SCHEMA)
    old_plan=manager.reader_plan(old_entry)
    assert {row['reader_id'] for row in old_plan['source_rows']}=={'2487'}
    reg=owned_tmp/'legacy-registration'
    manager.register_reader_plans(inventory,first,reg,inventory_sha256=inv_pin,
                                  batch_sha256=old['batch_sha256'])
    previous=reg/'inventory.json'
    previous_pin=lv.cv.file_sha(previous)
    # Old behavior still skips an already covered page.
    legacy_repeat=manager.plan_reader_pages(previous,scan,owned_tmp/'legacy-repeat',
        inventory_sha256=previous_pin,scan_sha256=scan_pin,count=2,max_pages=1)
    assert legacy_repeat['plans']==0 and len(requests)==1
    # The CLI can revisit that exact retained page without a catalogue fetch.
    output=owned_tmp/'revisited'
    capsys.readouterr()
    manager.main(['plan-reader-pages',str(previous),str(scan),str(output),
                  '--inventory-sha256',previous_pin,'--scan-sha256',scan_pin,
                  '--count','2','--max-pages','1','--combined'])
    result=json.loads(capsys.readouterr().out)
    batch=json.loads((output/'batch.json').read_bytes())
    entry=batch['proposed_sources'][0]
    assert entry['id']==priority.source_id(scan_pin,0,priority.REVISIT_SCHEMA)
    assert entry['id']!=old_entry['id']
    plan=manager.reader_plan(entry)
    assert plan['schema']==reader.COMBINED_PLAN
    assert {row['reader_id'] for row in plan['source_rows']}=={'2623'}
    assert plan['omitted']=={'duplicate-registered-original':1}
    assert requests==[('book-20',['legacy.mp3']),('book-20',['legacy.mp3','new.mp3'])]
    registered=owned_tmp/'combined-registration'
    manager.register_reader_plans(previous,output,registered,inventory_sha256=previous_pin,
                                  batch_sha256=result['batch_sha256'])
    final=registered/'inventory.json'
    repeat=manager.plan_reader_pages(final,scan,owned_tmp/'combined-repeat',
        inventory_sha256=lv.cv.file_sha(final),scan_sha256=scan_pin,count=2,max_pages=1,combined=True)
    assert repeat['plans']==0 and repeat['skipped_registered_snapshots']==1
    assert len(requests)==2 and calls==[]
    assert manager.reader_plan(old_entry)==old_plan


@pytest.mark.parametrize('cursor,eligible',[(None,True),(7,False)])
def test_automatic_revisit_of_legacy_scan_preserves_live_cursor(configured,owned_tmp,monkeypatch,cursor,eligible):
    from gobshite import librivox_reader_discovery as catalogue
    state,root,inventory,config,calls=configured
    recurring,spec,runner,_=discovery_configuration(configured,owned_tmp,monkeypatch)
    cfg=recurring.load(spec,state)
    old_run=recurring.run_path(cfg,1)
    old_run.mkdir()
    page=json.dumps({'books':[{'id':'40','language':'English',
        'url_librivox':'https://librivox.org/book-40/',
        'url_iarchive':'https://archive.org/details/book-40',
        'sections':[{'id':'40','language':'English','file_name':'new-welsh.mp3',
                     'readers':[{'reader_id':'2623'}]}]}]}).encode()
    monkeypatch.setattr(catalogue,'fetch',lambda offset,limit:page if offset==0 else b'{"books":[]}')
    catalogue.scan(old_run/'scan',offset=0,limit=1,pages=2)
    scan_pin=lv.cv.file_sha(old_run/'scan'/'scan.json')
    monkeypatch.setattr(lv,'fetch_metadata',lambda *a,**kw:pytest.fail('Unexpected legacy metadata request'))
    old_batch=manager.plan_reader_pages(inventory,old_run/'scan',old_run/'plans',
        inventory_sha256=lv.cv.file_sha(inventory),scan_sha256=scan_pin,count=1,max_pages=1)
    assert old_batch['plans']==0
    current=schedule.load(config,state)
    historical={**recurring.initial(cfg),'attempts':1,'next_offset':cursor,
                'status':'exhausted' if cursor is None else 'waiting',
                'acquisition_config_sha256':current['config_sha256'],
                'acquisition_status_sha256':lv.cv.file_sha(state/schedule.FILENAME),
                'batch_sha256':old_batch['batch_sha256'],
                'completed_batches':[{'attempt':1,'batch_sha256':old_batch['batch_sha256']}]}
    (state/recurring.FILENAME).write_text(json.dumps(historical))
    requests=[]
    def fetch(offset,limit):
        requests.append(offset)
        return b'{"books":[]}'
    monkeypatch.setattr(catalogue,'fetch',fetch)
    metadata_calls=[]
    def metadata(item,*,authorized):
        metadata_calls.append(item)
        return ranked_metadata(item,authorized=authorized) if eligible else json.dumps(
            {'metadata':{'identifier':item},'files':[]}).encode()
    monkeypatch.setattr(lv,'fetch_metadata',metadata)
    monkeypatch.setattr(lv,'fetch_original',lambda *a,**kw:pytest.fail('Unexpected audio acquisition'))
    now=10000
    monkeypatch.setattr(recurring.time,'time',lambda:now)
    gate=runner.discovery
    assert gate.tick(config,current)
    result=recurring.read_status(state,cfg)
    assert result['attempts']==2 and result['next_offset']==cursor and result['backlog'] is None
    assert result['status']==('awaiting-review' if eligible else 'waiting')
    run=recurring.run_path(cfg,2)
    assert not (run/'scan').exists()
    receipt=json.loads((run/'result.json').read_bytes())
    assert receipt['scan_attempt']==1 and receipt['scan_sha256']==scan_pin
    assert receipt['next_offset']==cursor
    assert requests==[] and metadata_calls==['book-40'] and calls==['chapter.mp3']
    batch=recurring.verify_batch(run,batch_sha256=result['batch_sha256'])
    assert len(batch['plans'])==1
    plan=manager.reader_plan({'directory':run/'plans'/batch['plans'][0]['id'],
                             'plan_sha256':batch['plans'][0]['plan_sha256']})
    assert plan['schema']==reader.COMBINED_PLAN
    assert len(plan['source_rows'])==int(eligible)
    assert recurring.historical_revisit(cfg,result,current['entries']) is None
    if eligible:
        assert not gate.tick(config,current)
        assert requests==[]
    else:
        now+=901
        assert gate.tick(config,current)
        assert requests==[7] and metadata_calls==['book-40']
        assert recurring.read_status(state,cfg)['status']=='exhausted'
