"""Synthetic registry and source-bound receipt checks; no model or live capture."""
import json

import pytest

from gobshite.geezers import Registry
from gobshite.radio_transcription import transcribe
from gobshite.radio_transcript_review import init_review, import_review
from test_radio_transcription import fixture, fake_asr


def setup_review(root):
    captures, plan, obj = fixture(root)
    receipts = root/'transcripts'
    def asr(*args, **kwargs):
        result, _ = fake_asr(*args, **kwargs)
        return result, '1.18.2'  # Synthetic supported-version fixture, not actual inference.
    transcribe(captures,plan,receipts,analyser=asr)
    holdout = root/'heldout.json'
    holdout.write_text(json.dumps({'schema':obj['schema'],'clips':[{'audio_sha256':'f'*64}]}))
    review = root/'review.json'
    reg = Registry(root/'registry.sqlite')
    reg.nominate(id='fixture-speaker',name='Fixture volunteer',dialects=['scouse'],note='Synthetic volunteer')
    reg.certify('fixture-speaker',dialect='scouse',reviewer='test',evidence='Synthetic linguistic evidence')
    assert init_review(captures,plan,receipts,review,heldout=[holdout])['pending']==2
    return captures,plan,receipts,review,reg,holdout


def approve(review,reg,*,rights='consented'):
    obj=json.loads(review.read_text())
    obj['independence_evidence']='Synthetic holdout has independent source and speaker groups.'
    row=obj['cases'][0]
    grant=reg.grant(speaker='fixture-speaker',source_key=row['source_key'],rights=rights,
                    evidence='Synthetic permission for training',reviewer='test',allow_training=True)
    row.update(decision='approved',corrected_transcript='Human corrected fixture speech.',
               speaker='fixture-speaker',dialect='scouse',grant_id=grant['id'],reviewer='test',
               attribution_evidence='Synthetic verified speaker attribution.',review_note='Entire fixture speech listened to and corrected.',
               whole_clip_confirmed=True,era='contemporary',year=None,register='general',material_kind='conversation')
    review.write_text(json.dumps(obj))
    return obj,grant


def test_review_import_remains_pending_and_is_idempotent(owned_tmp):
    captures,plan,receipts,review,reg,holdout=setup_review(owned_tmp)
    obj,grant=approve(review,reg)
    args=(captures,plan,receipts,review,reg.path)
    result=import_review(*args,heldout=[holdout])
    assert result['training_cases_created']==0 and not result['training_authorized']
    sample=result['samples'][0]
    assert sample['status']=='pending'
    stored=reg.sample(sample['sample_id'])['record']
    assert stored['transcript']=='Human corrected fixture speech.'
    assert 'audio_analysis' not in stored and obj['cases'][0]['receipt_sha256'] in stored['context']
    assert import_review(*args,heldout=[holdout])['samples']==result['samples']
    assert reg.export(owned_tmp/'speech.jsonl',kind='speech')['count']==0
    reg.revoke(grant['id'])
    with pytest.raises(PermissionError):
        import_review(*args,heldout=[holdout])


def test_review_blocks_edited_machine_evidence(owned_tmp):
    captures,plan,receipts,review,reg,holdout=setup_review(owned_tmp)
    obj,_=approve(review,reg)
    obj['cases'][0]['asr_transcript']='Tampered original.'
    review.write_text(json.dumps(obj))
    with pytest.raises(ValueError,match='Immutable'):
        import_review(captures,plan,receipts,review,reg.path,heldout=[holdout])


def test_heldout_audio_and_research_exception_are_blocked(owned_tmp):
    captures,plan,receipts,review,reg,holdout=setup_review(owned_tmp)
    with pytest.raises(PermissionError,match='overlaps held-out'):
        init_review(captures,plan,receipts,owned_tmp/'new-review.json',heldout=[plan])
    approve(review,reg,rights='documented-exception')
    with pytest.raises(PermissionError,match='Research-exception'):
        import_review(captures,plan,receipts,review,reg.path,heldout=[holdout])


def test_cli_progress_does_not_write_stdout(capsys):
    from gobshite.radio_transcript_review import cli_progress
    with cli_progress(interval=10) as progress:
        progress('Hashing model snapshot')
    captured=capsys.readouterr()
    assert 'Hashing model snapshot' in captured.err and 'elapsed' in captured.err
    assert captured.out==''
