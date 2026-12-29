"""Synthetic corpus/consent/context contract, no actual acoustic qualification."""
from datetime import datetime, timedelta, timezone
import json
import wave

import pytest

from gobshite import synthesis_qualification as q
from gobshite.synthesis_corpus import Corpus, CHECKS
from gobshite.synthesis_audio import Block
from test_synthesis_qualification import fixture, outcomes, PIN, REVIEW, RATE, h


def context():
    return {'origin': {'source_id': 'fixture-station', 'source_kind': 'radio',
                       'publisher': 'Synthetic radio', 'reference': 'https://example.invalid/programme',
                       'received_utc': '2026-12-28T04:00:00Z', 'capture_receipt_sha256': h('capture')},
            'claims': [{'field': 'programme', 'value': 'Example interview', 'status': 'publisher-reported',
                        'evidence': {'reference': 'Fixture programme listing', 'sha256': None}, 'interval': None},
                       {'field': 'topic', 'value': 'Local events', 'status': 'model-hypothesis',
                        'evidence': {'reference': 'Fixture classifier', 'sha256': h('model')}, 'interval': None}]}


def prepare(tmp_path):
    b = Block('session', RATE, 1, 0, 0, 8*RATE, bytes(16*RATE))
    obs, review = fixture(b)
    obs['asr'] = {'words': [{'start':0,'end':1,'text':'outside'},
                            {'start':2*RATE,'end':2*RATE+100,'text':'inside'}], 'flags':[]}
    review['observation_sha256'] = q.digest(obs)
    report = q.qualification(outcomes(), pipeline_sha256=PIN, independence_evidence=REVIEW)
    corpus = Corpus(tmp_path/'corpus.sqlite')
    grant = corpus.grant(source_pcm_sha256=b.pcm_sha256, group_sha256=h('collection-group'), speaker='speaker-fixture',
                         capture_receipt_sha256=h('capture'), retention_evidence=REVIEW, synthesis_evidence=REVIEW,
                         speaker_consent_evidence=REVIEW, expires_utc=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat())
    options = dict(pipeline_sha256=PIN, qualification_report=report, qualification_sha256=q.digest(report),
                   group_sha256=h('collection-group'), grant_id=grant, context=context())
    return corpus,b,obs,review,options


def approve(corpus, key, **overrides):
    args = dict(decision='approved', speaker='speaker-fixture', dialect='brighton', transcript='corrected example',
                checks=dict.fromkeys(CHECKS,True), context=[{'field':'delivery','value':'conversational',
                    'status':'human-reviewed','evidence':{'reference':'Listening review','sha256':None},'interval':None}], evidence=REVIEW)
    args.update(overrides)
    corpus.review(key, **args)


def export_args(options):
    return {k:options[k] for k in ('qualification_report','qualification_sha256')}


def test_context_native_audio_and_revocation(tmp_path):
    corpus,b,obs,review,options = prepare(tmp_path)
    keys = corpus.stage(b,obs,review,**options)
    assert len(keys)==1 and corpus.stage(b,obs,review,**options)==keys
    corpus = Corpus(corpus.path)  # restart persists identity and pending state
    with pytest.raises(PermissionError, match='approved'):
        corpus.export(tmp_path/'pending',keys,**export_args(options))
    assert not (tmp_path/'pending').exists()
    approve(corpus,keys[0])
    dest=tmp_path/'export'
    result=corpus.export(dest,keys,**export_args(options))
    manifest=json.loads((dest/'manifest.json').read_text())
    entry=manifest['entries'][0]; record=entry['record']; clip=record['candidate']
    assert record['context']['origin']['source_id']=='fixture-station'
    assert record['context']['claims'][1]['status']=='model-hypothesis'
    assert entry['review']['context'][0]['value']=='conversational'
    assert entry['review']['transcript']=='corrected example'
    assert not entry['review']['corrected_text_has_verified_alignment']
    assert record['candidate']['text']!='corrected example'
    assert record['reviewed_candidate_evidence']['words']
    assert [w['text'] for w in record['observations']['asr']['words']]==['inside']
    assert 'speaker_consent' in entry['grant']['rights_evidence_sha256']
    with wave.open(str(dest/entry['audio']['path']),'rb') as f:
        assert f.getframerate()==RATE and f.getnchannels()==1
        assert f.readframes(f.getnframes())==b.slice(clip['start'],clip['end'])
    args=dict(expected_manifest_sha256=result['manifest_sha256'],**export_args(options))
    assert corpus.revalidate(dest,**args)['clips']==1
    corpus.revoke(options['grant_id'])
    with pytest.raises(PermissionError,match='revoked'):
        corpus.revalidate(dest,**args)
    with pytest.raises(PermissionError,match='revoked'):
        corpus.export(tmp_path/'revoked',keys,**export_args(options))


def test_approval_gate_and_immutable_review(tmp_path):
    corpus,b,obs,review,options=prepare(tmp_path)
    key=corpus.stage(b,obs,review,**options)[0]
    with pytest.raises(PermissionError,match='consent'):
        approve(corpus,key,speaker='different-speaker')
    with pytest.raises(PermissionError,match='checks'):
        approve(corpus,key,checks={**dict.fromkeys(CHECKS,True),'privacy':False})
    approve(corpus,key)
    with pytest.raises(ValueError,match='pending'):
        approve(corpus,key)


@pytest.mark.parametrize('change', ['url','origin','unknown','range','holdout'])
def test_context_and_holdout_rejection(tmp_path,change):
    corpus,b,obs,review,options=prepare(tmp_path)
    if change=='url':
        options['context']['origin']['reference']='https://user:secret@example.invalid/a'
    elif change=='origin':
        options['context']['origin']['capture_receipt_sha256']=h('different')
    elif change=='unknown':
        options['context']['claims'][0]['status']='unknown'
    elif change=='range':
        options['context']['claims'][0]['interval']=[-1,1]
    else:
        options['group_sha256']=outcomes()[0]['group_sha256']
    with pytest.raises((ValueError,PermissionError)):
        corpus.stage(b,obs,review,**options)


def test_changed_export_rejected(tmp_path):
    corpus,b,obs,review,options=prepare(tmp_path)
    key=corpus.stage(b,obs,review,**options)[0]
    approve(corpus,key)
    dest=tmp_path/'export'; result=corpus.export(dest,[key],**export_args(options))
    args=dict(expected_manifest_sha256=result['manifest_sha256'],**export_args(options))
    p=dest/'manifest.json'; original=p.read_bytes(); p.write_bytes(original+b' ')
    with pytest.raises(ValueError,match='pinned digest'):
        corpus.revalidate(dest,**args)
    p.write_bytes(original)
    wav=dest/f'{key}.wav'; raw=bytearray(wav.read_bytes()); raw[-1]^=1; wav.write_bytes(raw)
    with pytest.raises(ValueError,match='audio changed'):
        corpus.revalidate(dest,**args)


def test_pending_inspection_and_timed_context(tmp_path):
    corpus,b,obs,review,options=prepare(tmp_path)
    options['context']['claims'] += [
        {'field':'sound-event','value':'door closing','status':'operator-reported',
         'evidence':{'reference':'fixture','sha256':None},'interval':[0,1]},
        {'field':'phrase','value':'local expression','status':'human-reviewed',
         'evidence':{'reference':'fixture','sha256':None},'interval':[2*RATE,2*RATE+100]}]
    key=corpus.stage(b,obs,review,**options)[0]
    assert corpus.pending()==[key]
    record,pcm=corpus.inspect_pending(key)
    assert len(pcm)==(record['candidate']['end']-record['candidate']['start'])*2
    assert [r['field'] for r in record['context']['claims']]==['programme','topic','phrase']
    corpus.revoke(options['grant_id'])
    with pytest.raises(PermissionError,match='revoked'):
        corpus.inspect_pending(key)


def test_duplicate_pcm_context_conflict(tmp_path):
    corpus,b,obs,review,options=prepare(tmp_path)
    corpus.stage(b,obs,review,**options)
    options['context']['claims'][0]['value']='Changed programme title'
    with pytest.raises(ValueError,match='Duplicate PCM'):
        corpus.stage(b,obs,review,**options)


def test_native_capture_emits_source_context_before_blocks(tmp_path, monkeypatch):
    import shutil
    import sys
    from types import ModuleType
    from gobshite.synthesis_audio import sample_native, _write_wave
    from gobshite.synthesis_corpus import context_from_capture
    capture = ModuleType('gobshite.radio_capture')
    capture.stations=lambda:[{'id':'fixture-station','name':'Fixture radio','url':'https://example.invalid/station',
                              'candidate_dialects':['brighton'],'local_studio':None}]
    capture.stream_url=lambda _:None
    capture.FORMATS={'audio/mpeg':'mp3'}
    capture.MAX_CAPTURE_BYTES=8*1024**2
    def receive(url, raw, seconds):
        raw.write_bytes(b'fixture')
        return 'mp3','2026-12-28T04:00:00Z','2026-12-28T04:00:10Z',7
    capture.receive=receive
    monkeypatch.setitem(sys.modules,'gobshite.radio_capture',capture)
    monkeypatch.setattr(shutil,'which',lambda _: 'fixture')
    def decode(raw,native,fmt,seconds,exe,**kw):
        _write_wave(native,bytes(RATE*10*2),RATE,1)
        return RATE,1,RATE*10
    receipts=[]; contexts=[]
    def on_block(block):
        assert len(receipts)==1
        contexts.append(context_from_capture(receipts[0],block))
    result=sample_native('fixture-station','https://example.invalid/audio',synthesis_permission_evidence=REVIEW,
                         scratch_root=tmp_path,on_block=on_block,on_capture=receipts.append,programme='Example show',
                         seconds=10,core_seconds=3,context_seconds=1,decoder=decode)
    assert len(contexts)==3 and result['capture_receipt']==receipts[0]
    for ctx in contexts:
        assert ctx['origin']['publisher']=='Fixture radio'
        assert ctx['origin']['capture_receipt_sha256']==q.digest(receipts[0])
        claims_by_field={r['field']:r for r in ctx['claims']}
        assert claims_by_field['programme']['value']=='Example show'
        assert claims_by_field['candidate-dialects']['status']=='operator-reported'
        assert claims_by_field['broadcast-utc']['status']=='unknown'
    assert REVIEW not in json.dumps(receipts[0]) and not list(tmp_path.iterdir())


def test_active_review_effort_private_and_immutable(tmp_path):
    corpus,b,observation,review,options=prepare(tmp_path)
    key=corpus.stage(b,observation,review,**options)[0]
    for invalid in (True,0,-1,float('nan'),86401):
        with pytest.raises(ValueError,match='active review'):
            approve(corpus,key,active_review_seconds=invalid)
    approve(corpus,key,active_review_seconds=42.5)
    with corpus.tx() as db:
        stored=json.loads(db.execute('SELECT review FROM clips WHERE id=?',(key,)).fetchone()[0])
    assert stored['active_review_seconds']==42.5
    with pytest.raises(ValueError,match='pending'):
        approve(corpus,key,active_review_seconds=20.)
    dest=tmp_path/'effort-export'
    exported=corpus.export(dest,[key],**export_args(options))
    entry=json.loads((dest/'manifest.json').read_text())['entries'][0]
    assert 'active_review_seconds' not in entry['review']
    assert corpus.revalidate(dest,expected_manifest_sha256=exported['manifest_sha256'],
                             **export_args(options))['clips']==1
