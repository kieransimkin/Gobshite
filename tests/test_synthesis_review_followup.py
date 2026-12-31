"""Synthetic prospective review follow-up, not live research evidence."""
import pytest

from gobshite import synthesis_review_followup as follow
from gobshite import synthesis_collection_observations as obs

A,B,C,D,E,F,G=('a'*64,'b'*64,'c'*64,'d'*64,'e'*64,'f'*64,'1'*64)
NOW=1000


def run(arm,start,*,bound=True):
    body={'schema':obs.SCHEMA,
          **obs.context(A if arm=='adaptive' else B,C,E,'north',
                        {'id':D,'arm':arm,'screened_budget_seconds':30}),
          'config_sha256':F,'started_epoch':start,'finished_epoch':start+10,
          'status':'waiting','counts':{'status':'time-limit','screened_seconds':30.,
          'speech_event_seconds':15.,'retained_clips':2},'training_authorized':False}
    if bound:
        body['collection_permission_sha256']=G
    return body


def item(i,received=105,*,decision='approved',review=130,active=20.,seconds=6.,eligible=True,grant=G):
    return {'clip_id':f'{i:064x}','attribution':{'analysis_policy_sha256':F,
            'collection_permission_sha256':grant,'received_epoch':received},
            'seconds':seconds,'decision':decision,'reviewed_epoch':review,
            'active_review_seconds':active,'currently_qualified':eligible}


def report(items,rows=None,now=NOW):
    return follow.summarise([run('adaptive',100),run('rotation',200)] if rows is None else rows,
                            items,A,B,now=now,followup_seconds=60)


def test_review_effort_and_latency_are_distinct():
    result=report([item(1),item(2,decision='rejected',review=150,active=40.,eligible=False),
                   item(3,received=205,review=230,active=30.,seconds=3.)])
    a=result['arms']['adaptive']
    assert result['status']=='observed'
    assert a['approved_decisions']==1 and a['rejected_decisions']==1
    assert a['reported_active_review_seconds']==60.
    assert a['mean_capture_to_review_seconds']==35.
    assert a['approved_seconds_per_screened_hour']==720.
    assert a['approved_seconds_per_reported_completed_review_hour']==360.
    assert result['approved_seconds_per_screened_hour_difference']==360.
    assert a['target_regions']['north']['matched_corpus_clips']==2
    assert len(result['private_runs'])==2
    assert not result['training_authorized']
    assert not result['corpus_admission_completeness_established']


def test_missing_labour_is_unknown_not_zero():
    a=report([item(1,active=None)])['arms']['adaptive']
    assert a['completed_reviews_missing_effort']==1
    assert a['approved_seconds_per_reported_completed_review_hour'] is None
    assert a['approved_seconds_per_screened_hour']==720.


def test_late_pending_and_revoked_approval_are_distinct():
    a=report([item(1,eligible=False),
              item(2,decision='pending',review=None,active=None,eligible=False),
              item(3,review=180)])['arms']['adaptive']
    assert a['approved_decisions']==1
    assert a['no_longer_eligible_approved_clips']==1
    assert a['unresolved_at_cutoff']==2
    assert a['observed_approved_seconds']==0.
    assert a['reported_active_review_seconds']==20.


def test_immature_or_legacy_exposure_has_no_comparison():
    result=report([item(1)],now=240)
    assert result['status']=='incomplete-followup'
    assert result['arms']['rotation']['approved_seconds_per_screened_hour'] is None
    result=report([item(1)],rows=[run('adaptive',100,bound=False),run('rotation',200)])
    assert result['unbound_legacy_corpus_clips']==1
    assert result['arms']['adaptive']['approved_seconds_per_screened_hour'] is None


def test_pins_and_ambiguity_and_capped_credit():
    rows=[run('adaptive',100),run('rotation',200)]
    other={**run('adaptive',102),'plan_sha256':'2'*64}
    result=report([item(1),item(2,grant='3'*64)],rows=[*rows,other])
    assert result['ambiguous_corpus_clips']==1
    assert result['unmatched_corpus_clips']==1
    assert result['arms']['adaptive']['matched_corpus_clips']==0
    assert report([item(1,seconds=60.)])['arms']['adaptive']['observed_approved_seconds']==30.


@pytest.mark.parametrize('bad',[False,0,-1,float('nan'),86401])
def test_invalid_review_effort_refused(bad):
    with pytest.raises(ValueError,match='effort'):
        report([item(1,active=bad)])


def test_duplicate_clip_and_inconsistent_decision_refused():
    with pytest.raises(ValueError,match='Duplicate'):
        report([item(1),item(1)])
    with pytest.raises(ValueError,match='approval status'):
        report([item(1,decision='rejected')])
    with pytest.raises(ValueError,match='Review time'):
        report([item(1,review=99)])


def test_predeclared_horizon_is_enforced():
    rows=[run('adaptive',100),run('rotation',200)]
    for row in rows:
        row['study']['review_followup_seconds']=60
    assert report([item(1)],rows=rows)['followup_predeclared']
    with pytest.raises(ValueError,match='predeclared'):
        follow.summarise(rows,[item(1)],A,B,now=NOW,followup_seconds=120)
    rows[1]['study']['review_followup_seconds']=120
    with pytest.raises(ValueError,match='configuration'):
        report([item(1)],rows=rows)


# Reuse the scheduled research transfer fixture, with actual SQLite rows
# and the ordinary corpus review/export boundary.
from test_synthesis_pending import configured
from test_synthesis_schedule import setup
from test_synthesis_research_handoff import setup_research
from test_synthesis_corpus import approve


def test_readonly_corpus_scan_and_revocation(configured):
    from contextlib import closing
    from datetime import datetime, timezone
    import sqlite3
    from gobshite import synthesis_handoff as handoff
    from gobshite import synthesis_qualification as q

    spool,key,_,corpus,review,args,_=setup_research(configured)
    ids=handoff.transfer_research(spool,key,corpus,review,**args)
    approve(corpus,ids[0],active_review_seconds=27.)
    def read():
        with closing(sqlite3.connect(corpus.path.as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row
            db.execute('BEGIN')
            return list(follow.corpus_items(db,args['qualification_report'],
                                          args['qualification_sha256'],
                                          now=datetime.now(timezone.utc).timestamp()))
    items=read()
    assert len(items)==1
    assert items[0]['currently_qualified']
    assert items[0]['active_review_seconds']==27.
    assert items[0]['attribution']['analysis_policy_sha256']==args['expected_analysis_policy']
    assert items[0]['attribution']['collection_permission_sha256']==spool.pin
    corpus.revoke(args['grant_id'])
    item_after,=read()
    assert item_after['decision']=='approved'
    assert not item_after['currently_qualified']
    assert item_after['active_review_seconds']==27.
