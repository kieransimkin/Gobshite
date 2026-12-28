"""Synthetic queue integration: real review/receipt validation, no live model."""
import json

import pytest

from gobshite.radio_review_queue import RadioReviewQueue, INVENTORY, STATUS, inventory
from gobshite.radio_transcript_review import review_status
from gobshite.radio_transcription import transcribe
from test_radio_transcription import fixture, fake_asr
from test_radio_transcript_review import setup_review, approve


def config_file(root, captures, plan, receipts, heldout, review=None, *, interval=900):
    config = root/'queue.json'
    config.write_text(json.dumps({'schema':INVENTORY,'interval_seconds':interval,'plans':[
        {'id':'training-a','root':str(captures),'plan':str(plan),'receipts':str(receipts),
         'heldout':[str(heldout)],'review':str(review) if review is not None else None}]}),encoding='utf-8')
    return config


def test_empty_queue_and_new_receipt(owned_tmp):
    captures, plan, obj = fixture(owned_tmp)
    receipts = owned_tmp/'transcripts'; receipts.mkdir()
    heldout = owned_tmp/'heldout.json'
    heldout.write_text(json.dumps({'schema':obj['schema'],'clips':[{'audio_sha256':'f'*64}]}))
    state = owned_tmp/'state'; state.mkdir()
    config = config_file(owned_tmp,captures,plan,receipts,heldout)
    queue = RadioReviewQueue(state,config=str(config))
    empty = queue.scan_once()
    assert empty['status']=='complete' and empty['plans'][0]['counts']['missing']==2
    assert empty['plans'][0]['next_action']=='collect-remaining-transcripts'
    def asr(*args,**kwargs):
        report,_ = fake_asr(*args,**kwargs)
        return report,'1.18.2'
    transcribe(captures,plan,receipts,limit=1,analyser=asr)
    result = queue.scan_once()
    assert result['plans'][0]['counts']['new']==1 and result['plans'][0]['counts']['pending']==1
    assert result['plans'][0]['next_action']=='init-review-manifest'
    saved = json.loads(queue.path.read_text())
    assert saved==result and saved['schema']==STATUS and not saved['training_authorized']
    assert saved['next_poll_utc'] and saved['finished_utc']
    assert 'Fixture speech' not in queue.path.read_text()
    assert not (owned_tmp/'review.json').exists()


def test_preserves_review_and_blocks_overlap(owned_tmp):
    captures,plan,receipts,review,reg,holdout = setup_review(owned_tmp)
    approve(review,reg)
    before=review.read_bytes()
    state=owned_tmp/'state'; state.mkdir()
    config=config_file(owned_tmp,captures,plan,receipts,holdout,review)
    queue=RadioReviewQueue(state,config=str(config))
    result=queue.scan_once()
    assert result['plans'][0]['counts']['approved']==1
    assert result['plans'][0]['counts']['pending']==1
    assert result['plans'][0]['counts']['preserved']==2
    assert result['plans'][0]['counts']['new']==0
    assert review.read_bytes()==before
    assert reg.export(owned_tmp/'speech.jsonl',kind='speech')['count']==0
    config_file(owned_tmp,captures,plan,receipts,plan,review)
    blocked=queue.scan_once()
    assert blocked['status']=='blocked' and blocked['plans'][0]['reason']=='PermissionError'
    assert 'counts' not in blocked['plans'][0] and review.read_bytes()==before


def test_disabled_and_protected_status(owned_tmp):
    state=owned_tmp/'state';state.mkdir()
    queue=RadioReviewQueue(state)
    queue.start()
    assert queue.thread is None and queue.scan_once() is None and not queue.path.exists()
    queue.close()
    captures,plan,receipts,review,reg,holdout=setup_review(owned_tmp)
    config=config_file(owned_tmp,captures,plan,receipts,holdout,review,interval=899)
    with pytest.raises(ValueError,match='interval'):
        inventory(config,state/'radio-review-queue.json')
    config_file(owned_tmp,captures,plan,receipts,holdout,review)
    with pytest.raises(ValueError,match='protected'):
        inventory(config,receipts/'radio-review-queue.json')
    queue=RadioReviewQueue(state,config=str(config))
    queue.path.write_text('unrelated content')
    with pytest.raises(ValueError):
        queue.scan_once()
    assert queue.path.read_text()=='unrelated content'


def test_interruption_is_persisted(owned_tmp):
    captures,plan,receipts,review,reg,holdout=setup_review(owned_tmp)
    state=owned_tmp/'state';state.mkdir()
    config=config_file(owned_tmp,captures,plan,receipts,holdout,review)
    def scanner(*args,progress,**kwargs):
        queue.stop()
        progress('Checking transcript 1/2')
    queue=RadioReviewQueue(state,config=str(config),scanner=scanner)
    result=queue.scan_once()
    assert result['status']=='interrupted' and result['next_poll_utc'] is None
    assert json.loads(queue.path.read_text())==result
