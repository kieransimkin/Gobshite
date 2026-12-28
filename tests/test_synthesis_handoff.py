"""Synthetic shared-analysis and cross-registry handoff contracts."""
from datetime import datetime, timedelta, timezone

import pytest

from gobshite import synthesis_qualification as q
from gobshite import synthesis_handoff as handoff
from gobshite import synthesis_acoustics as acoustics
from gobshite.synthesis_audio import Block
from gobshite.synthesis_corpus import Corpus
from test_synthesis_pending import configured, queue, sample
from test_synthesis_schedule import setup, write
from test_synthesis_qualification import fixture, outcomes, PIN, REVIEW, RATE, h
from test_synthesis_corpus import approve


def prepared(configured):
    cfg, _, _ = configured
    spool = queue(cfg)
    _, receipt, context, obs = sample(cfg)
    parent = Block('epoch', RATE, 1, 0, RATE, 9*RATE, b'\x01\x00'*10*RATE)
    receipt['source'] = q.source(parent)
    context['origin']['capture_receipt_sha256'] = q.digest(receipt)
    obs.update(native_pcm_sha256=parent.pcm_sha256, end=parent.end,
               core_start=parent.core_start, core_end=parent.core_end)
    obs['events']['intervals'][0]['end'] = parent.end
    assert spool.stage(parent, receipt, context, obs, cfg) == 1
    key = spool.pending()[0]
    record, pcm, _ = spool.inspect(key)
    block = handoff.native_block(record, pcm)
    assert block.start == RATE and block.end == 9*RATE
    local = Block(block.session, RATE, 1, 0, 0, block.frames, pcm)
    new, review = fixture(local)
    new.update(start=block.start, end=block.end, core_start=block.start, core_end=block.end)
    new['diarization'].update(native_start=block.start, native_end=block.end)
    for row in new['events']['intervals'] + new['diarization']['intervals'] + review['quality']:
        row['start'] += block.start
        row['end'] += block.start
    for turn in review['turns']:
        turn['start'] += block.start
        turn['end'] += block.start
        for word in turn['words']:
            word['start'] += block.start
            word['end'] += block.start
    new.update(asr={'words':[]}, quality={'intervals':[]}, pitch={'frames':[]},
               phone_request={'status':'no-safe-words'}, phones=None)
    review['observation_sha256'] = q.digest(new)
    corpus = Corpus(cfg['scratch'].parent/'corpus.sqlite')
    report = q.qualification(outcomes(), pipeline_sha256=PIN, independence_evidence=REVIEW)
    grant = corpus.grant(source_pcm_sha256=block.pcm_sha256, group_sha256=h('collection'),
                         speaker='speaker-fixture', capture_receipt_sha256=q.digest(receipt),
                         retention_evidence=REVIEW, synthesis_evidence=REVIEW, speaker_consent_evidence=REVIEW,
                         expires_utc=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat())
    args = dict(pipeline_sha256=PIN, qualification_report=report, qualification_sha256=q.digest(report),
                group_sha256=h('collection'), grant_id=grant)
    return spool,key,corpus,new,review,args,record,block


def test_full_analysis_and_transfer(configured, monkeypatch, tmp_path):
    spool,key,corpus,new,review,args,record,block = prepared(configured)
    providers = dict.fromkeys(('events','asr','diarizer','quality','phones','lexicon'), object())
    def observe(actual, **kwargs):
        assert actual == block and kwargs['pitch'] is True
        assert all(kwargs[k] is v for k,v in providers.items())
        return new
    monkeypatch.setattr(acoustics, 'observe', observe)
    observation = handoff.analyse(spool,key,scratch_root=tmp_path,**providers)
    ids = handoff.transfer(spool,key,corpus,observation,review,**args)
    assert len(ids)==1 and not spool.pending()
    body, pcm = corpus.inspect_pending(ids[0])
    assert body['discovery']['discovery_id'] == key
    assert body['discovery']['capture'] == record['capture']
    assert body['discovery']['parent_source'] == record['source']
    assert body['discovery']['original_observation_sha256'] == record['observations']['observation_sha256']
    assert not body['discovery']['observations']['asr']['words']
    assert body['context']['claims'] == record['context']['claims']
    assert pcm == block.slice(body['candidate']['start'],body['candidate']['end'])
    approve(corpus,ids[0])
    options = {k:args[k] for k in ('qualification_report','qualification_sha256')}
    result = corpus.export(tmp_path/'export',ids,**options)
    assert corpus.revalidate(tmp_path/'export',expected_manifest_sha256=result['manifest_sha256'],**options)['clips']==1


def test_unqualified_or_tampered_analysis_keeps_discovery(configured):
    spool,key,corpus,new,review,args,_,_ = prepared(configured)
    with pytest.raises(ValueError,match='full source-bound'):
        handoff.transfer(spool,key,corpus,{**new,'pitch':None},review,**args)
    review['quality'][0]['aligned'] = False
    assert handoff.transfer(spool,key,corpus,new,review,**args)==[]
    assert spool.pending()==[key] and not corpus.pending()


def test_original_parent_holdout_even_when_slice_differs(configured):
    spool,key,corpus,new,review,args,record,block = prepared(configured)
    rows=outcomes()
    assert block.pcm_sha256 != record['source']['pcm_sha256']
    rows[0]['pcm_sha256']=record['source']['pcm_sha256']
    report=q.qualification(rows,pipeline_sha256=PIN,independence_evidence=REVIEW)
    with pytest.raises(PermissionError,match='held-out'):
        handoff.transfer(spool,key,corpus,new,review,**{**args,'qualification_report':report,'qualification_sha256':q.digest(report)})
    assert spool.pending()==[key] and not corpus.pending()


def test_revocation_before_corpus_commit_rolls_back(configured,monkeypatch):
    spool,key,corpus,new,review,args,_,_ = prepared(configured)
    original=spool.active
    count=[]
    def active():
        count.append(1)
        if len(count)==4:
            raise PermissionError('revoked during transfer')
        return original()
    with monkeypatch.context() as m:
        m.setattr(spool,'active',active)
        with pytest.raises(PermissionError,match='revoked'):
            handoff.transfer(spool,key,corpus,new,review,**args)
    assert spool.pending()==[key] and not corpus.pending()


def test_retry_after_corpus_commit_before_queue_delete(configured,monkeypatch):
    spool,key,corpus,new,review,args,_,_ = prepared(configured)
    original=corpus.stage
    def interrupted(*a,**kw):
        original(*a,**kw)
        raise RuntimeError('interrupted before queue deletion')
    with monkeypatch.context() as m:
        m.setattr(corpus,'stage',interrupted)
        with pytest.raises(RuntimeError):
            handoff.transfer(spool,key,corpus,new,review,**args)
    ids=corpus.pending()
    assert len(ids)==1 and spool.pending()==[key]
    assert handoff.transfer(spool,key,corpus,new,review,**args)==ids
    assert not spool.pending() and corpus.pending()==ids
