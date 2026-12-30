from types import SimpleNamespace
import copy
import sqlite3
import pytest
from gobshite import youtube_phonetic_draft as p
from gobshite import youtube_phone_projection as projection
from gobshite import youtube_review_draft as d
from gobshite import youtube_review_disposition as disposition

I,P,O='a'*64,'b'*64,'c'*64
B=d.binding(I,P,O,48000,6480000)
WORDS=[dict(text='word',start='10',end='100'),dict(text='two',start='120',end='200')]
PHONE=dict(phone='ɜː',start=10,end=70)
ROW=dict(word_index=0,status='annotated',phones=[PHONE])
UNKNOWN=dict(word_index=1,status='uncertain',phones=[])
def guard(): pass

@pytest.fixture
def transcript(tmp_path):
    return d.save(tmp_path,B,WORDS,True,None,guard)['draft_sha256']

def test_requires_saved_confirmed_transcript(tmp_path):
    with pytest.raises(PermissionError):
        p.load(tmp_path,B,'f'*64,guard)
    assert not list(tmp_path.iterdir())
    pin=d.save(tmp_path,B,WORDS,False,None,guard)['draft_sha256']
    with pytest.raises(PermissionError):
        p.save(tmp_path,B,pin,[ROW],False,None,guard)

def test_revision_and_retry(tmp_path,transcript):
    assert p.load(tmp_path,B,transcript,guard) is None
    first=p.save(tmp_path,B,transcript,[ROW],False,None,guard)
    assert first['record']['training_authorized'] is False
    second=p.save(tmp_path,B,transcript,[ROW,UNKNOWN],True,first['draft_sha256'],guard)
    assert second['record']['revision']==2
    assert p.save(tmp_path,B,transcript,[ROW,UNKNOWN],True,first['draft_sha256'],guard)==second
    with pytest.raises(ValueError,match='revision conflict'):
        p.save(tmp_path,B,transcript,[],False,first['draft_sha256'],guard)
    assert p.load(tmp_path,B,transcript,guard)==second

def test_transcript_revision_invalidates_old_phone_draft(tmp_path,transcript):
    old=p.save(tmp_path,B,transcript,[ROW],False,None,guard)
    revised=d.save(tmp_path,B,[{**WORDS[0],'text':'ward'},WORDS[1]],True,transcript,guard)['draft_sha256']
    with pytest.raises(PermissionError):
        p.load(tmp_path,B,transcript,guard)
    with pytest.raises(PermissionError):
        p.save(tmp_path,B,transcript,[ROW],False,old['draft_sha256'],guard)
    assert p.load(tmp_path,B,revised,guard) is None
    p.save(tmp_path,B,revised,[ROW],False,None,guard)
    with sqlite3.connect(disposition.database(tmp_path)) as db:
        assert db.execute('SELECT count(*) FROM phonetic_drafts').fetchone()==(2,)

@pytest.mark.parametrize('rows,confirmed',[
    ([ROW],True),([UNKNOWN,ROW],False),([ROW,ROW],False),
    ([{**ROW,'word_index':True}],False),([{**ROW,'word_index':2}],False),
    ([{**ROW,'phones':[]}],False),([{**UNKNOWN,'phones':[PHONE]}],False),
    ([{**ROW,'phones':[{**PHONE,'start':9}]}],False),
    ([{**ROW,'phones':[{**PHONE,'end':101}]}],False),
    ([{**ROW,'phones':[PHONE,{**PHONE,'start':69,'end':80}]}],False),
    ([{**ROW,'phones':[{**PHONE,'phone':'two phones'}]}],False),
    ([{**ROW,'phones':[{**PHONE,'phone':'a'*65}]}],False),
    ([{**ROW,'phones':[{**PHONE,'phone':'a','confidence':1}]}],False)])
def test_invalid_rows(rows,confirmed):
    with pytest.raises(ValueError):
        p.validate_rows(rows,confirmed,WORDS)

def test_permission_tamper_and_disposition(tmp_path,transcript):
    saved=p.save(tmp_path,B,transcript,[ROW],False,None,guard)
    def denied(): raise PermissionError('expired')
    with pytest.raises(PermissionError):
        p.load(tmp_path,B,transcript,denied)
    with pytest.raises(PermissionError):
        p.save(tmp_path,B,transcript,[ROW,UNKNOWN],True,saved['draft_sha256'],denied)
    with sqlite3.connect(disposition.database(tmp_path)) as db:
        db.execute("UPDATE phonetic_drafts SET sha256='tampered'")
    with pytest.raises(ValueError):
        p.load(tmp_path,B,transcript,guard)
    disposition.commit(tmp_path,I,P,disposition.request('dismiss',O,reason='quality'),lambda:[])
    with pytest.raises(PermissionError):
        p.load(tmp_path,B,transcript,guard)

def test_unresolved_intent(tmp_path,transcript):
    def stop(): raise InterruptedError()
    with pytest.raises(InterruptedError):
        disposition.commit(tmp_path,I,P,disposition.request('stage',O,inputs_sha256='d'*64),stop)
    with pytest.raises(PermissionError):
        p.save(tmp_path,B,transcript,[ROW],False,None,guard)

@pytest.fixture
def model():
    block=SimpleNamespace(session='session',pcm_sha256='f'*64,start=1000,end=2000,rate=48000)
    report=dict(schema='gobshite.synthesis-phones.v1',session=block.session,native_pcm_sha256=block.pcm_sha256,
                native_start=block.start,native_end=block.end,native_rate=block.rate,
                training_eligible=False,pronunciation_verified=False,independent_alignment_verified=False,
                provenance={'path':'private'},words=[
                    dict(start=1010,end=1100,status='compared',variants=[
                        dict(phones=['ɜː'],status='compared',intervals=[dict(phone='ɜː',start=1010,end=1070)]),
                        dict(phones=['ə'],status='unsupported')])])
    return block,{'phones':report}

def test_projection_does_not_mutate_or_disclose_provenance(model):
    block,obs=model
    before=copy.deepcopy(obs)
    assert projection.project(block,obs,None)==dict(status='hypotheses',words=[
        dict(word_index=0,start=10,end=100,status='compared')],training_authorized=False)
    result=projection.project(block,obs,0)
    assert result['variants'][0]['intervals']==[PHONE]
    assert result['variants'][1]['intervals']==[]
    assert 'private' not in str(result)
    assert obs==before

def test_projection_unavailable_and_wrong_index(model):
    block,obs=model
    assert projection.project(block,{'phones':None},None)['status']=='unavailable'
    for index in (True,-1,1,300):
        with pytest.raises(ValueError):
            projection.project(block,obs,index)

def test_projection_binding_and_bounds(model):
    block,obs=model
    for field,value in [('native_pcm_sha256','e'*64),('training_eligible',True),('native_rate',44100)]:
        changed=copy.deepcopy(obs)
        changed['phones'][field]=value
        with pytest.raises(ValueError):
            projection.project(block,changed,0)
    obs['phones']['words'][0]['variants'][0]['intervals'][0]['end']=1101
    with pytest.raises(ValueError):
        projection.project(block,obs,0)
