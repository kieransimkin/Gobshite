"""Validate staged reviewer submissions and privately finish an annotation study."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

from . import synthesis_saa_allocation as allocation
from . import synthesis_saa_annotator as ui
from . import synthesis_saa_counterbalance as counter
from . import synthesis_saa_effort as effort
from . import synthesis_saa_figures as figures
from . import synthesis_saa_navigation as nav
from . import synthesis_saa_reference as saa
from . import synthesis_saa_setup as setup
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

SUBMISSIONS = 'gobshite.saa-submissions.v1'
STATUS = 'gobshite.saa-intake-status.v1'
RESULT = 'gobshite.saa-completion.v1'
SLOTS = tuple(f'batch-{i}-{arm}' for i in (1, 2) for arm in ('assisted', 'unaided'))


def load_study(root, stage, prepared, hints, allocation_report, *, stage_pin):
    root, stage = saa.local(root, True), saa.local(stage, True)
    if stage.is_relative_to(root) or root.is_relative_to(stage):
        raise ValueError('Keep staged pages and archive separate')
    operator = saa.local(stage / 'operator', True)
    record = qual.local_json(operator / 'arm-stage.json')
    if (not isinstance(record, dict) or record.get('schema') != setup.ARMS
            or q.digest(record) != q.sha(stage_pin)
            or record.get('training_authorized') is not False
            or record.get('independence_verified') is not False):
        raise ValueError('Arm stage differs from pinned receipt')
    design = qual.local_json(operator / 'design.json')
    if q.digest(design) != record['design_sha256'] or len(prepared) != 2 or len(hints) != 2:
        raise ValueError('Study design differs from frozen stage')
    pages = {}
    batches = []
    for i, (p, hint) in enumerate(zip(prepared, hints), 1):
        saa.task_index(p)
        for row in p['items']:
            saa.recheck(root, row)
        plan = qual.local_json(operator / f'batch-{i}-plan.json')
        ref = qual.local_json(operator / f'batch-{i}-reference.json')
        effort.validate_plan(p, plan, q.digest(plan))
        if (plan['design_evidence_sha256'] != record['setup_sha256']
                or q.digest(ref) != plan['reference_annotations_sha256']
                or ref.get('annotation_protocol_sha256') != plan['reference_protocol_sha256']
                or ref.get('evidence_class') != plan['evidence_class']
                or q.digest(hint) != plan['navigation_hints_sha256']):
            raise ValueError('Reference or navigation differs from frozen plan')
        saa.annotations(p, ref)
        index = nav.validate(p, hint, plan['assisted_protocol_sha256'], plan['evidence_class'])
        batches.append({'prepared': p, 'plan': plan, 'reference': ref, 'hints': hint,
                        'hint_index': index})
        for arm in ('assisted', 'unaided'):
            reviewer = 'a' if (i == 1) == (arm == 'assisted') else 'b'
            relative = f'reviewer-{reviewer}/batch-{i}-{arm}.html'
            raw = saa.read(saa.local(stage / relative), ui.MAX_REVIEW_BYTES)
            pages[relative] = hashlib.sha256(raw).hexdigest()
    if pages != record['page_sha256s']:
        raise ValueError('Staged workbench bytes differ')
    pins = counter.validate_design(design, record['design_sha256'], batches)
    if pins != record['batch_plan_sha256s']:
        raise ValueError('Batch plans differ from staged receipt')
    allocation.validate_binding(allocation_report, design, batches)
    return record, design, batches


def inspect(inbox, submissions, batches, *, submissions_pin, stage_pin):
    inbox = saa.local(inbox, True)
    if (not isinstance(submissions, dict)
            or set(submissions) != {'schema', 'arm_stage_sha256', 'receipts'}
            or submissions['schema'] != SUBMISSIONS
            or q.digest(submissions) != q.sha(submissions_pin)
            or submissions['arm_stage_sha256'] != stage_pin
            or not isinstance(submissions['receipts'], dict)
            or set(submissions['receipts']) != set(SLOTS)):
        raise ValueError('Require pinned submission inventory for this stage')
    slots = {}
    accepted = {}
    for slot in SLOTS:
        i = int(slot[6]) - 1
        arm = slot.split('-')[-1]
        pin = submissions['receipts'][slot]
        path = inbox / (slot + '.json')
        if pin is None:
            slots[slot] = 'unregistered' if path.exists() or path.is_symlink() else 'missing'
            continue
        q.sha(pin)
        if not path.exists() and not path.is_symlink():
            slots[slot] = 'missing-pinned-file'
            continue
        try:
            doc = ui.read_review(path)
            if q.digest(doc) != pin:
                raise ValueError('Receipt differs from submitted pin')
            b = batches[i]
            effort.receipt(b['prepared'], doc, b['plan'], arm, b['hint_index'])
        except (ValueError, TypeError, KeyError, OSError, IndexError, OverflowError):
            slots[slot] = 'invalid'
            continue
        slots[slot] = 'accepted'
        accepted[slot] = doc
    return {'schema': STATUS, 'arm_stage_sha256': stage_pin,
            'submissions_sha256': submissions_pin, 'slots': slots,
            'accepted_count': len(accepted), 'expected_count': len(SLOTS),
            'ready': len(accepted) == len(SLOTS), 'training_authorized': False}, accepted


def verify_completion(directory, *, completion_pin):
    """Recheck a pinned private completion bundle, not human authorship or consent."""
    directory = saa.local(directory, True)
    expected_files = {'completion.json', 'status.json', 'submissions.json',
                      'counterbalance.json', 'figures'}
    if {p.name for p in directory.iterdir()} != expected_files:
        raise ValueError('Unexpected completion bundle inventory')

    def read_json(path):
        raw = saa.read(saa.local(path), qual.MAX_BYTES)
        def unique(pairs):
            obj = dict(pairs)
            if len(obj) != len(pairs):
                raise ValueError('Repeated completion JSON key')
            return obj
        return json.loads(raw, object_pairs_hook=unique), raw

    result, _ = read_json(directory / 'completion.json')
    if (not isinstance(result, dict) or set(result) != {'schema', 'arm_stage_sha256',
            'submissions_sha256', 'status_sha256', 'report_sha256',
            'figures_manifest_sha256', 'release_review_required', 'training_authorized'}
            or result['schema'] != RESULT or q.digest(result) != q.sha(completion_pin)
            or result['release_review_required'] is not True
            or result['training_authorized'] is not False):
        raise ValueError('Require pinned private completion receipt')
    stage_pin = q.sha(result['arm_stage_sha256'])
    submissions, _ = read_json(directory / 'submissions.json')
    if (not isinstance(submissions, dict) or set(submissions) !=
            {'schema', 'arm_stage_sha256', 'receipts'}
            or submissions['schema'] != SUBMISSIONS or submissions['arm_stage_sha256'] != stage_pin
            or q.digest(submissions) != q.sha(result['submissions_sha256'])
            or not isinstance(submissions['receipts'], dict)
            or set(submissions['receipts']) != set(SLOTS)):
        raise ValueError('Completion submission inventory differs')
    receipts = {slot: q.sha(pin) for slot, pin in submissions['receipts'].items()}
    if len(set(receipts.values())) != len(SLOTS):
        raise ValueError('Repeated completion receipt pin')
    status, _ = read_json(directory / 'status.json')
    expected_status = {'schema': STATUS, 'arm_stage_sha256': stage_pin,
                       'submissions_sha256': result['submissions_sha256'],
                       'slots': dict.fromkeys(SLOTS, 'accepted'), 'accepted_count': len(SLOTS),
                       'expected_count': len(SLOTS), 'ready': True, 'training_authorized': False}
    if (q.digest(status) != q.digest(expected_status)
            or q.digest(status) != q.sha(result['status_sha256'])):
        raise ValueError('Completion status differs')
    report, report_raw = read_json(directory / 'counterbalance.json')
    report_pin = q.sha(result['report_sha256'])
    figures.rows(report, report_pin)
    for i, batch in enumerate(report['batch_reports'], 1):
        for arm in ('assisted', 'unaided'):
            if batch[arm + '_receipt_sha256'] != receipts[f'batch-{i}-{arm}']:
                raise ValueError('Completion report receipt differs from submitted pin')
    figure_dir = saa.local(directory / 'figures', True)
    manifest, _ = read_json(figure_dir / 'manifest.json')
    expected_assets = {metric + suffix for metric in
                       ('timing-contrast', 'paired-coverage', 'reference-label-match')
                       for suffix in ('.csv', '.svg')}
    if (not isinstance(manifest, dict) or manifest.get('schema') != figures.OUTPUT
            or q.digest(manifest) != q.sha(result['figures_manifest_sha256'])
            or manifest.get('report_sha256') != report_pin
            or manifest.get('report_file_sha256') != hashlib.sha256(report_raw).hexdigest()
            or manifest.get('evidence_class') != report['evidence_class']
            or manifest.get('release_review_required') is not True
            or manifest.get('training_authorized') is not False
            or not isinstance(manifest.get('assets'), dict)
            or set(manifest['assets']) != expected_assets
            or {p.name for p in figure_dir.iterdir()} != expected_assets | {'manifest.json'}):
        raise ValueError('Completion figure manifest or inventory differs')
    for field in ('generator_sha256', 'helper_sha256'):
        q.sha(manifest[field])
    for name, pin in manifest['assets'].items():
        raw = saa.read(saa.local(figure_dir / name), qual.MAX_BYTES)
        if hashlib.sha256(raw).hexdigest() != q.sha(pin):
            raise ValueError('Completion figure asset differs: ' + name)
    return result


def run(root, stage, inbox, prepared, hints, allocation_report, submissions, *,
        stage_pin, submissions_pin, output=None):
    root, stage, inbox = (saa.local(p, True) for p in (root, stage, inbox))
    if any(a.is_relative_to(b) or b.is_relative_to(a)
           for a, b in ((root, inbox), (stage, inbox))):
        raise ValueError('Keep receipt inbox, archive and stage separate')
    _, design, batches = load_study(root, stage, prepared, hints, allocation_report,
                                    stage_pin=stage_pin)
    status, accepted = inspect(inbox, submissions, batches,
                               submissions_pin=submissions_pin, stage_pin=stage_pin)
    if output is None or not status['ready']:
        return status
    output = setup.destination(root, output)
    if any(output.is_relative_to(p) or p.is_relative_to(output) for p in (stage, inbox)):
        raise ValueError('Keep completion outputs outside protected inputs')
    for i, batch in enumerate(batches, 1):
        for arm in ('assisted', 'unaided'):
            batch[arm] = accepted[f'batch-{i}-{arm}']
    report = counter.compare(design, design_pin=q.digest(design), batches=batches,
                             allocation_report=allocation_report)
    output.mkdir(mode=0o700)
    try:
        saa.write_new(output / 'status.json', status)
        saa.write_new(output / 'submissions.json', submissions)
        saa.write_new(output / 'counterbalance.json', report)
        manifest = figures.build(output / 'counterbalance.json', output / 'figures',
                                 report_pin=q.digest(report))
        result = {'schema': RESULT, 'arm_stage_sha256': stage_pin,
                  'submissions_sha256': submissions_pin, 'status_sha256': q.digest(status),
                  'report_sha256': q.digest(report), 'figures_manifest_sha256': q.digest(manifest),
                  'release_review_required': True, 'training_authorized': False}
        saa.write_new(output / 'completion.json', result)
        verify_completion(output, completion_pin=q.digest(result))
    except BaseException:
        shutil.rmtree(output)
        raise
    return result


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == 'verify':
        p = argparse.ArgumentParser(description='Verify a pinned private study completion bundle')
        p.add_argument('--directory', type=Path, required=True)
        p.add_argument('--completion-sha256', required=True)
        args = p.parse_args(argv[1:])
        result = verify_completion(args.directory, completion_pin=args.completion_sha256)
        print(json.dumps(result, sort_keys=True))
        return 0
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'stage', 'inbox', 'allocation', 'submissions'):
        p.add_argument('--' + name, type=Path, required=True)
    for name in ('prepared', 'hints'):
        p.add_argument('--' + name, type=Path, nargs=2, required=True)
    p.add_argument('--stage-sha256', required=True)
    p.add_argument('--submissions-sha256', required=True)
    p.add_argument('--output', type=Path)
    args = p.parse_args(argv)
    result = run(args.root, args.stage, args.inbox,
                 [qual.local_json(x) for x in args.prepared],
                 [qual.local_json(x) for x in args.hints],
                 qual.local_json(args.allocation), qual.local_json(args.submissions),
                 stage_pin=args.stage_sha256, submissions_pin=args.submissions_sha256,
                 output=args.output)
    print(json.dumps(result, sort_keys=True))
    return 2 if result['schema'] == STATUS and not result['ready'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
