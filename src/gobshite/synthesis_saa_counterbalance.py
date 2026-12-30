"""Two-batch reviewer counterbalance for private annotation-effort studies."""
import argparse
import json
from pathlib import Path
from statistics import mean

from . import synthesis_saa_effort as effort
from . import synthesis_saa_allocation as allocation
from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

DESIGN = 'gobshite.saa-counterbalance-plan.v1'
REPORT = 'gobshite.saa-counterbalance-report.v1'
PROTOCOLS = ('assisted_protocol_sha256', 'unaided_protocol_sha256',
             'reference_protocol_sha256')
REVIEWERS = ('assisted_reviewer_sha256', 'unaided_reviewer_sha256')
IDENTITIES = ('source_group_sha256', 'source_audio_sha256', 'pcm_sha256')


def validate_design(design, pin, batches):
    if (not isinstance(design, dict) or set(design) !=
            {'schema', 'batch_plan_sha256s', 'allocation_evidence_sha256'}
            or design['schema'] != DESIGN or q.digest(design) != q.sha(pin)):
        raise ValueError('Counterbalance design differs from frozen pin')
    q.sha(design['allocation_evidence_sha256'])
    if len(batches) != 2:
        raise ValueError('Exactly two ordered batches required')
    pins = [q.digest(b['plan']) for b in batches]
    if design['batch_plan_sha256s'] != pins or len(set(pins)) != 2:
        raise ValueError('Require two distinct pinned batch plans in order')
    a, b = batches
    pa, pb = a['plan'], b['plan']
    for batch, plan_pin in zip(batches, pins):
        effort.validate_plan(batch['prepared'], batch['plan'], plan_pin)
        saa.task_index(batch['prepared'])
    if tuple(pa[k] for k in REVIEWERS) != tuple(pb[k] for k in reversed(REVIEWERS)):
        raise ValueError('The same two reviewer bindings must swap arms')
    if (pa['evidence_class'] != pb['evidence_class']
            or any(pa[k] != pb[k] for k in PROTOCOLS)
            or a['prepared']['schema'] != b['prepared']['schema']):
        raise ValueError('Require common benchmark, protocols and evidence class')
    if pa['design_evidence_sha256'] != pb['design_evidence_sha256']:
        raise ValueError('Require common study design evidence')
    for key in ('model_fingerprint', 'settings_sha256'):
        if a['hints'][key] != b['hints'][key]:
            raise ValueError('Require common navigation model and settings')
    for key in IDENTITIES:
        left = {q.sha(row[key]) for row in a['prepared']['items']}
        right = {q.sha(row[key]) for row in b['prepared']['items']}
        if len(left) != len(a['prepared']['items']) or len(right) != len(b['prepared']['items']):
            raise ValueError('Repeated within-batch identity: ' + key)
        if left & right:
            raise ValueError('Overlapping batch identity: ' + key)
    return pins


def compare(design, *, design_pin, batches, allocation_report=None):
    pins = validate_design(design, design_pin, batches)
    allocation_pin = (allocation.validate_binding(allocation_report, design, batches)
                      if allocation_report is not None else None)
    reports = [effort.compare(b['prepared'], b['plan'], plan_pin=pin,
                              hints=b['hints'], reference=b['reference'],
                              assisted=b['assisted'], unaided=b['unaided'])
               for b, pin in zip(batches, pins)]
    metrics = {}
    for family in reports[0]['metrics']:
        rows = [r['metrics'][family] for r in reports]
        effects = [r['mean_group_weighted_unaided_minus_assisted_seconds']
                   for r in rows]
        complete = all(r['paired_timed_tasks'] == r['scheduled_tasks'] for r in rows)
        # Equal batch weights maintain the planned reviewer balance, rather
        # than letting the larger batch dominate. Do not impute missing times.
        metrics[family] = {
            'scheduled_tasks': sum(r['scheduled_tasks'] for r in rows),
            'paired_timed_tasks': sum(r['paired_timed_tasks'] for r in rows),
            'source_groups': sum(r['source_groups'] for r in rows),
            'paired_timed_groups': sum(r['paired_timed_groups'] for r in rows),
            'batch_effects_seconds': effects,
            'complete_paired_timing': complete,
            'equal_batch_weighted_complete_contrast_seconds':
                mean(effects) if complete and all(v is not None for v in effects) else None,
        }
    return {'schema': REPORT, 'design_sha256': q.sha(design_pin),
            'batch_report_sha256s': [q.digest(r) for r in reports],
            'batch_reports': reports, 'metrics': metrics,
            **({'allocation_sha256': allocation_pin} if allocation_pin else {}),
            'evidence_class': reports[0]['evidence_class'],
            'declared_reviewer_counterbalance': True,
            'independence_verified': False, 'timing_verified': False,
            'causal_effect_established': False, 'training_authorized': False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--design', type=Path, required=True)
    p.add_argument('--design-sha256', required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--allocation', type=Path,
                   help='Verify a generated frozen allocation report against both batches')
    for name in ('root', 'prepared', 'plan', 'hints', 'reference', 'assisted', 'unaided'):
        p.add_argument('--' + name, type=Path, nargs=2, required=True,
                       metavar=('FIRST', 'SECOND'))
    args = p.parse_args()
    batches = []
    for i in range(2):
        root = saa.local(args.root[i], True)
        if args.output.resolve().is_relative_to(root):
            raise ValueError('Keep private report outside either archive')
        batch = {name: qual.local_json(getattr(args, name)[i])
                 for name in ('prepared', 'plan', 'hints', 'reference', 'assisted', 'unaided')}
        saa.task_index(batch['prepared'])
        for item in batch['prepared']['items']:
            saa.recheck(root, item)
        batches.append(batch)
    result = compare(qual.local_json(args.design), design_pin=args.design_sha256,
                     batches=batches,
                     allocation_report=qual.local_json(args.allocation) if args.allocation else None)
    saa.write_new(args.output, result)
    print(json.dumps({'report_sha256': q.digest(result),
                      'overall': result['metrics']['overall']}, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
