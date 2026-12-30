import sqlite3
import pytest
from gobshite import youtube_review_readiness as r
from gobshite import youtube_review_draft as d
from gobshite import youtube_acoustic_draft as a
from gobshite import youtube_phonetic_draft as p
from gobshite import youtube_review_disposition as disposition

B = d.binding('a'*64, 'b'*64, 'c'*64, 1000, 2000)
WORDS = [dict(text='hello', start='100', end='200'), dict(text='world', start='300', end='400')]
CLEAN = dict(start=0, end=1000, background='clean', overlap='absent', music='absent', clipping='not-audible', clarity='clear')
PHONES = [dict(word_index=i, status='annotated', phones=[dict(phone='ə', start=int(w['start']), end=int(w['end']))]) for i,w in enumerate(WORDS)]

def guard(): pass

def snapshot(root): return r.inspect(root,B,guard)

def prepared(root):
    t=d.save(root,B,WORDS,True,None,guard)
    a.save(root,B,[CLEAN],True,None,guard)
    p.save(root,B,t['draft_sha256'],PHONES,True,None,guard)
    return t

def test_empty_is_read_only(tmp_path):
    result=snapshot(tmp_path)
    assert result['transcript'] is result['acoustic'] is result['phonetic'] is None
    assert result['draft_blockers']==['transcript-unconfirmed','acoustic-unconfirmed','phonetic-unconfirmed']
    assert result['word_span'] is None
    assert not list(tmp_path.iterdir())

def test_clear_drafts_are_not_authorization(tmp_path):
    prepared(tmp_path)
    result=snapshot(tmp_path)
    assert result['draft_checks_clear'] is True
    assert result['draft_blockers']==[]
    assert result['submission_authorized'] is result['training_authorized'] is False
    assert result['external_checks_not_performed']==list(r.EXTERNAL)
    assert result['word_span']==[100,400]
    assert result['word_span_frames']==result['assessed_word_span_frames']==result['clear_word_span_frames']==300
    assert result['phonetic_gap_frames']==0
    assert result['phonetic_word_count']==2
    assert snapshot(tmp_path)==result

def test_partial_and_uncertain_coverage(tmp_path):
    prepared(tmp_path)
    old=a.load(tmp_path,B,guard)
    a.save(tmp_path,B,[{**CLEAN,'end':150},{**CLEAN,'start':200,'end':350,'overlap':'uncertain'},
                       {**CLEAN,'start':350,'end':1000,'clarity':None}],False,old['draft_sha256'],guard)
    result=snapshot(tmp_path)
    assert result['acoustic_interval_count']==3
    assert result['acoustic_complete_count']==2
    assert result['assessed_word_span_frames']==200
    assert result['clear_word_span_frames']==50
    assert result['draft_blockers']==['acoustic-unconfirmed','word-span-acoustic-coverage-incomplete','word-span-acoustic-defect-or-uncertainty']

def test_phone_gaps_and_uncertainty(tmp_path):
    t=prepared(tmp_path)
    old=p.load(tmp_path,B,t['draft_sha256'],guard)
    p.save(tmp_path,B,t['draft_sha256'],[dict(word_index=0,status='annotated',phones=[dict(phone='ə',start=120,end=170)]),
        dict(word_index=1,status='uncertain',phones=[])],True,old['draft_sha256'],guard)
    result=snapshot(tmp_path)
    assert result['uncertain_word_count']==1 and result['phonetic_gap_frames']==50
    assert result['draft_blockers']==['phonetic-uncertainty','phonetic-coverage-gaps']

def test_old_phones_not_reused(tmp_path):
    t=prepared(tmp_path)
    revised=d.save(tmp_path,B,[{**WORDS[0],'text':'hullo'},WORDS[1]],True,t['draft_sha256'],guard)
    result=snapshot(tmp_path)
    assert result['transcript']['sha256']==revised['draft_sha256']
    assert result['phonetic'] is None
    assert result['draft_blockers']==['phonetic-unconfirmed']

def test_unconfirmed_transcript_has_no_span(tmp_path):
    t=prepared(tmp_path)
    d.save(tmp_path,B,WORDS,False,t['draft_sha256'],guard)
    result=snapshot(tmp_path)
    assert result['word_span'] is None and result['phonetic'] is None
    assert result['draft_blockers']==['transcript-unconfirmed','phonetic-unconfirmed']

def test_guard_even_when_empty(tmp_path):
    def denied(): raise PermissionError('expired')
    with pytest.raises(PermissionError): r.inspect(tmp_path,B,denied)
    prepared(tmp_path)
    with pytest.raises(PermissionError): r.inspect(tmp_path,B,denied)

def test_disposition_blocks_read(tmp_path):
    prepared(tmp_path)
    disposition.commit(tmp_path,B['item_id'],B['prepared_sha256'],disposition.request('dismiss',B['observation_sha256'],reason='quality'),lambda:[])
    with pytest.raises(PermissionError): snapshot(tmp_path)

def test_unresolved_intent_blocks_read(tmp_path):
    prepared(tmp_path)
    def stop(): raise InterruptedError()
    with pytest.raises(InterruptedError):
        disposition.commit(tmp_path,B['item_id'],B['prepared_sha256'],disposition.request('stage',B['observation_sha256'],inputs_sha256='d'*64),stop)
    with pytest.raises(PermissionError): snapshot(tmp_path)

def test_tampered_draft_fails_closed(tmp_path):
    prepared(tmp_path)
    with sqlite3.connect(disposition.database(tmp_path)) as db:
        db.execute("UPDATE acoustic_drafts SET sha256='changed'")
    with pytest.raises(ValueError): snapshot(tmp_path)
