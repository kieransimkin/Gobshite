"""Synthetic review effort and study follow-up, plus private corpus integration."""
from datetime import datetime
import json

import pytest

from gobshite import synthesis_collection_followup as followup
from gobshite import synthesis_review_effort as effort
from gobshite import synthesis_handoff as handoff
from test_synthesis_collection_observations import run, A, B, F
from test_synthesis_corpus import prepare, approve, export_args
from test_synthesis_research_handoff import setup_research
from test_synthesis_pending import configured


def item(received=105, decision='approved', seconds=12., active=True, review_seconds=20.):
    return {'attribution':{'analysis_policy_sha256':F,
                          'collection_permission_sha256':'e'*64,
                          'received_epoch':received},
            'decision':decision,'seconds':seconds,'active_approved':active,
            'reviewed_epoch':300,'review_effort_seconds':review_seconds}


def rows():
    return [run(start=100,screened=60),run('rotation',start=200,screened=60)]


def test_review_effort_includes_rejected_and_caps_approved_credit():
    report=followup.summarize(rows(),A,B,[item(seconds=40),item(seconds=40),
        item(decision='rejected',review_seconds=60),
        item(received=205,seconds=10,active=False)],as_of_epoch=400)
    a,b=report['arms']['adaptive'],report['arms']['rotation']
    assert a['raw_currently_approved_seconds']==80
    assert a['matched_approved_seconds']==60
    assert a['recorded_final_review_seconds']==100
    assert a['observed_approved_seconds_per_screened_hour']==3600
    assert a['approved_seconds_per_recorded_final_review_hour']==2160
    assert a['rejected_clips']==1
    assert b['inactive_approved_clips']==1
    assert b['matched_approved_seconds']==0
    assert not report['full_pipeline_review_effort_measured']
    assert not report['all_retained_clips_followed_up']


def test_missing_effort_and_pending_do_not_become_zero_review_cost():
    report=followup.summarize(rows(),A,B,[item(review_seconds=None),
        item(decision='pending')],as_of_epoch=400)
    a,b=report['arms']['adaptive'],report['arms']['rotation']
    assert a['pending_clips']==1 and a['reviews_without_effort']==1
    assert a['approved_seconds_per_recorded_final_review_hour'] is None
    assert b['approved_seconds_per_recorded_final_review_hour'] is None
    assert b['mean_capture_to_decision_seconds'] is None


def test_competing_runs_and_other_policy_not_attributed():
    competing={**run(start=102,screened=60),'plan_sha256':'1'*64}
    report=followup.summarize(rows()+[competing],A,B,[item(),item(received=500)],
                              as_of_epoch=600)
    assert report['unattributed_qualification_clips']==2
    assert report['arms']['adaptive']['matched_corpus_clips']==0


@pytest.mark.parametrize('seconds',[0,-1,True,float('nan'),float('inf'),86401,'12'])
def test_invalid_active_review_effort(seconds):
    with pytest.raises(ValueError):
        effort.effort(seconds)


def test_review_effort_is_immutable_and_legacy_unknown(tmp_path):
    corpus,block,observation,review,options=prepare(tmp_path.resolve())
    key,=corpus.stage(block,observation,review,**options)
    with pytest.raises(ValueError):
        approve(corpus,key,review_effort_seconds=-1)
    assert corpus.pending()==[key]
    approve(corpus,key,review_effort_seconds=37.5)
    with corpus.tx() as db:
        entry,_=corpus._entry(db,key,options['qualification_report'],options['qualification_sha256'])
    assert effort.read(entry['review'])==37.5
    assert effort.read({'reviewed_utc':entry['review']['reviewed_utc']}) is None
    with pytest.raises(ValueError,match='pending'):
        approve(corpus,key,review_effort_seconds=60)


def test_research_corpus_followup_and_revocation(configured):
    spool,key,_,corpus,review,args,_=setup_research(configured)
    record,_,_=spool.inspect(key)
    received=datetime.fromisoformat(record['capture']['received_utc']).timestamp()
    ledger=[{**run(start=received-5,screened=60),
             'finished_epoch':received,'config_sha256':args['expected_analysis_policy']},
            {**run('rotation',start=received-30,screened=60),
             'finished_epoch':received-20,'config_sha256':args['expected_analysis_policy']}]
    ids=handoff.transfer_research(spool,key,corpus,review,**args)
    options=export_args(args)
    def snapshot():
        return followup.report(corpus,ledger,A,B,**options)['arms']['adaptive']
    assert snapshot()['pending_clips']==1
    approve(corpus,ids[0],review_effort_seconds=45)
    result=snapshot()
    assert result['currently_approved_clips']==1
    assert result['matched_approved_seconds']>0
    assert result['recorded_final_review_seconds']==45
    assert result['matched_final_review_effort_complete']
    corpus.revoke(args['grant_id'])
    result=snapshot()
    assert result['inactive_approved_clips']==1
    assert result['matched_approved_seconds']==0
    assert result['recorded_final_review_seconds']==45
