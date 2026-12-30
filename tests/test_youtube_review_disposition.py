"""Actual private SQLite journal regression tests; corpus operation is substituted."""
import sqlite3

import pytest
from gobshite import youtube_review_disposition as d

K,P,E,I,C=('a'*64,'b'*64,'c'*64,'d'*64,'e'*64)


def dismiss():
    return d.request('dismiss',E,reason='quality')


def stage():
    return d.request('stage',E,inputs_sha256=I)


def test_read_only(tmp_path):
    assert d.get(tmp_path,K,P) is None
    assert not list(tmp_path.iterdir())


def test_dismiss_idempotent(tmp_path):
    first=d.commit(tmp_path,K,P,dismiss(),lambda:[])
    assert first['outcome']=='dismissed' and not first['training_authorized']
    assert d.get(tmp_path,K,P)==first
    assert d.commit(tmp_path,K,P,dismiss(),lambda:pytest.fail('replayed'))==first
    with pytest.raises(ValueError):
        d.commit(tmp_path,K,P,stage(),lambda:[C])


def test_stage(tmp_path):
    first=d.commit(tmp_path,K,P,stage(),lambda:[C])
    assert first['corpus_ids']==[C] and first['outcome']=='staged'
    assert d.commit(tmp_path,K,P,stage(),lambda:pytest.fail('replayed'))==first
    with pytest.raises(ValueError):
        d.get(tmp_path,K,'f'*64)


def test_interrupted(tmp_path):
    def stop():
        raise InterruptedError()
    with pytest.raises(InterruptedError):
        d.commit(tmp_path,K,P,stage(),stop)
    assert d.get(tmp_path,K,P) is None
    with pytest.raises(ValueError,match='Unresolved'):
        d.commit(tmp_path,K,P,dismiss(),lambda:[])
    assert d.commit(tmp_path,K,P,stage(),lambda:[C])['outcome']=='staged'


def test_empty(tmp_path):
    with pytest.raises(ValueError,match='No qualified'):
        d.commit(tmp_path,K,P,stage(),lambda:[])
    assert d.commit(tmp_path,K,P,dismiss(),lambda:[])['outcome']=='dismissed'


def test_changed_record(tmp_path):
    d.commit(tmp_path,K,P,dismiss(),lambda:[])
    with sqlite3.connect(d.database(tmp_path)) as db:
        db.execute("UPDATE dispositions SET body='{}'")
    with pytest.raises(ValueError,match='changed'):
        d.get(tmp_path,K,P)


def test_symlink(tmp_path):
    other=tmp_path/'other'
    other.touch()
    try:
        (tmp_path/'review-dispositions.sqlite').symlink_to(other)
    except OSError:
        pytest.skip('Symlink creation unavailable')
    with pytest.raises(ValueError):
        d.get(tmp_path,K,P)


@pytest.mark.parametrize('action,reason,inputs',[
    ('dismiss',None,None),('dismiss','quality',I),('stage',None,None),
    ('stage','quality',I),('other',None,None)])
def test_bad_request(action,reason,inputs):
    with pytest.raises(ValueError):
        d.request(action,E,reason=reason,inputs_sha256=inputs)
