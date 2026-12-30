"""Synthetic aggregate fixtures; no real speaker or reviewer data."""
import copy
import csv
import json
import xml.etree.ElementTree as ET

import pytest

from gobshite import synthesis_saa_figures as f


def report():
    batches = []
    for effect in (-2, 6):
        row = dict(scheduled_tasks=5, paired_timed_tasks=5,
                   source_groups=5, paired_timed_groups=5,
                   reference_annotated_tasks=5,
                   mean_group_weighted_unaided_minus_assisted_seconds=effect,
                   arms={arm: dict(timed_tasks=5, missing_time_tasks=0,
                         label_matches_on_all_annotated_references=hits)
                         for arm, hits in [('assisted', 4), ('unaided', 5)]})
        batches.append(dict(schema=f.BATCH, evidence_class='synthetic',
                            training_authorized=False, causal_effect_established=False,
                            metrics={key: copy.deepcopy(row) for key in ('overall', 'goat')}))
    result = dict(schema=f.SCHEMA, evidence_class='synthetic',
                  declared_reviewer_counterbalance=True, independence_verified=False,
                  timing_verified=False, causal_effect_established=False,
                  training_authorized=False, batch_reports=batches,
                  metrics={key: dict(scheduled_tasks=10, paired_timed_tasks=10,
                                     source_groups=10, paired_timed_groups=10,
                                     batch_effects_seconds=[-2, 6],
                                     complete_paired_timing=True,
                                     equal_batch_weighted_complete_contrast_seconds=2)
                           for key in ('overall', 'goat')})
    return repin(result)


def repin(result):
    result['batch_report_sha256s'] = [f.digest(b) for b in result['batch_reports']]
    return result


def test_signed_chart_and_exact_csv(tmp_path):
    obj = report()
    src = tmp_path / 'report.json'
    src.write_text(json.dumps(obj))
    dest = tmp_path / 'figures'
    manifest = f.build(src, dest, report_pin=f.digest(obj))
    assert len(manifest['assets']) == 6
    assert manifest['evidence_class'] == 'synthetic'
    with (dest / 'timing-contrast.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    assert [float(r['value']) for r in rows[:3]] == [-2, 6, 2]
    assert rows[0]['denominator'] == '5'
    for name, pin in manifest['assets'].items():
        assert f.figures.sha((dest / name).read_bytes()) == pin
        if name.endswith('.svg'):
            ET.parse(dest / name)
    other = tmp_path / 'other'
    assert f.build(src, other, report_pin=f.digest(obj)) == manifest
    with pytest.raises(ValueError, match='new canonical'):
        f.build(src, dest, report_pin=f.digest(obj))


def test_missingness_and_reference_gate():
    obj = report()
    r = obj['batch_reports'][0]['metrics']['overall']
    r['paired_timed_tasks'] = 4
    r['paired_timed_groups'] = 4
    r['reference_annotated_tasks'] = 4
    r['arms']['assisted'].update(timed_tasks=4, missing_time_tasks=1)
    r['arms']['unaided']['label_matches_on_all_annotated_references'] = 4
    obj['metrics']['overall'].update(paired_timed_tasks=9, paired_timed_groups=9, complete_paired_timing=False,
                                    equal_batch_weighted_complete_contrast_seconds=None)
    repin(obj)
    data = f.rows(obj, f.digest(obj))
    assert data['timing-contrast'][2]['value'] is None
    assert data['paired-coverage'][0]['value'] == 80
    assert data['reference-label-match'][0]['status'] == 'withheld-small-group'
    assert data['reference-label-match'][0]['denominator'] is None


def test_small_group_withholds_both_batches():
    obj = report()
    obj['batch_reports'][0]['metrics']['overall'].update(source_groups=2, paired_timed_groups=2)
    obj['metrics']['overall'].update(source_groups=7, paired_timed_groups=7)
    repin(obj)
    data = f.rows(obj, f.digest(obj))
    for metric, values in data.items():
        assert all(r['value'] is None and r['denominator'] is None
                   for r in values if r['label'].startswith('overall'))


@pytest.mark.parametrize('mutate', [
    lambda o: o['metrics']['overall'].update(batch_effects_seconds=[1, 2]),
    lambda o: o['metrics']['overall'].update(equal_batch_weighted_complete_contrast_seconds=999),
    lambda o: o['batch_reports'][0]['metrics']['overall'].update(paired_timed_tasks=6),
    lambda o: o.update(training_authorized=True),
])
def test_invalid_counts_or_claims_rejected(mutate):
    obj = report()
    mutate(obj)
    repin(obj)
    with pytest.raises(ValueError):
        f.rows(obj, f.digest(obj))


def test_changed_pin_and_nested_hash_rejected():
    obj = report()
    with pytest.raises(ValueError, match='pinned'):
        f.rows(obj, '0'*64)
    obj['batch_reports'][0]['metrics']['overall']['scheduled_tasks'] = 4
    with pytest.raises(ValueError, match='nested'):
        f.rows(obj, f.digest(obj))
