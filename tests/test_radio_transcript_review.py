"""Synthetic registry and source-bound receipt checks; no model or live capture."""
import json

import pytest

from gobshite.geezers import Registry
from gobshite.radio_transcription import transcribe
from gobshite.radio_transcript_review import init_review, import_review, refresh_review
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



def test_refresh_discovers_new_receipts_without_overwriting_decisions(owned_tmp):
    captures, plan, obj = fixture(owned_tmp)
    receipts = owned_tmp/'transcripts'
    def asr(*args, **kwargs):
        result, _ = fake_asr(*args, **kwargs)
        return result, '1.18.2'
    transcribe(captures,plan,receipts,limit=1,analyser=asr)
    holdout = owned_tmp/'heldout.json'
    holdout.write_text(json.dumps({'schema':obj['schema'],'clips':[{'audio_sha256':'f'*64}]}))
    previous = owned_tmp/'review.json'
    init_review(captures,plan,receipts,previous,heldout=[holdout])
    old = json.loads(previous.read_text())
    old['independence_evidence']='Synthetic independent source and speaker groups.'
    old['cases'][0].update(decision='rejected', review_note='Human rejection must survive refresh.')
    previous.write_text(json.dumps(old))
    saved_bytes = previous.read_bytes()
    transcribe(captures,plan,receipts,analyser=asr)
    output = owned_tmp/'refreshed.json'
    report = refresh_review(captures,plan,receipts,previous,output,heldout=[holdout])
    assert report['new']==1 and report['preserved']==1 and report['pending']==1 and report['rejected']==1
    assert report['missing']==0 and not report['training_authorized']
    refreshed = json.loads(output.read_text())
    assert refreshed['independence_evidence']==old['independence_evidence']
    assert refreshed['cases'][0]==old['cases'][0]
    assert refreshed['cases'][1]['decision']=='pending'
    assert previous.read_bytes()==saved_bytes
    with pytest.raises(FileExistsError):
        refresh_review(captures,plan,receipts,previous,output,heldout=[holdout])
    next_output=owned_tmp/'again.json'
    result=refresh_review(captures,plan,receipts,output,next_output,heldout=[holdout])
    assert result['new']==0 and result['preserved']==2
    assert json.loads(next_output.read_text())==refreshed


@pytest.mark.parametrize('change', ['missing','tampered','duplicate','different-plan'])
def test_refresh_refuses_changed_evidence(owned_tmp,change):
    captures,plan,receipts,review,reg,holdout=setup_review(owned_tmp)
    obj,_=approve(review,reg)
    first=obj['cases'][0]
    if change=='missing':
        for path in receipts.glob('*.json'):
            if json.loads(path.read_text())['capture']['audio_sha256']==first['audio_sha256']:
                path.unlink()
                break
    elif change=='tampered':
        first['asr_transcript']='Changed hypothesis.'
    elif change=='duplicate':
        obj['cases'][1]=dict(first)
    else:
        obj['plan_sha256']='0'*64
    review.write_text(json.dumps(obj))
    target=owned_tmp/'new.json'
    with pytest.raises(ValueError):
        refresh_review(captures,plan,receipts,review,target,heldout=[holdout])
    assert not target.exists()


def test_refresh_keeps_approved_row_and_registry_import_identity(owned_tmp):
    captures,plan,receipts,review,reg,holdout=setup_review(owned_tmp)
    obj,_=approve(review,reg)
    initial=import_review(captures,plan,receipts,review,reg.path,heldout=[holdout])
    output=owned_tmp/'refresh.json'
    report=refresh_review(captures,plan,receipts,review,output,heldout=[holdout])
    assert report['approved']==1 and report['new']==0 and report['preserved']==2
    assert import_review(captures,plan,receipts,output,reg.path,heldout=[holdout])==initial
    assert json.loads(output.read_text())==obj
