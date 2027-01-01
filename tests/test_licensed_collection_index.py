"""Offline tests for persistent private licensed collection history."""
import json

import pytest

from gobshite import licensed_collection_index as index


def entry(kind='common-voice',source='a',pcm='b',group='c',journal='d'):
    return {'kind':kind,'results_sha256':journal*64,
            'rows':[{'source':source*64,'pcm':pcm*64,
                     'group':group*64 if kind=='common-voice' else None}]}


def entries(*rows):
    return {index.cv.row_hash(row):row for row in rows}


def test_persistence_idempotence_and_group_namespace(owned_tmp):
    state=owned_tmp.resolve()
    first=entry()
    second=entry('librivox',source='e',pcm='f',journal='1')
    with index.locked(state) as db:
        initial=db.add(entries(first,second))
        assert initial['cohorts']==2 and initial['records']==2
        assert db.add(entries(first))==initial
    with index.locked(state) as restarted:
        assert restarted.exclusions()==({'a'*64,'e'*64},{'c'*64},{'b'*64,'f'*64})
    assert index.summary(index.read(state))==initial
    assert 'directory' not in (state/index.FILENAME).read_text()


def test_corrupt_or_unrelated_index_fails_closed(owned_tmp):
    path=owned_tmp/index.FILENAME
    doc={**index.empty(),'cohorts':entries(entry())}
    key=next(iter(doc['cohorts']))
    doc['cohorts'][key]['rows'][0]['source']='f'*64
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='digest differs'):
        index.read(owned_tmp)
    path.write_text('{}')
    with pytest.raises(ValueError,match='Invalid collection index'):
        index.read(owned_tmp)


def test_index_capacity_is_checked_before_new_work(owned_tmp,monkeypatch):
    monkeypatch.setattr(index,'MAX_COHORTS',1)
    with index.locked(owned_tmp) as db:
        db.require_room()
        db.add(entries(entry()))
        with pytest.raises(ValueError,match='capacity'):
            db.require_room()
        with pytest.raises(ValueError):
            db.add(entries(entry(source='e',journal='f')))
        assert len(index.read(owned_tmp)['cohorts'])==1


def test_index_detects_changed_document_before_write(owned_tmp):
    with index.locked(owned_tmp) as db:
        path=owned_tmp/index.FILENAME
        path.write_text(json.dumps({**index.empty(),'cohorts':entries(entry())}))
        with pytest.raises(ValueError,match='changed during transaction'):
            db.add(entries(entry(source='e',journal='f')))


def test_failed_audit_does_not_publish_partial_history(owned_tmp,monkeypatch):
    def audit(plan,*,on_record):
        on_record(None,{'speaker_group_sha256':'c'*64},
                  {'cohort':1,'kind':'common-voice','source':'a'*64,'pcm':'b'*64})
        raise ValueError('Second cohort failed')
    monkeypatch.setattr(index.inventory,'inventory',audit)
    with index.locked(owned_tmp) as db:
        with pytest.raises(ValueError,match='Second cohort'):
            db.register({'cohorts':[{'kind':'common-voice','results_sha256':'d'*64}]})
    assert not (owned_tmp/index.FILENAME).exists()


def test_complete_audit_registers_held_and_pending(owned_tmp,monkeypatch):
    def audit(plan,*,on_record):
        on_record(None,{'speaker_group_sha256':'c'*64},
                  {'cohort':1,'kind':'common-voice','source':'a'*64,'pcm':'b'*64,'passed':False})
        on_record(None,{'speaker_group_sha256':'9'*64},
                  {'cohort':2,'kind':'slr83','source':'e'*64,'pcm':'f'*64,'passed':True})
    monkeypatch.setattr(index.inventory,'inventory',audit)
    plan={'cohorts':[{'kind':'common-voice','results_sha256':'d'*64},
                     {'kind':'slr83','results_sha256':'1'*64}]}
    with index.locked(owned_tmp) as db:
        assert db.register(plan)['records']==2
        assert db.exclusions()==({'a'*64,'e'*64},{'c'*64},{'b'*64,'f'*64})


def test_missing_index_is_read_only(owned_tmp):
    state=owned_tmp/'missing'
    assert index.read(state)==index.empty()
    assert not state.exists()
