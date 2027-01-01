"""Synthetic scheduler exercise using the existing local acquisition/ASR fixtures."""
import json
import sys
from types import SimpleNamespace

import pytest

from gobshite import youtube_audio as audio
from gobshite import youtube_stemlab as bridge
from gobshite import youtube_collection as collection
from test_youtube_street_interviews import approved, fake_tools, fake_auditor
from test_youtube_stemlab import example


@pytest.fixture
def scheduled(approved,tmp_path,monkeypatch):
    plan,p=approved
    state=tmp_path/'workspace'/'.gobshite';state.mkdir(parents=True)
    model=tmp_path/'model';model.mkdir()
    seg=tmp_path/'seg.onnx';seg.write_bytes(b'fixture')
    emb=tmp_path/'emb.onnx';emb.write_bytes(b'fixture')
    scratch=tmp_path/'scratch';scratch.mkdir()
    cfg={'schema':bridge.CONFIG,'device':'cpu',
         'asr':{'model':str(model),'expected_fingerprint':'c'*64},
         'diarizer':{'segmentation':str(seg),'embedding':str(emb),
                     'segmentation_sha256':'d'*64,'embedding_sha256':'e'*64,'runtime_version':'fixture'}}
    config=tmp_path/'config.json'
    config.write_text(json.dumps(cfg),encoding='utf-8')
    inventory={'schema':collection.SCHEMA,'scratch':str(scratch),
               'max_storage_bytes':2*1024**3,'min_free_bytes':256*1024**2,'interval_seconds':60,
               'videos':[{'video_id':p['video_id'],'plan':str(plan),'plan_sha256':audio.digest(p),
                          'config':str(config),'config_sha256':audio.digest(cfg)}]}
    path=tmp_path/'collection.json';path.write_text(json.dumps(inventory),encoding='utf-8')
    monkeypatch.setattr(collection.shutil,'disk_usage',lambda p:SimpleNamespace(free=10*1024**3))
    calls=[]
    def acquire(*args,**kw):
        calls.append('acquire')
        return audio.acquire(*args,**kw,runner=fake_tools(p,[]),resolve_tool=lambda n:sys.executable,auditor=fake_auditor)
    def analyse(*args,**kw):
        calls.append('analyse')
        assert kw['limit']==1
        return bridge.analyse(*args,**kw,factory=lambda cfg:{},observer=lambda block,**kw:example(block))
    def restart():
        return collection.YouTubeCollection(state,config=path)
    def tick(worker,**kw):
        worker.next_check=0
        return worker.tick(lambda:calls.append('release'),acquire=acquire,analyse=analyse,**kw)
    return restart,tick,calls,path,inventory


def test_restart_resumes_without_duplicate_download(scheduled):
    restart,tick,calls,_,_=scheduled
    worker=restart()
    assert tick(worker)
    directory=worker.root/'abcdefghijk'
    status=audio.load_json(directory/'status.json')
    assert status['state']=='acquired' and status['next_block']==0
    assert calls==['release','acquire']
    assert tick(restart())
    status=audio.load_json(directory/'status.json')
    assert status['state']=='complete' and status['next_block']==1
    assert calls==['release','acquire','release','analyse']
    exposure=collection.verify_progress(directory,status)
    receipt=audio.load_json(directory/'acquisition/receipt.json')
    assert exposure==dict(video_id=status['video_id'],channel_id=receipt['video']['channel_id'],
        receipt_sha256=status['receipt_sha256'],rate=receipt['sample_rate'],analysed_frames=receipt['frames'])
    assert not tick(restart())
    assert calls==['release','acquire','release','analyse']


def test_uncertain_reservation_not_replayed(scheduled):
    restart,tick,calls,_,_=scheduled
    worker=restart()
    assert tick(worker)
    directory=worker.root/'abcdefghijk'
    status=audio.load_json(directory/'status.json')
    collection.save(directory/'status.json',{**status,'state':'running','operation':'analyse'})
    assert not tick(restart())
    assert calls==['release','acquire']


def test_storage_backpressure_preserves_existing_files(scheduled,monkeypatch):
    restart,tick,calls,_,_=scheduled
    worker=restart()
    assert tick(worker)
    directory=worker.root/'abcdefghijk'
    wav=directory/'acquisition/source.wav'
    original=audio.file_sha(wav)
    monkeypatch.setattr(collection.shutil,'disk_usage',lambda p:SimpleNamespace(free=1))
    assert not tick(restart())
    assert calls==['release','acquire']
    assert audio.file_sha(wav)==original


def test_tampered_committed_evidence_is_rejected(scheduled):
    restart,tick,calls,_,_=scheduled
    worker=restart()
    assert tick(worker)
    assert tick(restart())
    directory=worker.root/'abcdefghijk'
    status=audio.load_json(directory/'status.json')
    (directory/'analysis-000000/block-0.json').write_bytes(b'changed')
    with pytest.raises(ValueError,match='asset changed'):
        collection.verify_progress(directory,status)
    assert not tick(restart())
    assert calls==['release','acquire','release','analyse']


def test_duplicate_inventory_is_not_replayed(scheduled):
    restart,tick,calls,path,inventory=scheduled
    assert tick(restart())
    inventory['videos'].append(dict(inventory['videos'][0]))
    path.write_text(json.dumps(inventory),encoding='utf-8')
    assert not tick(restart())
    assert calls==['release','acquire']


def test_stop_before_reservation(scheduled):
    restart,tick,calls,_,_=scheduled
    worker=restart()
    assert not tick(worker,stopping=lambda:True)
    assert not worker.root.exists() and not calls


def test_changed_plan_binding_is_not_replayed(scheduled):
    restart,tick,calls,path,inventory=scheduled
    worker=restart()
    assert tick(worker)
    row=inventory['videos'][0]
    from pathlib import Path
    plan=Path(row['plan'])
    doc=audio.load_json(plan)
    doc['access_evidence_sha256']='f'*64
    plan.write_text(json.dumps(doc),encoding='utf-8')
    row['plan_sha256']=audio.digest(doc)
    path.write_text(json.dumps(inventory),encoding='utf-8')
    assert not tick(restart())
    assert calls==['release','acquire']


def test_efficiency_exposure_budget_and_core_clock(scheduled,monkeypatch):
    from gobshite import youtube_publisher_efficiency as efficiency
    restart,tick,_,_,inventory=scheduled
    worker=restart()
    assert tick(worker)
    assert tick(worker)
    rows=inventory['videos']
    exposures,status=efficiency.exposure_inventory(worker.root,rows)
    assert status['complete'] and len(exposures)==1
    assert exposures[0]['analysed_frames']>0
    monkeypatch.setattr(efficiency,'MAX_EVIDENCE_BYTES',1)
    exposures,status=efficiency.exposure_inventory(worker.root,rows)
    assert not exposures and not status['complete'] and status['budget_omitted_videos']==1
    directory=worker.root/'abcdefghijk'
    current=audio.load_json(directory/'status.json')
    path=directory/'analysis-000000/manifest.json'
    manifest=audio.load_json(path)
    manifest['blocks'][0]['core_frames'][1]-=1
    path.write_text(json.dumps(manifest),encoding='utf-8')
    current['batches'][0]['manifest_sha256']=audio.digest(manifest)
    collection.save(directory/'status.json',current)
    with pytest.raises(ValueError,match='core clock'):
        collection.verify_progress(directory,current)


def test_incremental_exposure_budget_reuses_verified_blocks(scheduled):
    from gobshite import youtube_publisher_efficiency as efficiency
    from gobshite import youtube_efficiency_exposure_cache as hashes
    restart,tick,_,_,inventory=scheduled
    worker=restart()
    assert tick(worker) and tick(worker)
    block=worker.root/'abcdefghijk'/'analysis-000000'/'block-0.json'
    first=hashes.Cache(worker.root,hashes.empty(),budget=0,now=100.)
    exposures,info=efficiency.exposure_inventory(worker.root,inventory['videos'],cache=first)
    assert not exposures and not info['complete'] and info['budget_omitted_videos']==1
    second=hashes.Cache(worker.root,first.report(),budget=block.stat().st_size,now=101.)
    exposures,info=efficiency.exposure_inventory(worker.root,inventory['videos'],cache=second)
    assert info['complete'] and len(exposures)==1 and info['new_block_hashes']==1
    third=hashes.Cache(worker.root,second.report(),budget=0,now=102.)
    cached,info=efficiency.exposure_inventory(worker.root,inventory['videos'],cache=third)
    assert cached==exposures and info['cached_block_checks']==1 and info['evidence_bytes_checked']==0
    block.write_bytes(b'changed')
    with pytest.raises(ValueError,match='asset changed'):
        efficiency.exposure_inventory(worker.root,inventory['videos'],
            cache=hashes.Cache(worker.root,third.report(),budget=128*1024**2,now=103.))
