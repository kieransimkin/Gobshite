"""Synthetic native PCM fixtures for deterministic private batch allocation."""
import copy

import pytest

from gobshite import synthesis_saa_allocation as allocation
from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_qualification as q
from test_synthesis_saa_reference import reference, make_wav, R


@pytest.fixture
def inventory(reference):
    root, selection = reference
    for i in range(2, 7):
        ident = f'extra-{i}'
        source = root / (ident + '.flac')
        source.write_bytes(f'synthetic source {i}'.encode())
        wav = root / (ident + '.wav')
        make_wav(wav, R, i + 10)
        selection['items'].append(dict(
            id=ident, source_audio=source.name, wav=wav.name,
            transcription=None, source_audio_sha256=saa.digest(source.read_bytes()),
            source_group_sha256=str(i) * 64, conversion_evidence_sha256='f'*64))
    prepared = saa.prepare(root, selection)
    plan = dict(schema=allocation.PLAN, selection_sha256=q.digest(selection),
                prepared_sha256=q.digest(prepared), seed_sha256='1'*64,
                reviewer_a_sha256='8'*64, reviewer_b_sha256='9'*64)
    return root, selection, prepared, plan


def test_odd_inventory_all_items_and_swapped_reviewers(inventory, tmp_path):
    root, selection, prepared, plan = inventory
    report, batches = allocation.allocate(*inventory, plan_pin=q.digest(plan))
    assert [b['source_groups'] for b in report['batches']] == [4, 3]
    assert [b['scheduled_tasks'] for b in report['batches']] == [20, 15]
    assert report['batches'][0]['assisted_reviewer_sha256'] == report['batches'][1]['unaided_reviewer_sha256']
    assert report['batches'][0]['unaided_reviewer_sha256'] == report['batches'][1]['assisted_reviewer_sha256']
    assert sum(b['unsupported_native_rate_recordings'] for b in report['batches']) == 1
    for key in ('id', 'source_group_sha256', 'source_audio_sha256', 'pcm_sha256'):
        left, right = ({r[key] for r in p['items']} for _, p in batches)
        assert not left & right
        assert left | right == {r[key] for r in prepared['items']}
    assert not report['training_authorized']
    out = tmp_path / 'allocation'
    assert allocation.build(*inventory, out, plan_pin=q.digest(plan)) == report
    assert len(list(out.iterdir())) == 6
    assert allocation.allocate(*inventory, plan_pin=q.digest(plan)) == (report, batches)
    with pytest.raises(ValueError, match='new private'):
        allocation.build(*inventory, out, plan_pin=q.digest(plan))


def test_order_independent_membership(inventory):
    root, selection, prepared, plan = inventory
    _, first = allocation.allocate(*inventory, plan_pin=q.digest(plan))
    selection = copy.deepcopy(selection)
    selection['items'].reverse()
    prepared = saa.prepare(root, selection)
    plan = dict(plan, selection_sha256=q.digest(selection), prepared_sha256=q.digest(prepared))
    _, second = allocation.allocate(root, selection, prepared, plan, plan_pin=q.digest(plan))
    assert [[r['id'] for r in p['items']] for _, p in first] == [
        [r['id'] for r in p['items']] for _, p in second]


def test_reject_changed_source_and_plan(inventory):
    root, selection, prepared, plan = inventory
    with pytest.raises(ValueError, match='frozen'):
        allocation.allocate(*inventory, plan_pin='0'*64)
    make_wav(root / selection['items'][0]['wav'], R, 999)
    with pytest.raises(ValueError, match='source bytes'):
        allocation.allocate(*inventory, plan_pin=q.digest(plan))


@pytest.mark.parametrize('reason', ['group', 'original', 'small', 'reviewer'])
def test_invalid_design(inventory, reason):
    root, selection, prepared, plan = inventory
    if reason == 'group':
        selection['items'][1]['source_group_sha256'] = selection['items'][0]['source_group_sha256']
    elif reason == 'original':
        a, b = selection['items'][:2]
        b['source_audio'] = a['source_audio']
        b['source_audio_sha256'] = a['source_audio_sha256']
    elif reason == 'small':
        selection['items'] = selection['items'][:5]
    else:
        plan['reviewer_b_sha256'] = plan['reviewer_a_sha256']
    prepared = saa.prepare(root, selection)
    plan.update(selection_sha256=q.digest(selection), prepared_sha256=q.digest(prepared))
    with pytest.raises(ValueError, match={'group': 'unique recording', 'original': 'unique recording',
                                        'small': 'at least six', 'reviewer': 'distinct'}[reason]):
        allocation.allocate(root, selection, prepared, plan, plan_pin=q.digest(plan))


def test_output_cannot_enter_source_tree(inventory):
    with pytest.raises(ValueError, match='outside archive'):
        allocation.build(*inventory, inventory[0] / 'output', plan_pin=q.digest(inventory[3]))


def test_binding_rejects_swapped_assignment(inventory):
    report, batches = allocation.allocate(*inventory, plan_pin=q.digest(inventory[3]))
    inputs = [
        {'prepared': prepared, 'plan': {key: record[key] for key in
            ('assisted_reviewer_sha256', 'unaided_reviewer_sha256')}}
        for (_, prepared), record in zip(batches, report['batches'])]
    design = {'allocation_evidence_sha256': q.digest(report)}
    assert allocation.validate_binding(report, design, inputs) == q.digest(report)
    with pytest.raises(ValueError, match='frozen allocation'):
        allocation.validate_binding(report, design, inputs[::-1])
    inputs[0]['plan']['assisted_reviewer_sha256'] = '0'*64
    with pytest.raises(ValueError, match='frozen allocation'):
        allocation.validate_binding(report, design, inputs)
