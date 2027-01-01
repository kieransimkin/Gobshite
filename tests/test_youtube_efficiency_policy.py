"""Synthetic reliability gates and freshness; no live audio."""
import pytest

from gobshite import youtube_efficiency_policy as policy

CHANNEL='UC'+'a'*22
BOUND={'plan_sha256':'a'*64,'inventory_sha256':'b'*64,'qualification_sha256':'c'*64}
NOW=100000.


def snapshot(**changes):
    row=dict(videos=3,reviewed_videos=3,pending=0,approved=8,rejected=2,
             inactive_approved=0,unverified_approved=0,analysed_seconds=600.,
             current_approved_seconds=300.)
    return dict(schema=policy.SCHEMA,**BOUND,as_of_epoch=NOW,status='ready',
        training_authorized=False,audit=dict(schema=policy.AUDIT,complete=True,
        training_authorized=False,cohort='current-inventory-committed-receipts',
        channels={CHANNEL:{**row,**changes}}))


def test_shrunken_bonus_and_cap():
    assert policy.bonuses(snapshot(),BOUND,NOW)=={CHANNEL:500}
    assert policy.bonuses(snapshot(analysed_seconds=1000.,current_approved_seconds=1000.),BOUND,NOW)=={CHANNEL:1250}


@pytest.mark.parametrize('changes',[dict(reviewed_videos=2),dict(approved=7),
    dict(analysed_seconds=599.),dict(pending=1),dict(unverified_approved=1)])
def test_insufficient_evidence_never_steers(changes):
    assert policy.bonuses(snapshot(**changes),BOUND,NOW)=={}


def test_invalid_metrics_fail_closed():
    for change in (dict(current_approved_seconds=601.),dict(approved=True),
                   dict(inactive_approved=9),dict(reviewed_videos=4),
                   dict(analysed_seconds=float('nan'))):
        with pytest.raises(ValueError):
            policy.bonuses(snapshot(**change),BOUND,NOW)


def test_freshness_and_binding():
    report=snapshot()
    assert policy.fresh(report,BOUND,NOW+policy.INTERVAL-1)
    assert not policy.fresh(report,BOUND,NOW+policy.INTERVAL)
    assert policy.bonuses(report,BOUND,NOW-1)=={}
    assert policy.bonuses(report,{**BOUND,'inventory_sha256':'d'*64},NOW)=={}
    assert policy.bonuses(report,{**BOUND,'qualification_sha256':'d'*64},NOW)=={}
    assert policy.bonuses(report,{**BOUND,'plan_sha256':'d'*64},NOW)=={}
    report['audit']['complete']=False
    assert policy.bonuses(report,BOUND,NOW)=={}


def test_retry_throttle_does_not_reuse_positive_evidence():
    report={**snapshot(),'status':'unavailable'}
    assert policy.fresh(report,BOUND,NOW+policy.RETRY-1)
    assert not policy.fresh(report,BOUND,NOW+policy.RETRY)
    assert policy.bonuses(report,BOUND,NOW)=={}


def test_incremental_budget_partial_retries_without_steering():
    report=snapshot()
    report['audit']['complete']=False
    report['audit']['exposure_audit']={'incremental':True,'budget_omitted_videos':1}
    assert policy.fresh(report,BOUND,NOW+policy.RETRY-1)
    assert not policy.fresh(report,BOUND,NOW+policy.RETRY)
    assert policy.bonuses(report,BOUND,NOW)=={}
    report['audit']['exposure_audit']['budget_omitted_videos']=0
    assert policy.fresh(report,BOUND,NOW+policy.RETRY)


def test_corpus_backfill_retries_and_large_completed_cohort():
    report=snapshot(approved=600,rejected=200)
    assert policy.bonuses(report,BOUND,NOW)=={CHANNEL:500}
    report['audit']['complete']=False
    report['audit']['corpus_audit']={'incremental':True,'budget_pending':True}
    assert policy.fresh(report,BOUND,NOW+policy.RETRY-1)
    assert not policy.fresh(report,BOUND,NOW+policy.RETRY)
    assert policy.bonuses(report,BOUND,NOW)=={}
    report['audit']['corpus_audit']['budget_pending']=False
    assert policy.fresh(report,BOUND,NOW+policy.RETRY)
