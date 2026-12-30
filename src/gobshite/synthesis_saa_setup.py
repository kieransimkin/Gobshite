"""Private two-stage workbench preparation for a frozen allocation."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

from . import synthesis_saa_allocation as allocation
from . import synthesis_saa_annotator as ui
from . import synthesis_saa_counterbalance as counter
from . import synthesis_saa_effort as effort
from . import synthesis_saa_navigation as nav
from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

CONFIG = 'gobshite.saa-study-setup.v1'
REFERENCE = 'gobshite.saa-reference-stage.v1'
ARMS = 'gobshite.saa-arm-stage.v1'
PINS = ('allocation_sha256', 'reference_reviewer_sha256',
        'navigation_model_sha256', 'navigation_settings_sha256', *counter.PROTOCOLS)


def check(root, prepared, allocation_report, config, config_pin):
    root = saa.local(root, True)
    if (not isinstance(config, dict) or set(config) != {'schema', 'evidence_class', *PINS}
            or config['schema'] != CONFIG or config['evidence_class'] not in ui.EVIDENCE_CLASSES
            or q.digest(config) != q.sha(config_pin)):
        raise ValueError('Require pinned study setup')
    for k in PINS:
        q.sha(config[k])
    if len({config[k] for k in counter.PROTOCOLS}) != 3:
        raise ValueError('Require three distinct protocols')
    if len(prepared) != 2 or q.digest(allocation_report) != config['allocation_sha256']:
        raise ValueError('Allocation differs from study setup')
    if not isinstance(allocation_report.get('batches'), list) or len(allocation_report['batches']) != 2:
        raise ValueError('Require two allocated batches')
    batches = []
    for p, record in zip(prepared, allocation_report['batches']):
        plan = {k: q.sha(record[k]) for k in counter.REVIEWERS}
        if config['reference_reviewer_sha256'] in plan.values():
            raise ValueError('Reference reviewer must be distinct from both arms')
        batches.append({'prepared': p, 'plan': plan})
    allocation.validate_binding(allocation_report,
                                {'allocation_evidence_sha256': config['allocation_sha256']}, batches)
    if (tuple(batches[0]['plan'][k] for k in counter.REVIEWERS)
            != tuple(batches[1]['plan'][k] for k in reversed(counter.REVIEWERS))
            or batches[0]['plan'][counter.REVIEWERS[0]] == batches[0]['plan'][counter.REVIEWERS[1]]):
        raise ValueError('Require swapped distinct reviewer assignments')
    if prepared[0]['schema'] != prepared[1]['schema']:
        raise ValueError('Require common benchmark')
    for key in counter.IDENTITIES:
        sets = [{q.sha(row[key]) for row in p['items']} for p in prepared]
        if sets[0] & sets[1] or any(len(s) != len(p['items']) for s, p in zip(sets, prepared)):
            raise ValueError('Overlapping or repeated allocated identities')
    for p in prepared:
        for row in p['items']:
            saa.recheck(root, row)
    return batches


def destination(root, path):
    path = Path(path)
    if (not path.is_absolute() or path.resolve() != path or path.exists()
            or path.is_symlink() or not path.parent.is_dir()
            or path.is_relative_to(root) or root.is_relative_to(path)):
        raise ValueError('Require new private output outside archive')
    return path


def reference_record(prepared, config, config_pin):
    hashes = []
    for p in prepared:
        html = ui.page(p, config['reference_protocol_sha256'], config['evidence_class'])
        hashes.append(hashlib.sha256(html.encode('utf-8')).hexdigest())
    return {'schema': REFERENCE, 'setup_sha256': config_pin,
            'allocation_sha256': config['allocation_sha256'],
            'prepared_sha256s': [q.digest(p) for p in prepared],
            'page_sha256s': hashes, 'training_authorized': False}


def reference_stage(root, prepared, allocation_report, config, output, *, config_pin):
    root = saa.local(root, True)
    output = destination(root, output)
    check(root, prepared, allocation_report, config, config_pin)
    record = reference_record(prepared, config, config_pin)
    output.mkdir(mode=0o700)
    try:
        for i, p in enumerate(prepared, 1):
            path = output / f'batch-{i}-reference.html'
            ui.write_page(root, p, config['reference_protocol_sha256'],
                          config['evidence_class'], path)
            if hashlib.sha256(path.read_bytes()).hexdigest() != record['page_sha256s'][i-1]:
                raise ValueError('Reference workbench changed during setup')
        saa.write_new(output / 'reference-stage.json', record)
    except BaseException:
        shutil.rmtree(output)
        raise
    return record


def arm_stage(root, prepared, allocation_report, config, reference_record_doc,
              reviews, hints, independence, output, *, config_pin, reference_pin):
    root = saa.local(root, True)
    output = destination(root, output)
    batches = check(root, prepared, allocation_report, config, config_pin)
    if (q.digest(reference_record_doc) != q.sha(reference_pin)
            or reference_record_doc != reference_record(prepared, config, config_pin)):
        raise ValueError('Reference stage differs from frozen setup or workbench')
    if not all(len(v) == 2 for v in (reviews, hints, independence)):
        raise ValueError('Require two complete reference reviews, hints and independence pins')
    for i, batch in enumerate(batches):
        p, review, hint = prepared[i], reviews[i], hints[i]
        if ui.assistance(review) is not None:
            raise ValueError('Reference review must be unaided')
        ref = ui.finalise(p, review, config['reference_protocol_sha256'], config['evidence_class'])
        nav.validate(p, hint, config['assisted_protocol_sha256'], config['evidence_class'])
        if (hint['model_fingerprint'] != config['navigation_model_sha256']
                or hint['settings_sha256'] != config['navigation_settings_sha256']):
            raise ValueError('Navigation differs from frozen setup')
        plan = {'schema': effort.PLAN, 'evidence_class': config['evidence_class'],
                'prepared_sha256': q.digest(p),
                **{k: config[k] for k in counter.PROTOCOLS}, **batch['plan'],
                'navigation_hints_sha256': q.digest(hint),
                'reference_annotations_sha256': q.digest(ref),
                'reference_independence_sha256': q.sha(independence[i]),
                'design_evidence_sha256': config_pin}
        batch.update(plan=plan, hints=hint, reference=ref)
    design = {'schema': counter.DESIGN, 'batch_plan_sha256s': [q.digest(b['plan']) for b in batches],
              'allocation_evidence_sha256': config['allocation_sha256']}
    counter.validate_design(design, q.digest(design), batches)
    allocation.validate_binding(allocation_report, design, batches)
    record = {'schema': ARMS, 'setup_sha256': config_pin, 'reference_stage_sha256': reference_pin,
              'design_sha256': q.digest(design), 'batch_plan_sha256s': design['batch_plan_sha256s'],
              'page_sha256s': {}, 'independence_verified': False, 'training_authorized': False}
    output.mkdir(mode=0o700)
    try:
        operator = output / 'operator'
        operator.mkdir(mode=0o700)
        for name in ('reviewer-a', 'reviewer-b'):
            (output / name).mkdir(mode=0o700)
        saa.write_new(operator / 'design.json', design)
        for i, b in enumerate(batches, 1):
            saa.write_new(operator / f'batch-{i}-plan.json', b['plan'])
            saa.write_new(operator / f'batch-{i}-reference.json', b['reference'])
            for arm in ('assisted', 'unaided'):
                reviewer = 'a' if (i == 1) == (arm == 'assisted') else 'b'
                relative = f'reviewer-{reviewer}/batch-{i}-{arm}.html'
                path = output / relative
                ui.write_page(root, b['prepared'], b['plan'][arm+'_protocol_sha256'],
                              config['evidence_class'], path,
                              hints=b['hints'] if arm == 'assisted' else None,
                              measure_effort=True)
                record['page_sha256s'][relative] = hashlib.sha256(path.read_bytes()).hexdigest()
        saa.write_new(operator / 'arm-stage.json', record)
    except BaseException:
        shutil.rmtree(output)
        raise
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='stage', required=True)
    for name in ('reference', 'arms'):
        p = sub.add_parser(name)
        for field in ('root', 'allocation', 'config', 'output'):
            p.add_argument('--'+field, type=Path, required=True)
        p.add_argument('--prepared', type=Path, nargs=2, required=True)
        p.add_argument('--config-sha256', required=True)
        if name == 'arms':
            p.add_argument('--reference-stage', type=Path, required=True)
            p.add_argument('--reference-stage-sha256', required=True)
            p.add_argument('--reviews', type=Path, nargs=2, required=True)
            p.add_argument('--hints', type=Path, nargs=2, required=True)
            p.add_argument('--independence-sha256', nargs=2, required=True)
    args = parser.parse_args()
    prepared = [qual.local_json(p) for p in args.prepared]
    report, config = qual.local_json(args.allocation), qual.local_json(args.config)
    if args.stage == 'reference':
        result = reference_stage(args.root, prepared, report, config, args.output,
                                 config_pin=args.config_sha256)
    else:
        result = arm_stage(args.root, prepared, report, config, qual.local_json(args.reference_stage),
                           [ui.read_review(p) for p in args.reviews],
                           [qual.local_json(p) for p in args.hints], args.independence_sha256,
                           args.output, config_pin=args.config_sha256,
                           reference_pin=args.reference_stage_sha256)
    print(json.dumps({'stage_sha256': q.digest(result),
                      **({'design_sha256': result['design_sha256']} if args.stage == 'arms' else {}),
                      'training_authorized': False}, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
