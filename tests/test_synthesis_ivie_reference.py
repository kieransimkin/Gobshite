"""Synthetic search-to-blind-review-to-reference conversion."""
import json

import pytest

from gobshite import synthesis_ivie_reference as conversion
from gobshite import synthesis_ivie_review as review
from gobshite import synthesis_ivie_submission as submission
from gobshite import synthesis_prominence_benchmark as bench
from test_synthesis_ivie_review import setup


def fixture(tmp_path):
    root,target,receipt = setup(tmp_path)
    handoff = review.prepare(root,receipt,target)
    packet = review.read_pinned(target,handoff['packet'],'timing-packet')
    task, = packet['tasks']
    returned = dict(schema=submission.SCHEMA,packet_sha256=bench.digest(packet),
        training_authorized=False,independence_evidence='Independent synthetic reviewer fixture',
        tasks=[dict(task_id=task['task_id'],audio_sha256=task['audio_sha256'],
            status='reviewed',clips=[dict(start=0,end=48000,spans=[
                dict(start=100,end=16000,kind='word'),
                dict(start=20000,end=30000,kind='word')])])])
    accepted = submission.accept(target,handoff['packet'],returned)
    config = dict(pipeline_sha256='a'*64,annotation_evidence='Synthetic complete word and tier scope review',
                  excluded={k:[] for k in ('pcm_sha256','source_group_sha256','speaker_group_sha256')})
    return root,handoff['binding'],target,handoff['packet'],accepted['submission'],config


def test_round_trip(tmp_path):
    args = fixture(tmp_path)
    report = conversion.convert(*args)
    reference = json.loads((args[0]/report['reference']).read_bytes())
    case, = bench.reference_cases(reference)
    assert [w['label'] for w in case['words']] == ['prominent','not-prominent']
    assert case['pcm_sha256'] == review.sha(bytes(96000))
    assert report['reference_sha256'] == bench.digest(reference)
    assert reference['ivie_review_conversion']['orthographic_corroboration'] is False
    assert not report['qualification_passed'] and not report['training_authorized']
    assert conversion.convert(*args) == report
    assert not list(args[2].glob('prominence-reference-*'))


@pytest.mark.parametrize('name', ['a.wav','a.pms'])
def test_changed_original_refused(tmp_path,name):
    args = fixture(tmp_path)
    (args[0]/name).write_bytes(b'changed')
    with pytest.raises(ValueError,match='missing or changed'):
        conversion.convert(*args)
    assert not list(args[0].glob('prominence-reference-*'))


def test_changed_review_copy_refused(tmp_path):
    args = fixture(tmp_path)
    next(args[2].glob('*.wav')).write_bytes(b'changed')
    with pytest.raises(ValueError,match='Reviewer audio'):
        conversion.convert(*args)


def test_excluded_source_refused(tmp_path):
    args = fixture(tmp_path)
    binding = review.read_pinned(args[0],args[1],'timing-binding')
    args[-1]['excluded']['source_group_sha256'].append(binding['recordings'][0]['source_group_sha256'])
    with pytest.raises(ValueError,match='overlaps declared exclusions'):
        conversion.convert(*args)


@pytest.mark.parametrize('marks', [[(0,'P')],[(48000,'#')],[(19000,'P')],[(8000,'X')],[]])
def test_ambiguous_or_unsupported_marks_refused(marks):
    with pytest.raises(ValueError):
        conversion.reviewed_labels(marks,[dict(start=100,end=16000,kind='word')],0,48000)


def test_explicit_uncertainty_preserved():
    assert conversion.reviewed_labels([(8000,'#')],[dict(start=100,end=16000,kind='word')],0,48000) == [
        dict(start=100,end=16000,label='uncertain')]
