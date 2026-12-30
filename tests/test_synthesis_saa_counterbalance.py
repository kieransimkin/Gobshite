"""Counterbalanced effort study tests use only synthetic local recordings."""
import copy

import pytest

from gobshite import synthesis_saa_counterbalance as study
from gobshite import synthesis_qualification as q
from gobshite import synthesis_saa_reference as saa
from test_synthesis_saa_effort import fixture
from test_synthesis_saa_reference import reference, make_wav, R


def setup_batches(reference, tmp_path, *, unequal=False):
    root, selection = reference
    second = tmp_path / 'second'
    second.mkdir()
    other = copy.deepcopy(selection)
    if unequal:
        other['items'] = other['items'][:1]
    for i, row in enumerate(other['items']):
        make_wav(second / row['wav'], R if i == 0 else 16000, i + 5)
        source = second / row['source_audio']
        source.write_bytes(('independent synthetic source ' + str(i)).encode())
        row['source_audio_sha256'] = saa.digest(source.read_bytes())
        row['source_group_sha256'] = str(i + 3) * 64
        if row['transcription']:
            (second / row['transcription']).write_text('second synthetic passage')
    batches = []
    for inputs in ((root, selection), (second, other)):
        prepared, plan, kwargs = fixture(*inputs)
        kwargs.pop('plan_pin')
        batches.append(dict(prepared=prepared, plan=plan, **kwargs))
    p = batches[1]['plan']
    p[study.REVIEWERS[0]], p[study.REVIEWERS[1]] = (
        p[study.REVIEWERS[1]], p[study.REVIEWERS[0]])
    design = {'schema': study.DESIGN,
              'batch_plan_sha256s': [q.digest(b['plan']) for b in batches],
              'allocation_evidence_sha256': 'f' * 64}
    return design, batches


def test_equal_batch_contrast(reference, tmp_path):
    design, batches = setup_batches(reference, tmp_path)
    for row in batches[1]['unaided']['tasks']:
        row['elapsed_ms'] = 4000
    report = study.compare(design, design_pin=q.digest(design), batches=batches)
    overall = report['metrics']['overall']
    assert overall['batch_effects_seconds'] == [1, 3]
    assert overall['equal_batch_weighted_complete_contrast_seconds'] == 2
    assert overall['paired_timed_tasks'] == 20
    assert overall['source_groups'] == 4
    assert len(report['batch_reports']) == 2
    assert not report['causal_effect_established']


def test_missing_time_disables_complete_contrast(reference, tmp_path):
    design, batches = setup_batches(reference, tmp_path)
    batches[1]['unaided']['tasks'][0].update(elapsed_ms=None, starts=0)
    overall = study.compare(design, design_pin=q.digest(design),
                            batches=batches)['metrics']['overall']
    assert overall['paired_timed_tasks'] == 19
    assert not overall['complete_paired_timing']
    assert overall['equal_batch_weighted_complete_contrast_seconds'] is None
    assert overall['batch_effects_seconds'] == [1, 1]


@pytest.mark.parametrize('key', study.IDENTITIES)
def test_reject_cross_batch_overlap(reference, tmp_path, key):
    design, batches = setup_batches(reference, tmp_path)
    first, second = batches
    second['prepared']['items'][0][key] = first['prepared']['items'][0][key]
    second['plan']['prepared_sha256'] = q.digest(second['prepared'])
    design['batch_plan_sha256s'][1] = q.digest(second['plan'])
    with pytest.raises(ValueError, match='Overlapping batch identity'):
        study.compare(design, design_pin=q.digest(design), batches=batches)


def test_reject_non_swapped_reviewers_and_wrong_pin(reference, tmp_path):
    design, batches = setup_batches(reference, tmp_path)
    with pytest.raises(ValueError, match='frozen pin'):
        study.compare(design, design_pin='0' * 64, batches=batches)
    p = batches[1]['plan']
    p[study.REVIEWERS[0]], p[study.REVIEWERS[1]] = (
        p[study.REVIEWERS[1]], p[study.REVIEWERS[0]])
    design['batch_plan_sha256s'][1] = q.digest(p)
    with pytest.raises(ValueError, match='swap arms'):
        study.compare(design, design_pin=q.digest(design), batches=batches)


def test_reject_changed_model_settings(reference, tmp_path):
    design, batches = setup_batches(reference, tmp_path)
    batches[1]['hints']['settings_sha256'] = '0' * 64
    with pytest.raises(ValueError, match='common navigation'):
        study.compare(design, design_pin=q.digest(design), batches=batches)


@pytest.mark.parametrize('key', study.IDENTITIES)
@pytest.mark.parametrize('batch_index', [0, 1])
def test_reject_within_batch_repeated_identity(reference, tmp_path, key, batch_index):
    design, batches = setup_batches(reference, tmp_path)
    batch = batches[batch_index]
    batch['prepared']['items'][1][key] = batch['prepared']['items'][0][key]
    batch['plan']['prepared_sha256'] = q.digest(batch['prepared'])
    design['batch_plan_sha256s'][batch_index] = q.digest(batch['plan'])
    with pytest.raises(ValueError, match='Repeated within-batch identity'):
        study.compare(design, design_pin=q.digest(design), batches=batches)


def test_reject_different_declared_design_evidence(reference, tmp_path):
    design, batches = setup_batches(reference, tmp_path)
    batches[1]['plan']['design_evidence_sha256'] = '0'*64
    design['batch_plan_sha256s'][1] = q.digest(batches[1]['plan'])
    with pytest.raises(ValueError, match='common study design'):
        study.compare(design, design_pin=q.digest(design), batches=batches)


def test_unequal_batch_sizes_preserve_equal_batch_weights(reference, tmp_path):
    design, batches = setup_batches(reference, tmp_path, unequal=True)
    for row in batches[1]['unaided']['tasks']:
        row['elapsed_ms'] = 4000
    overall = study.compare(design, design_pin=q.digest(design), batches=batches)['metrics']['overall']
    assert overall['scheduled_tasks'] == 15
    assert overall['paired_timed_tasks'] == 15
    assert overall['batch_effects_seconds'] == [1, 3]
    assert overall['equal_batch_weighted_complete_contrast_seconds'] == 2
    batches[1]['unaided']['tasks'][0].update(elapsed_ms=None, starts=0)
    overall = study.compare(design, design_pin=q.digest(design), batches=batches)['metrics']['overall']
    assert overall['paired_timed_tasks'] == 14
    assert not overall['complete_paired_timing']
    assert overall['equal_batch_weighted_complete_contrast_seconds'] is None
