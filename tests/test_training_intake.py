import pytest

from gobshite import review
from gobshite.geezers import Registry
from gobshite.training_intake import TrainingIntake, filter_snapshot
from gobshite.training_control import TrainingController
from gobshite.cli import build_parser
from test_geezers import NOM, CERT, GRANT, REVIEW, PAIR, args
from test_training_control import Service


def setup_registry(root):
    r = Registry(root/'registry.sqlite')
    r.nominate(**NOM)
    cert = r.certify('fixture',**CERT)
    grant = r.grant(**GRANT)
    s = r.ingest(**args(grant))
    journal = root/'review.sqlite'
    review.init(journal)
    return r,cert,grant,s,journal


def test_pending_speech_and_neutral_proposal_do_not_enter_journal(owned_tmp):
    r,cert,grant,s,journal = setup_registry(owned_tmp)
    bridge = TrainingIntake(r)
    assert bridge.transfer(journal)['added'] == 0
    r.review(s['id'],**REVIEW)
    assert bridge.transfer(journal)['added'] == 0
    assert bridge.status(journal)['next_action'] == 'prepare-reviewed-neutral-counterparts'


def test_reviewed_pair_transfers_once_then_requires_journal_approval(owned_tmp):
    r,cert,grant,s,journal = setup_registry(owned_tmp)
    r.review(s['id'],**REVIEW,**PAIR)
    bridge = TrainingIntake(r)
    assert bridge.transfer(journal)['added'] == 1
    assert bridge.transfer(journal)['duplicates'] == 1
    item = review.entries(journal)[0]
    assert item['status'] == 'pending'
    assert item['original']['provenance']['sample_revision'] == 1
    assert bridge.status(journal)['journal_counts']['pending'] == 1
    review.decide(journal,item['id'],status='approved',reviewer='test',
                  rights='licensed-for-training',rights_note='Verified fixture permission',
                  checks=review.CHECKS)
    svc = Service(owned_tmp)
    svc.geezers = r
    ctl = TrainingController(svc)
    assert len(ctl.snapshot(journal)[1]) == 1
    # Filtering applies even when automatic transfer is disabled.
    assert not ctl.settings()['intake_enabled']
    r.revoke(grant['id'])
    assert ctl.snapshot(journal)[1] == []
    assert bridge.status(journal)['excluded_stale_registry_rows'] == 1
    assert review.entries(journal)[0]['status'] == 'approved'


def test_revision_and_withdrawn_certification_invalidate_import(owned_tmp):
    r,cert,grant,s,journal = setup_registry(owned_tmp)
    r.review(s['id'],**REVIEW,**PAIR)
    bridge = TrainingIntake(r)
    bridge.transfer(journal)
    r.review(s['id'],**{**REVIEW,'expected_revision':1},**PAIR)
    assert filter_snapshot(r,review._snapshot(journal))[0] == []
    assert bridge.transfer(journal)['added'] == 1
    assert len(filter_snapshot(r,review._snapshot(journal))[0]) == 1
    r.withdraw(cert['id'])
    assert filter_snapshot(r,review._snapshot(journal))[0] == []


def test_edited_authentic_transcript_excluded(owned_tmp):
    r,cert,grant,s,journal = setup_registry(owned_tmp)
    r.review(s['id'],**REVIEW,**PAIR)
    TrainingIntake(r).transfer(journal)
    item = review.entries(journal)[0]
    review.decide(journal,item['id'],status='approved',reviewer='test',
                  rights='licensed-for-training',rights_note='Verified fixture permission',
                  output='This plan is a bloody mess.',checks=review.CHECKS)
    assert filter_snapshot(r,review._snapshot(journal))[0] == []


def test_policy_opt_in_and_transfer_without_training(owned_tmp):
    r,cert,grant,s,journal = setup_registry(owned_tmp)
    r.review(s['id'],**REVIEW,**PAIR)
    svc = Service(owned_tmp)
    svc.geezers = r
    ctl = TrainingController(svc)
    ctl.configure({'journal':'review.sqlite','intake_enabled':True})
    assert ctl.tick()['status'] == 'disabled'
    assert review.entries(journal)[0]['status'] == 'pending'
    assert ctl.status()['intake']['journal_counts']['pending'] == 1
    assert build_parser().parse_args(['training','configure','--intake-enabled']).intake_enabled
