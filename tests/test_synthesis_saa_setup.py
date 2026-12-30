"""Synthetic end-to-end staged setup; no actual speech or reviewer data."""
import copy
import json
import re

import pytest

from gobshite import synthesis_saa_allocation as allocation
from gobshite import synthesis_saa_setup as setup
from gobshite import synthesis_saa_annotator as ui
from gobshite import synthesis_saa_navigation as nav
from gobshite import synthesis_qualification as q
from test_synthesis_saa_allocation import inventory
from test_synthesis_saa_reference import reference


def inputs(inventory):
    root, selection, prepared, plan = inventory
    alloc, pairs = allocation.allocate(*inventory, plan_pin=q.digest(plan))
    prepared = [p for _, p in pairs]
    config = dict(schema=setup.CONFIG, evidence_class='synthetic',
                  allocation_sha256=q.digest(alloc), reference_reviewer_sha256='a'*64,
                  navigation_model_sha256='b'*64, navigation_settings_sha256='c'*64,
                  assisted_protocol_sha256='d'*64, unaided_protocol_sha256='e'*64,
                  reference_protocol_sha256='f'*64)
    reviews, hints = [], []
    for p in prepared:
        data = ui.metadata(p, config['reference_protocol_sha256'], 'synthetic')
        rows, hint_rows = [], []
        for t in data['tasks']:
            identity = {k:t[k] for k in ('id', 'family', 'wav_sha256')}
            rows.append(dict(identity, status='excluded', reason=(
                'unsupported-native-rate' if t['status']=='unsupported-native-rate'
                else 'annotation-unavailable')))
            hint_rows.append(dict(identity, status=(
                'unsupported-native-rate' if t['status']=='unsupported-native-rate'
                else 'no-match'), viewport=None))
        reviews.append(dict(schema=ui.REVIEW, prepared_sha256=q.digest(p),
                            annotation_protocol_sha256=config['reference_protocol_sha256'],
                            evidence_class='synthetic', decisions=rows))
        hints.append(dict(schema=nav.SCHEMA, policy=nav.POLICY, prepared_sha256=q.digest(p),
                          annotation_protocol_sha256=config['assisted_protocol_sha256'],
                          evidence_class='synthetic', fully_model_blind_boundaries=False,
                          training_authorized=False, model_fingerprint=config['navigation_model_sha256'],
                          settings_sha256=config['navigation_settings_sha256'], tasks=hint_rows))
    return root, prepared, alloc, config, reviews, hints


def metadata(path):
    return json.loads(re.search(r'<script id="initial" type="application/json">(.*?)</script>',
                               path.read_text(encoding='utf-8'), re.S).group(1))


def test_two_stages_keep_reference_answers_out_of_arm_pages(inventory, tmp_path):
    root, prepared, alloc, config, reviews, hints = inputs(inventory)
    ref = setup.reference_stage(root, prepared, alloc, config, tmp_path/'ref',
                                config_pin=q.digest(config))
    assert len(ref['page_sha256s']) == 2
    for path in (tmp_path/'ref').glob('*.html'):
        data = metadata(path)
        assert 'measure_effort' not in data and 'navigation_hints_sha256' not in data
    dest = tmp_path/'arms'
    result = setup.arm_stage(root, prepared, alloc, config, ref, reviews, hints,
                             ['1'*64,'2'*64], dest, config_pin=q.digest(config),
                             reference_pin=q.digest(ref))
    assert len(result['page_sha256s']) == 4
    assert set(result['page_sha256s']) == {
        'reviewer-a/batch-1-assisted.html', 'reviewer-a/batch-2-unaided.html',
        'reviewer-b/batch-1-unaided.html', 'reviewer-b/batch-2-assisted.html'}
    for name in result['page_sha256s']:
        data = metadata(dest/name)
        assert data['measure_effort'] is True
        assert ('navigation_hints_sha256' in data) == name.endswith('-assisted.html')
        assert not any('reference' in task or 'start' in task for task in data['tasks'])
    assert all(p.suffix == '.html' for d in ('reviewer-a','reviewer-b') for p in (dest/d).iterdir())
    design = json.loads((dest/'operator/design.json').read_text())
    assert q.digest(design) == result['design_sha256']
    for i in (1, 2):
        plan = json.loads((dest/f'operator/batch-{i}-plan.json').read_text())
        reference_doc = json.loads((dest/f'operator/batch-{i}-reference.json').read_text())
        assert q.digest(reference_doc) == plan['reference_annotations_sha256']
        assert q.digest(plan) == design['batch_plan_sha256s'][i-1]


@pytest.mark.parametrize('failure', ['incomplete', 'assisted-reference', 'wrong-model', 'changed-stage'])
def test_no_arm_output_on_invalid_inputs(inventory, tmp_path, failure):
    root, prepared, alloc, config, reviews, hints = inputs(inventory)
    ref = setup.reference_stage(root, prepared, alloc, config, tmp_path/'ref',
                                config_pin=q.digest(config))
    pin = q.digest(ref)
    if failure == 'incomplete':
        reviews[0]['decisions'].pop()
    elif failure == 'assisted-reference':
        reviews[0]['navigation_hints_sha256'] = '1'*64
    elif failure == 'wrong-model':
        hints[0]['model_fingerprint'] = '1'*64
    else:
        ref['page_sha256s'][0] = '1'*64
    out = tmp_path/'arms'
    with pytest.raises(ValueError):
        setup.arm_stage(root, prepared, alloc, config, ref, reviews, hints,
                        ['1'*64,'2'*64], out, config_pin=q.digest(config), reference_pin=pin)
    assert not out.exists()


def test_reference_reviewer_cannot_be_arm_reviewer(inventory, tmp_path):
    root, prepared, alloc, config, _, _ = inputs(inventory)
    config['reference_reviewer_sha256'] = alloc['batches'][0]['assisted_reviewer_sha256']
    with pytest.raises(ValueError, match='distinct from both'):
        setup.reference_stage(root, prepared, alloc, config, tmp_path/'ref',
                              config_pin=q.digest(config))
