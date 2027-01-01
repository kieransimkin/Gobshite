import json
import sqlite3
import pytest
from gobshite import panel_corpus_decision as final
from gobshite import panel_pending_corpus as panel
from gobshite import synthesis_corpus as corpus
from gobshite import synthesis_qualification as q
from test_panel_pending_corpus import registry


def values(decision='approved'):
    return dict(decision=decision,speaker='speaker-fixture',dialect='North West English',
                transcript='hello',checks={k:decision=='approved' for k in corpus.CHECKS},
                evidence='Synthetic private evidence reference for operator review')


@pytest.fixture
def ready(registry):
    registry[-1]['speaker']='speaker-fixture'
    return registry


def test_pending_status_read_only(ready):
    path,key,*_=ready
    before=path.read_bytes()
    assert final.status(path,key)==dict(schema=final.SCHEMA,clip_id=key,decision='pending',
        receipt=None,training_authorized=False,export_authorized=False)
    assert path.read_bytes()==before


def test_approval_exact_retry_and_receipt(ready):
    path,key,*_=ready
    submitted=values()
    result=final.decide(path,key,submitted)
    assert result['decision']=='approved'
    assert result['training_authorized'] is result['export_authorized'] is False
    assert final.status(path,key)['receipt']==result
    before=path.read_bytes()
    assert final.decide(path,key,submitted)==result
    assert path.read_bytes()==before
    assert panel.list_pending(path,None)['clip_ids']==[]
    with sqlite3.connect(path) as db:
        data=json.loads(db.execute('SELECT review FROM clips WHERE id=?',(key,)).fetchone()[0])
    assert data['evidence_sha256']==corpus.sha_bytes(submitted['evidence'].encode())
    assert result['review_sha256']==q.digest(data)
    assert result['request_sha256']==q.digest({'clip_id':key,'review':{k:v for k,v in data.items() if k!='reviewed_utc'}})
    assert data['corrected_text_has_verified_alignment'] is False
    assert submitted['evidence'] not in json.dumps(data)
    assert submitted['transcript'] not in json.dumps(result)
    for changed in [values('rejected'),{**submitted,'dialect':'changed'},{**submitted,'evidence':'A different private evidence reference'}]:
        with pytest.raises(ValueError,match='different inputs'):
            final.decide(path,key,changed)
    assert final.status(path,key)['receipt']==result


@pytest.mark.parametrize('change',[{'speaker':'other-speaker'},{'checks':{}},{'transcript':' '},
    {'evidence':'short'},{'dialect':''},{'extra':True}])
def test_invalid_decisions_leave_pending(ready,change):
    path,key,*_=ready
    with pytest.raises((ValueError,PermissionError)):
        final.decide(path,key,{**values(),**change})
    assert final.status(path,key)['decision']=='pending'


def test_incomplete_approval_checklist(ready):
    path,key,*_=ready
    submitted=values()
    submitted['checks']['privacy']=False
    with pytest.raises(PermissionError):
        final.decide(path,key,submitted)
    assert final.status(path,key)['decision']=='pending'


def test_revoked_grant_blocks_approval_but_not_rejection(ready,monkeypatch):
    path,key,*_=ready
    def revoked(*args): raise PermissionError('revoked')
    monkeypatch.setattr(corpus.Corpus,'_active',staticmethod(revoked))
    with pytest.raises(PermissionError):
        final.decide(path,key,values())
    result=final.decide(path,key,values('rejected'))
    assert result['decision']=='rejected'
    assert final.decide(path,key,values('rejected'))==result
    assert final.status(path,key)['receipt']==result


def test_pcm_tamper_blocks_approval(ready):
    path,key,*_=ready
    with sqlite3.connect(path) as db:
        db.execute("UPDATE clips SET pcm=x'0000'")
    with pytest.raises(ValueError):
        final.decide(path,key,values())
    assert final.status(path,key)['decision']=='pending'


def test_changed_grant_binding_blocks_approval(ready):
    path,key,_,_,grant=ready
    grant['group_sha256']='0'*64
    with pytest.raises(PermissionError):
        final.decide(path,key,values())


def test_recovery_after_rights_expire(ready,monkeypatch):
    path,key,*_=ready
    result=final.decide(path,key,values())
    def revoked(*args): raise PermissionError('revoked')
    monkeypatch.setattr(corpus.Corpus,'_active',staticmethod(revoked))
    assert final.status(path,key)['receipt']==result
    assert final.decide(path,key,values())==result
    with pytest.raises(PermissionError):
        panel.audio(path,key)


def test_extra_request_fields_and_missing_registry(ready,tmp_path):
    path,key,*_=ready
    with pytest.raises(ValueError):
        final.dispatch(path,{'operation':'corpus-review-status','clip_id':key,'path':'/private'})
    missing=tmp_path/'missing.sqlite'
    with pytest.raises(ValueError):
        final.decide(missing,key,values())
    assert not missing.exists()
