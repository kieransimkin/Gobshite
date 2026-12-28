import json

import pytest

from gobshite.geezer_media import file_hash
from gobshite.radio_transcription import transcribe
from gobshite.radio_transcript_eval import distance, evaluate, words, SCHEMA
from test_radio_transcription import fixture, fake_asr


def test_word_error_counts_and_normalization():
    assert words("  DON'T, stop!  ’ello.") == ["don't", 'stop', 'ello']
    assert distance(words('one two three'), words('one four three extra')) == 2
    assert distance(words('one'), []) == 1
    assert distance(words('one'), words('one two three')) == 2
    assert distance(words('colour'), words('color')) == 1


def references(root, plan, obj):
    path = root / 'references.json'
    path.write_text(json.dumps({'schema':SCHEMA, 'plan_sha256':file_hash(plan),
        'independence_evidence':'Synthetic independent evaluation fixture only.',
        'cases':[{'audio_sha256':r['audio_sha256'], 'reference':'Fixture speech.',
                  'group':f'g{i}', 'rights_evidence':'Synthetic evaluation only.'}
                 for i,r in enumerate(obj['clips'])]}), encoding='utf-8')
    return path


def test_missing_and_complete_fixture_reports(owned_tmp):
    captures, plan, obj = fixture(owned_tmp)
    refs = references(owned_tmp, plan, obj)
    receipts = owned_tmp / 'transcripts'
    transcribe(captures, plan, receipts, limit=1, analyser=fake_asr)
    output = owned_tmp / 'partial.json'
    events = []
    partial = evaluate(captures, plan, receipts, refs, output, max_wer=.25, progress=events.append)
    assert partial['scored'] == 1 and partial['missing'] == 1
    assert partial['wer'] == 0 and not partial['passes']
    assert events[0].startswith('Validating') and 'Checking transcript receipt 1/2' in events
    transcribe(captures, plan, receipts, analyser=fake_asr)
    output = owned_tmp / 'complete.json'
    complete = evaluate(captures, plan, receipts, refs, output, max_wer=.25)
    assert complete['complete'] and complete['wer'] == 0 and complete['group_balanced_wer'] == 0
    assert not complete['coverage_passed'] and not complete['single_supported_runtime']
    assert not complete['passes'] and not complete['training_authorized']
    report = json.loads(output.read_text())
    assert len(report['outcomes']) == 2
    assert 'Fixture speech' not in output.read_text()
    with pytest.raises(FileExistsError):
        evaluate(captures, plan, receipts, refs, output, max_wer=.25)


def test_reference_binding_and_receipt_tampering(owned_tmp):
    captures, plan, obj = fixture(owned_tmp)
    refs = references(owned_tmp, plan, obj)
    receipts = owned_tmp / 'transcripts'
    transcribe(captures, plan, receipts, analyser=fake_asr)
    data = json.loads(refs.read_text())
    data['plan_sha256'] = '0'*64
    refs.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='pinned evaluation plan'):
        evaluate(captures, plan, receipts, refs, owned_tmp/'report.json', max_wer=.25)
    refs = references(owned_tmp, plan, obj)
    dest = next(receipts.glob('*.json'))
    saved = json.loads(dest.read_text())
    saved['transcript'] = 'tampered'
    dest.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match='receipt'):
        evaluate(captures, plan, receipts, refs, owned_tmp/'report.json', max_wer=.25)
    assert not (owned_tmp/'report.json').exists()
