import copy
import sqlite3
import pytest
from gobshite import youtube_panel_stage as stage
from gobshite import youtube_review_disposition as disposition
from gobshite import youtube_review_bundle as bundles
from gobshite import youtube_audio as audio
from test_youtube_review_bundle import B, REVIEW, saved, guard

def decision(bundle,tmp_path):
    return dict(item=B['item_id'],prepared_pin=B['prepared_sha256'],action='stage',
        evidence_pin=B['observation_sha256'],review_bundle_sha256=audio.digest(bundle),
        stage_inputs=dict(corpus=str(tmp_path/'corpus.sqlite'),review=str(tmp_path/'review.json'),
            review_sha256=audio.digest(REVIEW),pipeline_sha256='e'*64,qualification=str(tmp_path/'q.json'),
            qualification_sha256='f'*64,group_sha256='1'*64,grant_id='2'*64))

def manifest(d): return dict(schema=stage.SCHEMA,decisions=[d])
def read_review(inputs): return REVIEW
def status(root,d): return stage.status(root,d,B,guard,read_review)

def test_manifest_strict_and_exact_selection(tmp_path,saved):
    d=decision(saved,tmp_path)
    doc=stage.validate_manifest(manifest(d))
    assert stage.select(doc,B['item_id'],B['prepared_sha256'],B['observation_sha256'])==d
    assert stage.select(doc,B['item_id'],'0'*64,B['observation_sha256']) is None
    assert stage.select(None,B['item_id'],B['prepared_sha256'],B['observation_sha256']) is None
    for bad in [{**doc,'extra':True},{**doc,'decisions':[d,d]},
                manifest({**d,'action':'dismiss'}),manifest({**d,'review_bundle_sha256':None}),
                manifest({**d,'stage_inputs':{**d['stage_inputs'],'review':'relative'}}),
                manifest({**d,'stage_inputs':{**d['stage_inputs'],'grant_id':'invalid'}})]:
        with pytest.raises(ValueError): stage.validate_manifest(bad)

def test_status_is_redacted_read_only(tmp_path,saved):
    d=decision(saved,tmp_path)
    result=status(tmp_path,d)
    assert result==dict(state='provisioned',decision_sha256=audio.digest(d),receipt=None,training_authorized=False)
    assert str(tmp_path) not in str(result)
    assert status(tmp_path,None)['state']=='not-provisioned'
    assert bundles.snapshot(tmp_path,B,guard)==saved
    assert status(tmp_path,{**d,'review_bundle_sha256':'0'*64})['state']=='drafts-changed'
    assert stage.status(tmp_path,d,B,guard,lambda _:dict(REVIEW,extra=True))['state']=='drafts-changed'

def test_submit_checks_pin_before_callback(tmp_path,saved):
    d=decision(saved,tmp_path)
    def forbidden(**kwargs): pytest.fail('Must not stage')
    for doc,pin in [(None,audio.digest(d)),(manifest(d),'0'*64)]:
        with pytest.raises(PermissionError):
            stage.submit(doc,B['item_id'],B['prepared_sha256'],B['observation_sha256'],pin,forbidden)

def test_reservation_retry_and_terminal_receipt(tmp_path,saved):
    d=decision(saved,tmp_path)
    def validate(db): bundles.verify_locked(db,B,d['review_bundle_sha256'],REVIEW)
    def interrupted(): raise InterruptedError()
    with pytest.raises(InterruptedError):
        disposition.commit(tmp_path,B['item_id'],B['prepared_sha256'],stage.request_for(d),interrupted,before_reserve=validate)
    assert status(tmp_path,d)['state']=='retry'
    altered=copy.deepcopy(d);altered['stage_inputs']['group_sha256']='3'*64
    assert status(tmp_path,altered)['state']=='reserved-other'
    def decide(**kwargs):
        assert kwargs==d
        return disposition.commit(tmp_path,B['item_id'],B['prepared_sha256'],stage.request_for(d),lambda:['4'*64],before_reserve=validate)
    result=stage.submit(manifest(d),B['item_id'],B['prepared_sha256'],B['observation_sha256'],audio.digest(d),decide)
    assert result['receipt']['corpus_ids']==['4'*64] and result['training_authorized'] is False
    assert status(tmp_path,d)['receipt']==result['receipt']
    assert status(tmp_path,altered)['state']=='disposed-other'
    assert stage.submit(manifest(d),B['item_id'],B['prepared_sha256'],B['observation_sha256'],audio.digest(d),decide)==result

def test_dismissal_receipt_never_returned_as_staging(tmp_path,saved):
    d=decision(saved,tmp_path)
    receipt=disposition.commit(tmp_path,B['item_id'],B['prepared_sha256'],
        disposition.request('dismiss',B['observation_sha256'],reason='quality'),lambda:[])
    assert status(tmp_path,d)['state']=='disposed-other'
    with pytest.raises(ValueError):
        stage.submit(manifest(d),B['item_id'],B['prepared_sha256'],B['observation_sha256'],audio.digest(d),lambda **kw:receipt)
