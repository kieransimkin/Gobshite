import copy
import sqlite3
import pytest
from gobshite import youtube_review_bundle as bundle
from gobshite import youtube_review_draft as drafts
from gobshite import youtube_acoustic_draft as acoustic
from gobshite import youtube_phonetic_draft as phonetic
from gobshite import youtube_review_disposition as disposition
from gobshite import youtube_audio as audio

B=drafts.binding('a'*64,'b'*64,'c'*64,1000,2000)
WORDS=[dict(text='hello',start='100',end='200'),dict(text='world',start='300',end='400')]
CLEAN=dict(start=0,end=1000,background='clean',overlap='absent',music='absent',clipping='not-audible',clarity='clear')
PHONES=[dict(word_index=i,status='annotated',phones=[dict(phone='ə',start=int(w['start']),end=int(w['end']))]) for i,w in enumerate(WORDS)]
REVIEW=dict(observation_sha256=B['observation_sha256'],turns=[dict(words=[
    dict(text=w['text'],start=B['source_start']+int(w['start']),end=B['source_start']+int(w['end']),phones=['ə']) for w in WORDS])])
REQ=disposition.request('stage',B['observation_sha256'],inputs_sha256='d'*64)

def guard(): pass

@pytest.fixture
def saved(tmp_path):
    t=drafts.save(tmp_path,B,WORDS,True,None,guard)
    acoustic.save(tmp_path,B,[CLEAN],True,None,guard)
    phonetic.save(tmp_path,B,t['draft_sha256'],PHONES,True,None,guard)
    return bundle.snapshot(tmp_path,B,guard)

def test_missing_bundle_read_only(tmp_path):
    with pytest.raises(ValueError): bundle.snapshot(tmp_path,B,guard)
    assert not list(tmp_path.iterdir())

def test_bundle_contains_all_exact_drafts(saved,tmp_path):
    assert saved['training_authorized'] is saved['submission_authorized'] is False
    assert saved['binding']==B
    assert saved['transcript']['record']['rows']==WORDS
    assert saved['acoustic']['record']['intervals']==[CLEAN]
    assert saved['phonetic']['record']['rows']==PHONES
    assert bundle.snapshot(tmp_path,B,guard)==saved
    bundle.match_review(saved,REVIEW)

@pytest.mark.parametrize('key,value',[('start',2101),('end',2201),('text','hullo'),('phones',['i']),('start',True)])
def test_independent_review_mismatch(saved,key,value):
    review=copy.deepcopy(REVIEW)
    review['turns'][0]['words'][0][key]=value
    with pytest.raises(ValueError): bundle.match_review(saved,review)

def test_missing_extra_or_wrong_observation(saved):
    for words in [[], REVIEW['turns'][0]['words']*2]:
        with pytest.raises(ValueError): bundle.match_review(saved,{**REVIEW,'turns':[{'words':words}]})
    with pytest.raises(ValueError): bundle.match_review(saved,{**REVIEW,'observation_sha256':'f'*64})

def test_stale_bundle_rejected_before_intent(tmp_path,saved):
    old=acoustic.load(tmp_path,B,guard)
    acoustic.save(tmp_path,B,[{**CLEAN,'start':50}],True,old['draft_sha256'],guard)
    def validate(db): bundle.verify_locked(db,B,audio.digest(saved),REVIEW)
    def forbidden(): pytest.fail('Must not stage')
    with pytest.raises(ValueError,match='bundle changed'):
        disposition.commit(tmp_path,B['item_id'],B['prepared_sha256'],REQ,forbidden,before_reserve=validate)
    # No intent is left by failed pre-reservation validation.
    fresh=bundle.snapshot(tmp_path,B,guard)
    assert audio.digest(fresh)!=audio.digest(saved)

def test_incomplete_bundle_rejected(tmp_path,saved):
    old=acoustic.load(tmp_path,B,guard)
    acoustic.save(tmp_path,B,[{**CLEAN,'overlap':'uncertain'}],True,old['draft_sha256'],guard)
    with pytest.raises(ValueError,match='Outstanding'): bundle.snapshot(tmp_path,B,guard)

def test_reservation_blocks_edits_and_exact_retry(tmp_path,saved):
    calls=[]
    def validate(db):
        calls.append('validated')
        bundle.verify_locked(db,B,audio.digest(saved),REVIEW)
    def interrupted(): raise InterruptedError()
    with pytest.raises(InterruptedError):
        disposition.commit(tmp_path,B['item_id'],B['prepared_sha256'],REQ,interrupted,before_reserve=validate)
    with pytest.raises(PermissionError): bundle.snapshot(tmp_path,B,guard)
    with pytest.raises(PermissionError):
        drafts.save(tmp_path,B,WORDS,False,saved['transcript']['draft_sha256'],guard)
    other=disposition.request('stage',B['observation_sha256'],inputs_sha256='e'*64)
    with pytest.raises(ValueError,match='retry identical'):
        disposition.commit(tmp_path,B['item_id'],B['prepared_sha256'],other,lambda:[],before_reserve=validate)
    receipt=disposition.commit(tmp_path,B['item_id'],B['prepared_sha256'],REQ,lambda:['f'*64],before_reserve=validate)
    assert receipt['outcome']=='staged' and receipt['training_authorized'] is False
    assert calls==['validated','validated']
    assert disposition.commit(tmp_path,B['item_id'],B['prepared_sha256'],REQ,lambda:pytest.fail('already staged'),before_reserve=lambda db:pytest.fail('already reserved'))==receipt

def test_guard_and_tampering(tmp_path,saved):
    def denied(): raise PermissionError('expired')
    with pytest.raises(PermissionError): bundle.snapshot(tmp_path,B,denied)
    with sqlite3.connect(disposition.database(tmp_path)) as db:
        db.execute("UPDATE phonetic_drafts SET sha256='changed'")
    with pytest.raises(ValueError): bundle.snapshot(tmp_path,B,guard)
