import sqlite3
import pytest
from gobshite import youtube_review_draft as d
from gobshite import youtube_review_disposition as disposition

I,P,O='a'*64,'b'*64,'c'*64
B=d.binding(I,P,O,48000,6480000)
EMPTY=[dict(text='',start='',end='')]
WORDS=[dict(text='Hello',start='0',end='1000'),dict(text='world',start='1000',end='48000')]
def guard(): pass

def test_read_does_not_create(tmp_path):
    assert d.load(tmp_path,B,guard) is None
    assert not list(tmp_path.iterdir())

def test_incomplete_persists(tmp_path):
    first=d.save(tmp_path,B,EMPTY,False,None,guard)
    assert d.load(tmp_path,B,guard)==first
    assert first['record']['revision']==1
    assert first['record']['training_authorized'] is False

def test_idempotence_and_conflict(tmp_path):
    first=d.save(tmp_path,B,EMPTY,False,None,guard)
    assert d.save(tmp_path,B,EMPTY,False,None,guard)==first
    second=d.save(tmp_path,B,WORDS,True,first['draft_sha256'],guard)
    assert second['record']['revision']==2
    assert d.save(tmp_path,B,WORDS,True,first['draft_sha256'],guard)==second
    with pytest.raises(ValueError,match='revision conflict'):
        d.save(tmp_path,B,EMPTY,False,first['draft_sha256'],guard)
    assert d.load(tmp_path,B,guard)==second

def test_bad_confirmation(tmp_path):
    for rows in [EMPTY,[dict(text='two words',start='0',end='5')],
                 [dict(text='a',start='0',end='10'),dict(text='b',start='9',end='20')],
                 [dict(text='a',start='0',end='48001')]]:
        with pytest.raises(ValueError):
            d.save(tmp_path,B,rows,True,None,guard)
    assert not list(tmp_path.iterdir())

def test_guard_rechecked(tmp_path):
    first=d.save(tmp_path,B,EMPTY,False,None,guard)
    def denied(): raise PermissionError('expired')
    with pytest.raises(PermissionError):
        d.load(tmp_path,B,denied)
    with pytest.raises(PermissionError):
        d.save(tmp_path,B,WORDS,True,first['draft_sha256'],denied)
    assert d.load(tmp_path,B,guard)==first

def test_terminal_disposition_blocks_draft(tmp_path):
    first=d.save(tmp_path,B,EMPTY,False,None,guard)
    disposition.commit(tmp_path,I,P,disposition.request('dismiss',O,reason='quality'),lambda:[])
    with pytest.raises(PermissionError):
        d.load(tmp_path,B,guard)
    with pytest.raises(PermissionError):
        d.save(tmp_path,B,WORDS,True,first['draft_sha256'],guard)

def test_unresolved_intent_blocks_draft(tmp_path):
    def stop(): raise InterruptedError()
    with pytest.raises(InterruptedError):
        disposition.commit(tmp_path,I,P,disposition.request('stage',O,inputs_sha256='d'*64),stop)
    with pytest.raises(PermissionError):
        d.save(tmp_path,B,WORDS,True,None,guard)

def test_changed_binding_and_hash(tmp_path):
    d.save(tmp_path,B,WORDS,True,None,guard)
    with pytest.raises(ValueError):
        d.load(tmp_path,{**B,'observation_sha256':'f'*64},guard)
    with sqlite3.connect(disposition.database(tmp_path)) as db:
        db.execute("UPDATE transcript_drafts SET sha256='changed'")
    with pytest.raises(ValueError):
        d.load(tmp_path,B,guard)

@pytest.mark.parametrize('rows',[[],[dict(text='a',start='-1',end='2')],
    [dict(text='a',start='1.0',end='2')],[dict(text='a',start='1',end='2',path='secret')],
    [dict(text='a'*121,start='',end='')],[dict(text='a',start=1,end='2')],
    [dict(text='a\x00b',start='',end='')],[dict(text='a',start='',end='')]*301])
def test_bad_rows(rows):
    with pytest.raises(ValueError):
        d.validate_rows(rows,False,48000)
