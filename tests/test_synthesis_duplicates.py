"""Exact evaluation-cohort and export contracts; synthetic detector responses."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from gobshite import synthesis_qualification as q
from gobshite import synthesis_duplicates as d
from gobshite.synthesis_audio import _write_wave
from gobshite.synthesis_corpus import sha_bytes
from test_synthesis_corpus import prepare, approve, export_args
from test_synthesis_qualification import outcomes, PIN, REVIEW


def fixture(tmp_path):
    corpus,b,obs,review,options=prepare(tmp_path)
    root=tmp_path/'eval'
    root.mkdir()
    rows=outcomes()
    cases=[]
    for index,row in enumerate(rows,1):
        raw=index.to_bytes(2,'little')+bytes(8000*3*2-2)
        name=f'{index}.wav'
        _write_wave(root/name,raw,8000,1)
        row['pcm_sha256']=sha_bytes(raw)
        cases.append({'audio':name,'pcm_sha256':row['pcm_sha256'],
                      'group_sha256':row['group_sha256'],'rate':8000,'channels':1})
    report=q.qualification(rows,pipeline_sha256=PIN,independence_evidence=REVIEW)
    options.update(qualification_report=report,qualification_sha256=q.digest(report))
    manifest={'schema':d.HELDOUT,'qualification_sha256':q.digest(report),'cases':cases}
    inventory=root/'manifest.json'
    inventory.write_text(json.dumps(manifest),encoding='utf-8')
    key=corpus.stage(b,obs,review,**options)[0]
    return corpus,key,inventory,manifest,options


def provider(monkeypatch,statuses=None):
    statuses=iter(statuses or [])
    monkeypatch.setattr(d,'_api',lambda:SimpleNamespace(
        fingerprint=lambda pcm,rate,channels:sha_bytes(pcm),
        compare=lambda a,b:{'status':next(statuses,'no-match-detected'),'agreement':.5}))


def run(corpus,key,inventory,options):
    return d.audit(corpus,[key],[],inventory,**export_args(options))


def test_full_heldout_coverage_and_screened_export(tmp_path,monkeypatch):
    corpus,key,inventory,_,options=fixture(tmp_path)
    provider(monkeypatch)
    audit=run(corpus,key,inventory,options)
    assert audit['heldout_cases']==180 and audit['comparisons']==180
    assert audit['counts']=={'suspected-reuse':0,'no-match-detected':180,'inconclusive':0}
    assert not audit['training_authorized'] and not audit['findings']
    approve(corpus,key)
    kw={**export_args(options),'reuse_audit':audit,'reuse_audit_sha256':q.digest(audit)}
    dest=tmp_path/'screened'
    result=corpus.export(dest,[key],**kw)
    manifest=json.loads((dest/'manifest.json').read_text())
    assert manifest['recording_reuse_screen']['audit_sha256']==q.digest(audit)
    assert manifest['recording_reuse_screen']['independence_verified'] is False
    assert corpus.revalidate(dest,expected_manifest_sha256=result['manifest_sha256'],**kw)['clips']==1
    with pytest.raises((ValueError,PermissionError)):
        corpus.revalidate(dest,expected_manifest_sha256=result['manifest_sha256'],**export_args(options))
    corpus.revoke(options['grant_id'])
    with pytest.raises(PermissionError,match='revoked'):
        corpus.revalidate(dest,expected_manifest_sha256=result['manifest_sha256'],**kw)


def test_reuse_veto_and_inconclusive_manual_review(tmp_path,monkeypatch):
    corpus,key,inventory,_,options=fixture(tmp_path)
    provider(monkeypatch,['suspected-reuse','inconclusive'])
    report=run(corpus,key,inventory,options)
    assert len(report['findings'])==2 and report['requires_human_review']
    approve(corpus,key)
    kw={**export_args(options),'reuse_audit':report,'reuse_audit_sha256':q.digest(report)}
    with pytest.raises(PermissionError,match='Suspected recording reuse'):
        corpus.export(tmp_path/'blocked',[key],**kw,inconclusive_review_evidence=REVIEW)
    provider(monkeypatch,['inconclusive'])
    report=run(corpus,key,inventory,options)
    kw.update(reuse_audit=report,reuse_audit_sha256=q.digest(report))
    with pytest.raises(ValueError,match='evidence'):
        corpus.export(tmp_path/'inconclusive',[key],**kw)
    dest=tmp_path/'reviewed'
    corpus.export(dest,[key],**kw,inconclusive_review_evidence=REVIEW)
    assert json.loads((dest/'manifest.json').read_text())['recording_reuse_screen']['inconclusive_review_evidence_sha256']


def test_missing_or_changed_eval_audio_fails_closed(tmp_path,monkeypatch):
    corpus,key,inventory,data,options=fixture(tmp_path)
    provider(monkeypatch)
    partial=deepcopy(data)
    partial['cases'].pop()
    inventory.write_text(json.dumps(partial),encoding='utf-8')
    with pytest.raises(ValueError,match='Incomplete'):
        run(corpus,key,inventory,options)
    inventory.write_text(json.dumps(data),encoding='utf-8')
    p=inventory.parent/data['cases'][0]['audio']
    raw=bytearray(p.read_bytes()); raw[-1]^=1; p.write_bytes(raw)
    with pytest.raises(ValueError,match='PCM changed'):
        run(corpus,key,inventory,options)


def test_audit_pins_and_cohort_binding(tmp_path,monkeypatch):
    corpus,key,inventory,_,options=fixture(tmp_path)
    provider(monkeypatch)
    report=run(corpus,key,inventory,options)
    kwargs=dict(expected_sha256=q.digest(report),ids=[key],**export_args(options))
    assert d.handoff(report,**kwargs)['comparisons']==180
    report['comparisons']-=1
    with pytest.raises(PermissionError,match='pin'):
        d.handoff(report,**kwargs)
    kwargs['expected_sha256']=q.digest(report)
    with pytest.raises(ValueError,match='Incomplete'):
        d.handoff(report,**kwargs)
    corpus.revoke(options['grant_id'])
    with pytest.raises(PermissionError,match='revoked'):
        run(corpus,key,inventory,options)


def test_explicit_reference_cohort_is_compared(tmp_path,monkeypatch):
    from datetime import datetime, timedelta, timezone
    from gobshite.synthesis_audio import Block
    from test_synthesis_qualification import fixture as evidence_fixture, RATE, h
    corpus,key,inventory,_,options=fixture(tmp_path)
    block=Block('second',RATE,1,0,0,8*RATE,b'\x01\x00'*(8*RATE))
    obs,review=evidence_fixture(block)
    grant=corpus.grant(source_pcm_sha256=block.pcm_sha256,group_sha256=h('second-group'),
                       speaker='second-speaker',capture_receipt_sha256=h('capture'),
                       retention_evidence=REVIEW,synthesis_evidence=REVIEW,
                       speaker_consent_evidence=REVIEW,
                       expires_utc=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat())
    second=corpus.stage(block,obs,review,**{**options,'grant_id':grant,'group_sha256':h('second-group')})[0]
    provider(monkeypatch,['suspected-reuse'])
    report=d.audit(corpus,[key],[second],inventory,**export_args(options))
    assert report['comparisons']==181 and report['references'][0]['id']==second
    assert report['findings'][0]['reference_kind']=='corpus'
    assert report['findings'][0]['reference_id']==second
    provider(monkeypatch)
    report=d.audit(corpus,[key,second],[],inventory,**export_args(options))
    assert report['comparisons']==361
