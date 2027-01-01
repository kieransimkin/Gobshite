"""Offline multi-source queue scheduling and reservation contracts."""
import json
from types import SimpleNamespace

import pytest

from gobshite import licensed_speech_queue as queue
from gobshite import licensed_speech_schedule as speech


def fixture(root):
    state=root/'workspace'/'.gobshite'
    state.mkdir(parents=True)
    model=root/'model';model.mkdir()
    gate=root/'gate.json';gate.write_text(json.dumps({'path':str(model)}))
    items=[]
    for ident in ('alpha','beta'):
        source=root/f'{ident}-source';source.mkdir()
        output=root/f'{ident}-output';output.mkdir()
        (source/'README.md').write_text('fixture')
        (source/'ss-corpus-en.tsv').write_text('fixture')
        config=root/f'{ident}.json'
        config.write_text(json.dumps({'schema':speech.SCHEMA,'source_root':str(source),
            'output_root':str(output),'speech_config':str(gate),
            'speech_config_sha256':speech.file_sha(gate),
            'readme_sha256':speech.file_sha(source/'README.md'),
            'metadata_sha256':speech.file_sha(source/'ss-corpus-en.tsv'),
            'model_fingerprint':'a'*64,'acknowledge_source_terms':True,
            'interval_seconds':900,'batch_limit':2,'max_batches':2,'timeout_seconds':60}))
        items.append({'id':ident,'config':str(config),'sha256':speech.file_sha(config)})
    path=root/'queue.json'
    doc={'schema':queue.SCHEMA,'schedules':items,'training_authorized':False}
    path.write_text(json.dumps(doc))
    return state,path,doc


def counts():
    return {'source_count':2,'pending_review':1,'held_acoustic':1,
            'pending_seconds':8.,'held_seconds':8.,'results_sha256':'b'*64,'plan_sha256':'c'*64}


def ample(monkeypatch):
    monkeypatch.setattr(speech.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))


def test_queue_pins_and_cross_schedule_writer_protection(owned_tmp):
    state,path,doc=fixture(owned_tmp)
    digest,entries=queue.inventory(path,state)
    assert list(entries)==['alpha','beta']
    from pathlib import Path
    beta=Path(doc['schedules'][1]['config'])
    original=json.loads(beta.read_text())
    alpha=json.loads(Path(doc['schedules'][0]['config']).read_text())
    beta.write_text(json.dumps({**original,'output_root':alpha['source_root']}))
    with pytest.raises(ValueError,match='Pinned queue evidence changed'):
        queue.inventory(path,state)
    doc['schedules'][1]['sha256']=speech.file_sha(beta)
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='Separate all queued output'):
        queue.inventory(path,state)


def test_round_robin_and_independent_reservations_survive_restart(owned_tmp,monkeypatch):
    state,path,_=fixture(owned_tmp)
    ample(monkeypatch)
    calls=[]
    def execute(self,cfg,n,stopping):
        assert json.loads(self.path.read_text())['status']=='running'
        assert self.path!=state/speech.FILENAME
        calls.append((self.queue[2],n))
        return counts()
    monkeypatch.setattr(speech.LicensedSpeechSchedule,'execute',execute)
    runner=queue.LicensedSpeechQueue(state,config=path)
    assert runner.tick(lambda:None)
    first=json.loads(runner.path.read_text())
    assert first['cursor']==1
    restarted=queue.LicensedSpeechQueue(state,config=path)
    assert restarted.tick(lambda:None)
    assert calls==[('alpha',0),('beta',0)]
    digest,entries=queue.inventory(path,state)
    for ident in entries:
        old=json.loads(queue.status_path(state,digest,ident).read_text())
        assert old['completed_batches']==1 and old['status']=='waiting'
    assert not (state/speech.FILENAME).exists()


def test_blocked_schedule_does_not_starve_other_sources(owned_tmp,monkeypatch):
    state,path,_=fixture(owned_tmp)
    ample(monkeypatch)
    calls=[]
    def execute(self,*args):
        calls.append(self.queue[2])
        if self.queue[2]=='alpha':
            raise OSError('synthetic batch failure')
        return counts()
    monkeypatch.setattr(speech.LicensedSpeechSchedule,'execute',execute)
    runner=queue.LicensedSpeechQueue(state,config=path)
    assert runner.tick(lambda:None)
    runner.next_check=0
    assert runner.tick(lambda:None)
    assert calls==['alpha','beta']
    old=json.loads(runner.path.read_text())
    assert [r['status'] for r in old['schedules']]==['blocked','waiting']


def test_deferred_plan_does_not_prevent_another_launch(owned_tmp,monkeypatch):
    state,path,_=fixture(owned_tmp)
    ample(monkeypatch)
    original=speech.load
    def load(config,state):
        if str(config).endswith('alpha.json'):
            raise speech.AwaitingAcquisition('fixture')
        return original(config,state)
    monkeypatch.setattr(speech,'load',load)
    monkeypatch.setattr(speech.LicensedSpeechSchedule,'execute',lambda *a:counts())
    runner=queue.LicensedSpeechQueue(state,config=path)
    assert runner.tick(lambda:None)
    digest,_=queue.inventory(path,state)
    assert not queue.status_path(state,digest,'alpha').exists()
    assert json.loads(queue.status_path(state,digest,'beta').read_text())['completed_batches']==1


def test_child_authorization_requires_exact_queue_identity(owned_tmp):
    state,path,_=fixture(owned_tmp)
    digest,entries=queue.inventory(path,state)
    entry=entries['alpha']
    context=(str(path),digest,'alpha')
    assert speech.queue_reservation(state,str(entry['config']),entry['sha256'],context)==queue.status_path(state,digest,'alpha')
    with pytest.raises(ValueError,match='authorization changed'):
        speech.queue_reservation(state,str(entry['config']),entry['sha256'],(str(path),digest,'beta'))
    path.write_text(path.read_text()+' ')
    with pytest.raises(ValueError,match='authorization changed'):
        speech.queue_reservation(state,str(entry['config']),entry['sha256'],context)


def test_queue_mutation_after_success_requires_operator_inspection(owned_tmp,monkeypatch):
    state,path,_=fixture(owned_tmp)
    ample(monkeypatch)
    monkeypatch.setattr(speech.LicensedSpeechSchedule,'execute',lambda *a:counts())
    runner=queue.LicensedSpeechQueue(state,config=path)
    assert runner.tick(lambda:None)
    old=runner.path.read_bytes()
    path.write_text(path.read_text()+' ')
    runner.next_check=0
    assert not runner.tick(lambda:pytest.fail('Changed queue launched'))
    assert runner.path.read_bytes()==old


def test_daemon_rejects_conflicting_single_and_queue_configuration(owned_tmp,monkeypatch):
    from gobshite.daemon import JobService
    from gobshite.workbench import ModelSettings
    monkeypatch.setenv(speech.ENV,'single')
    monkeypatch.setenv(queue.ENV,'queue')
    with pytest.raises(ValueError,match='Choose either the single licensed speech'):
        JobService(owned_tmp/'conflicting',ModelSettings())



def test_real_vctk_acquisition_wait_does_not_block_local_common_voice(owned_tmp,monkeypatch):
    from pathlib import Path
    from gobshite import licensed_acquisition_schedule as acquisition
    from gobshite import licensed_acquisition as manager
    state,path,doc=fixture(owned_tmp)
    inv=owned_tmp/'acquisition-inventory.json'
    inv.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,
        'sources':[{'id':'vctk-092','kind':'vctk','directory':str(owned_tmp/'download')}]}))
    acq=owned_tmp/'acquisition-schedule.json'
    acq.write_text(json.dumps({'schema':acquisition.SCHEMA,'inventory':str(inv),
        'inventory_sha256':speech.file_sha(inv),'sources':['vctk-092'],
        'acknowledge_source_terms':True,'interval_seconds':900,'timeout_seconds':3600}))
    alpha=Path(doc['schedules'][0]['config'])
    cfg=json.loads(alpha.read_text())
    for key in ('source_root','readme_sha256','metadata_sha256'):
        cfg.pop(key)
    cfg.update(kind='vctk',acquisition_config=str(acq),
               acquisition_config_sha256=speech.file_sha(acq),source_id='vctk-092')
    alpha.write_text(json.dumps(cfg))
    doc['schedules'][0]['sha256']=speech.file_sha(alpha)
    path.write_text(json.dumps(doc))
    digest,entries=queue.inventory(path,state)
    with pytest.raises(speech.AwaitingAcquisition):
        speech.load(alpha,state)
    ample(monkeypatch)
    monkeypatch.setattr(speech.LicensedSpeechSchedule,'execute',lambda *a:counts())
    runner=queue.LicensedSpeechQueue(state,config=path)
    assert runner.tick(lambda:None)
    assert not queue.status_path(state,digest,'alpha').exists()
    assert json.loads(queue.status_path(state,digest,'beta').read_text())['completed_batches']==1
