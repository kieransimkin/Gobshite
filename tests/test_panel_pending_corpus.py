import base64
import io
import json
import sqlite3
import wave
import pytest
from gobshite import panel_pending_corpus as panel
from gobshite import synthesis_corpus as corpus
from gobshite import synthesis_qualification as q

@pytest.fixture
def registry(tmp_path,monkeypatch):
    path=tmp_path/'corpus.sqlite'
    pcm=b'\x01\x00'*240
    grant={'source_pcm_sha256':'a'*64,'group_sha256':'b'*64,'capture_receipt_sha256':'c'*64}
    body=dict(schema=corpus.SCHEMA,source=dict(rate=8000,channels=1,start=1000,end=1240,pcm_sha256='a'*64),
        candidate=dict(start=1000,end=1240,rate=8000,text='hello'),pcm_sha256=corpus.sha_bytes(pcm),
        grant_id='d'*64,group_sha256='b'*64,qualification_sha256='e'*64,pipeline_sha256='f'*64,
        context=dict(origin=dict(source_id='source',source_kind='interview',publisher='Fixture',
            received_utc='2026-12-31T00:00:00+00:00',capture_receipt_sha256='c'*64,reference='/private/source'),
            claims=[dict(field='region',value='/private/proof',status='human-reviewed',interval=None,
                        evidence={'reference':'/private/evidence'})]),
        reviewed_candidate_evidence=dict(words=[dict(text='hello',start=1000,end=1240,confidence=.99,phones=['h'])],
            quality_intervals=[dict(start=1000,end=1240,speech_quality=.95,clean_background=.95,overlap=0.,
                music=0.,clipped=0.,bandwidth_hz=4000,aligned=True)]))
    key=q.digest(body)
    with sqlite3.connect(path) as db:
        db.execute('PRAGMA user_version=2')
        db.execute('CREATE TABLE clips (id TEXT PRIMARY KEY,pcm_sha256 TEXT,body TEXT,pcm BLOB,grant_id TEXT,decision TEXT,review TEXT)')
        db.execute('INSERT INTO clips VALUES(?,?,?,?,?,?,NULL)',(key,body['pcm_sha256'],json.dumps(body),pcm,body['grant_id'],'pending'))
    def active(db,key):
        assert key==body['grant_id']
        return grant
    monkeypatch.setattr(corpus.Corpus,'_active',staticmethod(active))
    return path,key,body,pcm,grant

def test_read_only_detail_and_exact_wav(registry):
    path,key,body,pcm,_=registry
    before=path.read_bytes()
    result=panel.dispatch(path,{'operation':'corpus-detail','clip_id':key})
    assert result['transcript']=='hello' and result['words'][0]['phones']==['h']
    assert result['audio']['source_frames']==[1000,1240]
    assert result['final_review_required'] and not result['export_authorized'] and not result['training_authorized']
    assert '/private' not in json.dumps(result)
    assert result['context_inventory']==[dict(field='region',status='human-reviewed',interval=None)]
    wav=base64.b64decode(panel.dispatch(path,{'operation':'corpus-audio','clip_id':key})['wav_base64'])
    with wave.open(io.BytesIO(wav),'rb') as stream:
        assert (stream.getframerate(),stream.getnchannels(),stream.getsampwidth(),stream.getnframes())==(8000,1,2,240)
        assert stream.readframes(240)==pcm
    assert path.read_bytes()==before

def test_bounded_pending_pagination(registry):
    path,key,_,_,_=registry
    with sqlite3.connect(path) as db:
        for i in range(20):
            db.execute('INSERT INTO clips VALUES(?,?,?,?,?,?,NULL)',(format(i,'064x'),'','{}',b'', '', 'approved' if i==0 else 'pending'))
    first=panel.list_pending(path,None)
    second=panel.list_pending(path,first['next_after'])
    assert len(first['clip_ids'])==12 and len(second['clip_ids'])==8
    assert second['next_after'] is None
    assert first['clip_ids']+second['clip_ids']==sorted([key]+[format(i,'064x') for i in range(1,20)])

def test_revoked_grant_blocks_detail_and_audio(registry,monkeypatch):
    path,key,*_=registry
    def denied(*args): raise PermissionError('revoked')
    monkeypatch.setattr(corpus.Corpus,'_active',staticmethod(denied))
    assert panel.list_pending(path,None)['clip_ids']==[key]
    for fn in (panel.detail,panel.audio):
        with pytest.raises(PermissionError): fn(path,key)

def test_changed_grant_binding(registry):
    path,key,_,_,grant=registry
    grant['group_sha256']='0'*64
    with pytest.raises(PermissionError): panel.detail(path,key)

@pytest.mark.parametrize('decision',['approved','rejected'])
def test_terminal_clip_not_disclosed(registry,decision):
    path,key,*_=registry
    with sqlite3.connect(path) as db:
        db.execute('UPDATE clips SET decision=?',(decision,))
    assert panel.list_pending(path,None)['clip_ids']==[]
    with pytest.raises(PermissionError): panel.audio(path,key)

def test_tampered_pcm_rejected(registry):
    path,key,*_=registry
    with sqlite3.connect(path) as db:
        db.execute("UPDATE clips SET pcm=x'0000'")
    with pytest.raises(ValueError): panel.detail(path,key)

def test_missing_registry_not_created(tmp_path):
    path=tmp_path/'missing.sqlite'
    with pytest.raises(ValueError): panel.list_pending(path,None)
    assert not path.exists()

def test_wrong_mode_and_extra_parameters(registry):
    path,key,*_=registry
    with pytest.raises(ValueError): panel.dispatch(path,{'operation':'corpus-detail','clip_id':key,'path':'/private'})
    with pytest.raises(ValueError): panel.dispatch(path,{'operation':'corpus-review','clip_id':key})
    with sqlite3.connect(path) as db: db.execute('PRAGMA user_version=1')
    with pytest.raises(ValueError): panel.list_pending(path,None)
