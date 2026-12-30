import sqlite3
import pytest
from gobshite import youtube_acoustic_draft as a
from gobshite import youtube_review_draft as d
from gobshite import youtube_review_disposition as disposition

I,P,O='a'*64,'b'*64,'c'*64
B=d.binding(I,P,O,48000,6480000)
ROW=dict(start=0,end=24000,background='clean',overlap='absent',music='absent',clipping='not-audible',clarity='clear')


def guard(): pass


def test_empty_read(tmp_path):
    assert a.load(tmp_path,B,guard) is None
    assert not list(tmp_path.iterdir())


def test_partial_and_confirmed_revision(tmp_path):
    partial=[{**ROW,'clarity':None}]
    first=a.save(tmp_path,B,partial,False,None,guard)
    assert a.load(tmp_path,B,guard)==first
    second=a.save(tmp_path,B,[ROW],True,first['draft_sha256'],guard)
    assert second['record']['revision']==2
    assert second['record']['training_authorized'] is False
    assert a.save(tmp_path,B,[ROW],True,first['draft_sha256'],guard)==second
    with pytest.raises(ValueError,match='revision conflict'):
        a.save(tmp_path,B,partial,False,first['draft_sha256'],guard)
    assert a.load(tmp_path,B,guard)==second


def test_uncertain_is_not_qualified(tmp_path):
    row={**ROW,'overlap':'uncertain','clipping':'uncertain'}
    saved=a.save(tmp_path,B,[row],True,None,guard)
    assert saved['record']['intervals']==[row]
    assert saved['record']['training_authorized'] is False


def test_transcript_separate(tmp_path):
    text=d.save(tmp_path,B,[dict(text='hello',start='',end='')],False,None,guard)
    a.save(tmp_path,B,[ROW],False,None,guard)
    assert d.load(tmp_path,B,guard)==text


@pytest.mark.parametrize('intervals,confirmed', [([],True),([ROW]*13,False),
    ([{**ROW,'start':True}],False),([{**ROW,'end':48001}],False),
    ([{**ROW,'start':24000}],False),([ROW,{**ROW,'start':23999,'end':48000}],False),
    ([{**ROW,'clarity':None}],True),([{**ROW,'clipping':False}],False),
    ([{**ROW,'background':'perfect'}],False),([{**ROW,'bandwidth_hz':24000}],False)])
def test_invalid_intervals(intervals,confirmed):
    with pytest.raises(ValueError):
        a.validate_intervals(intervals,confirmed,48000)


def test_gaps_and_touching():
    assert a.validate_intervals([ROW,{**ROW,'start':24000,'end':25000}],True,48000)
    assert a.validate_intervals([ROW,{**ROW,'start':25000,'end':26000}],True,48000)


def test_permission_and_tamper(tmp_path):
    old=a.save(tmp_path,B,[ROW],False,None,guard)
    def denied(): raise PermissionError('expired')
    with pytest.raises(PermissionError):
        a.load(tmp_path,B,denied)
    with pytest.raises(PermissionError):
        a.save(tmp_path,B,[ROW],True,old['draft_sha256'],denied)
    assert a.load(tmp_path,B,guard)==old
    with pytest.raises(ValueError):
        a.load(tmp_path,{**B,'observation_sha256':'f'*64},guard)
    with sqlite3.connect(disposition.database(tmp_path)) as db:
        db.execute("UPDATE acoustic_drafts SET sha256='changed'")
    with pytest.raises(ValueError):
        a.load(tmp_path,B,guard)


def test_disposition_blocks_access(tmp_path):
    old=a.save(tmp_path,B,[ROW],False,None,guard)
    disposition.commit(tmp_path,I,P,disposition.request('dismiss',O,reason='quality'),lambda:[])
    with pytest.raises(PermissionError):
        a.load(tmp_path,B,guard)
    with pytest.raises(PermissionError):
        a.save(tmp_path,B,[ROW],True,old['draft_sha256'],guard)


def test_intent_blocks_access(tmp_path):
    def stop(): raise InterruptedError()
    with pytest.raises(InterruptedError):
        disposition.commit(tmp_path,I,P,disposition.request('stage',O,inputs_sha256='d'*64),stop)
    with pytest.raises(PermissionError):
        a.save(tmp_path,B,[ROW],False,None,guard)
