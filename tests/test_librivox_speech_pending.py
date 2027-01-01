"""Synthetic chapter acquisition, bounded screening and self-contained audit."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from gobshite import librivox_acquisition as lv
from gobshite import librivox_speech_pending as excerpt
from gobshite import licensed_acquisition as manager
from gobshite import licensed_collection_index as collection
from gobshite import pending_speech_inventory as inventory

FP='a'*64


@pytest.fixture
def source(owned_tmp,monkeypatch):
    root=owned_tmp/'source'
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
    lv.acquire(root,acknowledge=True)
    return root


def test_window_boundaries_and_short_fallback():
    raw=b'\0\0'*(64*excerpt.RATE)
    assert [start//excerpt.RATE for start,_ in excerpt.windows(raw)]==[8,24,40,56]
    assert all(len(block)==8*excerpt.RATE*2 for _,block in excerpt.windows(raw))
    assert excerpt.windows(b'\0\0'*(8*excerpt.RATE))[0][0]==0
    with pytest.raises(ValueError,match='shorter'):
        excerpt.windows(b'\0\0'*(7*excerpt.RATE))


def test_plan_excludes_prior_chapters_and_rejects_mutation(source):
    first=excerpt.plan(source,2)
    excluded=first['source_rows'][0]['actual_sha256']
    second=excerpt.plan(source,2,exclude=[excluded])
    assert excluded not in {r['actual_sha256'] for r in second['source_rows']}
    assert excerpt.validate_plan(source,first)==first['source_rows']
    first['source_rows'][0]['dialect_lead']='forged'
    with pytest.raises(ValueError,match='changed publisher'):
        excerpt.validate_plan(source,first)


def score(fraction):
    return {'backend':'stemlab.speech_events','frames':8*excerpt.RATE,'model_fingerprint':FP,
            'accent_confirmed':False,'training_eligible':False,'passes':fraction>=.8,
            'clean_fraction':fraction,'windows':1,'model_id':'fixture','stemlab_version':'fixture',
            'thresholds':{'speech_event_threshold':.5,'music_event_threshold':.25,'min_clean_fraction':.8}}


def test_rank_prefers_passing_then_clean_fraction_then_earliest():
    raw=b'\0\0'*(8*excerpt.RATE)
    candidates=[excerpt.candidate(i*excerpt.RATE,raw,score(f),FP)
                for i,f in [(8,.5),(24,.9),(40,.9),(56,.85)]]
    assert excerpt.best(candidates)['start_frame']==24*excerpt.RATE
    assert excerpt.best(candidates[:1])['score']['passes'] is False


def test_prepare_audit_and_register_without_source_root(source,owned_tmp,monkeypatch):
    manifest=owned_tmp/'plan.json'
    plan=excerpt.plan(source,2)
    manifest.write_text(json.dumps(plan))
    cohort=owned_tmp/'cohort'
    monkeypatch.setattr(excerpt.cv,'resolve',lambda _: 'fake-ffmpeg')
    ids={r['file']:i for i,r in enumerate(plan['source_rows'],1)}
    def decode(src,dest,fmt,seconds,tool):
        assert fmt=='mp3' and seconds==64
        # Distinct chapter PCM; second chapter has no passing candidate.
        n=ids[src.name]
        raw=b''.join(bytes([n*10+j,0])*(8*excerpt.RATE) for j in range(8))
        excerpt.write_wav(dest,raw)
    class Gate:
        fingerprint=FP
        def score(self,path):
            first=excerpt.pcm(path)[0]
            return score(.95 if first==13 else .6 if first<20 else .4)
    kw=dict(config=None,fingerprint=FP,gate_factory=lambda *a,**k:Gate(),decoder=decode)
    with pytest.raises(PermissionError):
        excerpt.prepare(source,manifest,cohort,**kw)
    receipt=excerpt.prepare(source,manifest,cohort,acknowledge=True,**kw)
    assert receipt['pending_review']==1 and receipt['held_acoustic']==1
    assert receipt['pending_seconds']==8
    assert receipt['rows'][0]['sample_start_ms']==24000
    assert receipt['rows'][1]['sample_start_ms']==8000
    source.rename(owned_tmp/'moved-source')
    assert excerpt.publisher.audit(cohort,'librivox',fingerprint=FP)==receipt
    ip={'schema':inventory.PLAN,'training_eligible':False,'cohorts':[{
        'kind':'librivox','directory':str(cohort),'fingerprint':FP,'results_sha256':receipt['results_sha256']}]}
    assert inventory.inventory(ip)['totals']['distinct_pending']==1
    state=owned_tmp/'state';state.mkdir()
    with collection.locked(state) as index:
        assert index.register(ip)['records']==2
        assert {r['source_sha256'] for r in receipt['rows']}<=index.exclusions()[0]
    results=cohort/'results.jsonl'
    rows=[json.loads(line) for line in results.read_text().splitlines()]
    rows[0]['sample_start_ms']=8000
    results.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    with pytest.raises(ValueError,match='timing differs'):
        excerpt.publisher.audit(cohort,'librivox',fingerprint=FP)


def test_manager_dispatch(source,owned_tmp,monkeypatch):
    inv=owned_tmp/'inventory.json'
    inv.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,
        'sources':[{'id':'lv','kind':'librivox-source','directory':str(source)}]}))
    _,entries=manager.load(inv)
    calls=[]
    monkeypatch.setattr(excerpt,'main',lambda args:calls.append(args))
    args=SimpleNamespace(output=owned_tmp/'plan.json',count=2,workspace=None)
    manager.dispatch_intake(entries['lv'],'plan',args,inv,entries)
    assert calls==[['plan',str(source),str(args.output),'--count','2']]
    args.output=source/'invalid.json'
    with pytest.raises(ValueError,match='outside inventory'):
        manager.dispatch_intake(entries['lv'],'plan',args,inv,entries)
