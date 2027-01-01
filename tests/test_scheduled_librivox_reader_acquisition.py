"""Offline integration of exact narrator plans with the acquisition worker."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from gobshite import librivox_acquisition as lv
from gobshite import librivox_reader_acquisition as reader
from gobshite import licensed_acquisition as manager
from gobshite import licensed_acquisition_schedule as schedule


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
