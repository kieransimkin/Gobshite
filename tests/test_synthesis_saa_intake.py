"""Synthetic integration of staged workbench receipt intake and analysis."""
import copy
import json

import pytest

from gobshite import synthesis_saa_intake as intake
from gobshite import synthesis_saa_setup as setup
from gobshite import synthesis_saa_effort as effort
from gobshite import synthesis_qualification as q
from test_synthesis_saa_setup import inputs
from test_synthesis_saa_allocation import inventory
from test_synthesis_saa_reference import reference


@pytest.fixture
def study(inventory, tmp_path):
    root, prepared, alloc, config, reviews, hints = inputs(inventory)
    ref = setup.reference_stage(root, prepared, alloc, config, tmp_path/'ref',
                                config_pin=q.digest(config))
    stage = tmp_path/'arms'
    record = setup.arm_stage(root, prepared, alloc, config, ref, reviews, hints,
                             ['1'*64, '2'*64], stage, config_pin=q.digest(config),
                             reference_pin=q.digest(ref))
    inbox = tmp_path/'inbox'
    inbox.mkdir()
    submissions = {'schema': intake.SUBMISSIONS, 'arm_stage_sha256': q.digest(record),
                   'receipts': {}}
    for i in range(2):
        for arm in ('assisted', 'unaided'):
            slot = f'batch-{i+1}-{arm}'
            review = copy.deepcopy(reviews[i])
            review['annotation_protocol_sha256'] = config[arm+'_protocol_sha256']
            if arm == 'assisted':
                review['navigation_hints_sha256'] = q.digest(hints[i])
            receipt = {'schema': effort.RECEIPT, 'clock': effort.CLOCK, 'review': review,
                       'tasks': [dict(id=r['id'], family=r['family'],
                                      elapsed_ms=1000 if arm=='assisted' else 2000,
                                      starts=1, hint_uses=0) for r in review['decisions']]}
            (inbox / (slot+'.json')).write_text(json.dumps(receipt), encoding='utf-8')
            submissions['receipts'][slot] = q.digest(receipt)
    return (root, stage, inbox, prepared, hints, alloc, submissions), q.digest(record)


def run(study, output=None):
    args, pin = study
    return intake.run(*args, stage_pin=pin, submissions_pin=q.digest(args[-1]), output=output)


def test_complete_study_produces_report_and_figures(study, tmp_path):
    status = run(study)
    assert status['ready'] and status['accepted_count'] == 4
    out = tmp_path/'complete'
    result = run(study, out)
    assert result['schema'] == intake.RESULT
    assert not result['training_authorized']
    report = json.loads((out/'counterbalance.json').read_text())
    assert q.digest(report) == result['report_sha256']
    assert report['metrics']['overall']['equal_batch_weighted_complete_contrast_seconds'] == 1
    manifest = json.loads((out/'figures/manifest.json').read_text())
    assert len(manifest['assets']) == 6
    assert q.digest(manifest) == result['figures_manifest_sha256']
    assert intake.verify_completion(out, completion_pin=q.digest(result)) == result
    assert intake.main(['verify', '--directory', str(out),
                        '--completion-sha256', q.digest(result)]) == 0
    with pytest.raises(ValueError, match='new private'):
        run(study, out)


def test_missing_unregistered_and_modified_receipts(study, tmp_path):
    args, _ = study
    inbox, submissions = args[2], args[-1]
    (inbox/'batch-1-assisted.json').unlink()
    submissions['receipts']['batch-1-unaided'] = None
    (inbox/'batch-2-assisted.json').write_text('{}')
    out = tmp_path/'incomplete'
    status = run(study, out)
    assert status['slots'] == {
        'batch-1-assisted': 'missing-pinned-file',
        'batch-1-unaided': 'unregistered',
        'batch-2-assisted': 'invalid',
        'batch-2-unaided': 'accepted'}
    assert not status['ready'] and not out.exists()


def test_wrong_arm_receipt_rejected_even_if_repinned(study):
    args, _ = study
    inbox, submissions = args[2], args[-1]
    doc = json.loads((inbox/'batch-1-assisted.json').read_text())
    (inbox/'batch-1-unaided.json').write_text(json.dumps(doc))
    submissions['receipts']['batch-1-unaided'] = q.digest(doc)
    assert run(study)['slots']['batch-1-unaided'] == 'invalid'


def test_changed_staged_page_rejected(study):
    args, _ = study
    page = args[1]/'reviewer-a/batch-1-assisted.html'
    page.write_text('changed')
    with pytest.raises(ValueError, match='workbench bytes'):
        run(study)


@pytest.mark.parametrize('name', [
    'status.json', 'submissions.json', 'counterbalance.json',
    'figures/manifest.json', 'figures/timing-contrast.csv',
    'figures/reference-label-match.svg',
])
def test_completed_bundle_rejects_changed_file(study, tmp_path, name):
    out = tmp_path/'complete'
    result = run(study, out)
    (out/name).write_text('{}', encoding='utf-8')
    with pytest.raises((ValueError, KeyError)):
        intake.verify_completion(out, completion_pin=q.digest(result))


@pytest.mark.parametrize('name', ['extra.json', 'figures/extra.csv'])
def test_completed_bundle_rejects_unexpected_file(study, tmp_path, name):
    out = tmp_path/'complete'
    result = run(study, out)
    (out/name).write_text('extra', encoding='utf-8')
    with pytest.raises(ValueError, match='inventory'):
        intake.verify_completion(out, completion_pin=q.digest(result))


def test_repinned_report_still_requires_original_receipt_bindings(study, tmp_path):
    out = tmp_path/'complete'
    result = run(study, out)
    path = out/'counterbalance.json'
    report = json.loads(path.read_text())
    report['batch_reports'][0]['assisted_receipt_sha256'] = '0'*64
    report['batch_report_sha256s'][0] = q.digest(report['batch_reports'][0])
    path.write_text(json.dumps(report), encoding='utf-8')
    result['report_sha256'] = q.digest(report)
    (out/'completion.json').write_text(json.dumps(result), encoding='utf-8')
    with pytest.raises(ValueError, match='receipt differs'):
        intake.verify_completion(out, completion_pin=q.digest(result))


def test_report_byte_binding_and_duplicate_json(study, tmp_path):
    out = tmp_path/'complete'
    result = run(study, out)
    path = out/'counterbalance.json'
    original = path.read_bytes()
    path.write_bytes(original+b'\n')
    with pytest.raises(ValueError, match='manifest'):
        intake.verify_completion(out, completion_pin=q.digest(result))
    path.write_bytes(original)
    receipt = out/'completion.json'
    receipt.write_text(receipt.read_text().replace('{', '{"schema":"ignored",', 1),
                       encoding='utf-8')
    with pytest.raises(ValueError, match='Repeated completion JSON key'):
        intake.verify_completion(out, completion_pin=q.digest(result))
