"""Freeze and partition a verified private reference inventory before annotation."""
import argparse
import json
from pathlib import Path
import shutil

from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

PLAN = 'gobshite.saa-allocation-plan.v1'
REPORT = 'gobshite.saa-allocation-report.v1'
POLICY = 'sha256-group-rank-alternating-v1'
MIN_GROUPS = 6


def allocate(root, selection, prepared, plan, *, plan_pin):
    root = saa.local(root, True)
    if (not isinstance(plan, dict) or set(plan) !=
            {'schema', 'selection_sha256', 'prepared_sha256', 'seed_sha256',
             'reviewer_a_sha256', 'reviewer_b_sha256'}
            or plan['schema'] != PLAN or q.digest(plan) != q.sha(plan_pin)):
        raise ValueError('Require a frozen allocation plan')
    for key in ('selection_sha256', 'prepared_sha256', 'seed_sha256',
                'reviewer_a_sha256', 'reviewer_b_sha256'):
        q.sha(plan[key])
    if (plan['selection_sha256'] != q.digest(selection)
            or plan['prepared_sha256'] != q.digest(prepared)):
        raise ValueError('Inventory differs from allocation plan')
    if plan['reviewer_a_sha256'] == plan['reviewer_b_sha256']:
        raise ValueError('Require distinct declared reviewers')
    passage, _ = saa.task_index(prepared)
    benchmark = qual.PASSAGE_BENCHMARK if passage else 'goat-v1'
    if saa.prepare(root, selection, benchmark=benchmark) != prepared:
        raise ValueError('Prepared inventory differs from current source bytes')
    items = prepared['items']
    if len(items) < MIN_GROUPS:
        raise ValueError('Require at least six independently declared groups')
    for key in ('source_group_sha256', 'source_audio_sha256', 'pcm_sha256'):
        if len({q.sha(row[key]) for row in items}) != len(items):
            raise ValueError('Require one unique recording per group and audio digest: ' + key)
    # Canonical digest rank is independent of input order and does not use
    # any annotation, acoustic predictions or reviewer outcomes.
    ranked = sorted(items, key=lambda row: (
        q.digest([POLICY, plan['seed_sha256'], row['source_group_sha256']]),
        row['source_group_sha256']))
    original = {row['id']: row for row in selection['items']}
    batches = []
    report = {'schema': REPORT, 'policy': POLICY, 'plan_sha256': plan_pin,
              'input_prepared_sha256': q.digest(prepared), 'batches': [],
              'independence_verified': False, 'randomization_verified': False,
              'training_authorized': False}
    for i in range(2):
        subset = ranked[i::2]
        selected = {**selection, 'items': [original[row['id']] for row in subset]}
        ready = saa.prepare(root, selected, benchmark=benchmark)
        # Rechecking each subset also detects source changes between reads.
        if ready['items'] != subset:
            raise ValueError('Source changed while creating study batches')
        a, u = ('a', 'b') if i == 0 else ('b', 'a')
        report['batches'].append({
            'batch': i + 1, 'selection_sha256': q.digest(selected),
            'prepared_sha256': q.digest(ready),
            'source_groups': len(subset),
            'scheduled_tasks': len(saa.task_index(ready)[1]),
            'unsupported_native_rate_recordings': sum(
                row['status'] == 'unsupported-native-rate' for row in subset),
            'assisted_reviewer_sha256': plan[f'reviewer_{a}_sha256'],
            'unaided_reviewer_sha256': plan[f'reviewer_{u}_sha256']})
        batches.append((selected, ready))
    return report, batches


def build(root, selection, prepared, plan, destination, *, plan_pin):
    root = saa.local(root, True)
    destination = Path(destination)
    if (not destination.is_absolute() or destination.resolve() != destination
            or destination.exists() or destination.is_symlink()
            or not destination.parent.is_dir()
            or destination.is_relative_to(root) or root.is_relative_to(destination)):
        raise ValueError('Require a new private allocation directory outside archive')
    report, batches = allocate(root, selection, prepared, plan, plan_pin=plan_pin)
    destination.mkdir(mode=0o700)
    try:
        saa.write_new(destination / 'plan.json', plan)
        for i, (selected, ready) in enumerate(batches, 1):
            saa.write_new(destination / f'batch-{i}-selection.json', selected)
            saa.write_new(destination / f'batch-{i}-prepared.json', ready)
        saa.write_new(destination / 'allocation.json', report)
    except BaseException:
        shutil.rmtree(destination)
        raise
    return report


def validate_binding(report, design, batches):
    """Check the frozen allocation against the actual comparison inputs.

    This binds operator-supplied allocation evidence, not an independent
    proof of reviewer identity, precommitment or speaker independence.
    """
    if (not isinstance(report, dict) or report.get('schema') != REPORT
            or report.get('policy') != POLICY
            or report.get('training_authorized') is not False
            or report.get('independence_verified') is not False
            or report.get('randomization_verified') is not False
            or q.digest(report) != design['allocation_evidence_sha256']
            or not isinstance(report.get('batches'), list)
            or len(report['batches']) != 2 or len(batches) != 2):
        raise ValueError('Allocation differs from frozen design evidence')
    q.sha(report['plan_sha256'])
    q.sha(report['input_prepared_sha256'])
    for i, (record, batch) in enumerate(zip(report['batches'], batches), 1):
        prepared, plan = batch['prepared'], batch['plan']
        _, tasks = saa.task_index(prepared)
        expected = {
            'batch': i, 'selection_sha256': prepared['selection_sha256'],
            'prepared_sha256': q.digest(prepared),
            'source_groups': len({row['source_group_sha256'] for row in prepared['items']}),
            'scheduled_tasks': len(tasks),
            'unsupported_native_rate_recordings': sum(
                row['status'] == 'unsupported-native-rate' for row in prepared['items']),
            'assisted_reviewer_sha256': plan['assisted_reviewer_sha256'],
            'unaided_reviewer_sha256': plan['unaided_reviewer_sha256']}
        if record != expected:
            raise ValueError('Study batch differs from frozen allocation')
    return q.digest(report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'selection', 'prepared', 'plan', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--plan-sha256', required=True)
    args = parser.parse_args()
    report = build(args.root, qual.local_json(args.selection),
                   qual.local_json(args.prepared), qual.local_json(args.plan),
                   args.output, plan_pin=args.plan_sha256)
    print(json.dumps({'allocation_sha256': q.digest(report),
                      'source_groups': [b['source_groups'] for b in report['batches']],
                      'scheduled_tasks': [b['scheduled_tasks'] for b in report['batches']],
                      'training_authorized': False}, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
