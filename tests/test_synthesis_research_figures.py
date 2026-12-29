"""Synthetic chart staging fixtures; not empirical corpus evidence."""
import copy
import csv
import json
import xml.etree.ElementTree as ET

import pytest

from gobshite import synthesis_research_figures as fig


def coverage():
    row={'live_sources':3,'sources_with_exposure':3,'sources_without_exposure':0,
         'invalid_history_sources':0,'successful_screening_runs':6,
         'screened_seconds':360.,'speech_event_seconds':180.,'retained_clips':30,
         'observed_matched_approved_seconds':72.,'speech_event_fraction':.5,
         'retained_clips_per_screened_hour':300.,
         'observed_matched_approved_seconds_per_screened_hour':720.}
    diversity={'approved_clips':12,'approved_seconds':72.,
               'reviewed_speaker_aliases':{'distinct':5,'effective_count':4.2},
               'source_ids':{'distinct':5,'effective_count':4.8}}
    return {'schema':fig.COVERAGE,'as_of_epoch':1000,
            'efficiency':{'schema':fig.EFFICIENCY,'scope':'active-sources-retained-successful-run-history',
                          'lifetime_totals':False,'training_authorized':False,
                          'approval_feedback_complete':True,'regions':{'north':row}},
            'research_corpus':{'status':'ready','feedback_applied':True,
                               'training_authorized':False,'diversity':{'north':diversity}},
            'private_source':'PRIVATE-DO-NOT-COPY'}


def review():
    arm={'screened_seconds':360.,'observed_approved_seconds':72.,
         'approved_decisions':12,'rejected_decisions':3,'matched_corpus_clips':16,
         'currently_qualified_approved_clips':12,'no_longer_eligible_approved_clips':0,
         'unresolved_at_cutoff':1,'completed_reviews_missing_effort':0,
         'completed_reviews_with_effort':15,'reported_active_review_seconds':300.,
         'review_latency_sum_seconds':1500.,'followup_mature':True,
         'permission_bindings_complete':True,'completed_review_effort_complete':True,
         'approved_seconds_per_screened_hour':720.,
         'approved_seconds_per_reported_completed_review_hour':864.,
         'mean_capture_to_review_seconds':100.}
    return {'schema':fig.FOLLOWUP,'status':'observed','training_authorized':False,
            'rights_checked_at_report_time':True,'causal_effect_established':False,
            'corpus_admission_completeness_established':False,'as_of_epoch':2000,
            'followup_seconds':600,'followup_predeclared':True,
            'arms':{'adaptive':arm,'rotation':copy.deepcopy(arm)},
            'private_runs':[{'run_sha256':'PRIVATE-DO-NOT-COPY'}]}


def write(path,obj):
    path.write_text(json.dumps(obj),encoding='utf-8')
    return path


def test_complete_bundle_deterministic_and_private(tmp_path):
    cov=write(tmp_path/'coverage.json',coverage())
    rev=write(tmp_path/'review.json',review())
    a=fig.build(tmp_path/'a',coverage=cov,review=rev,evidence_class='synthetic')
    b=fig.build(tmp_path/'b',coverage=cov,review=rev,evidence_class='synthetic')
    assert a==b
    assert len(a['assets'])==10
    assert a['release_review_required']
    for path in (tmp_path/'a').iterdir():
        assert path.read_bytes()==(tmp_path/'b'/path.name).read_bytes()
        assert b'PRIVATE-DO-NOT-COPY' not in path.read_bytes()
        if path.suffix=='.svg':
            assert ET.parse(path).getroot().tag.endswith('svg')
            assert 'SYNTHETIC' in path.read_text()
    for asset in a['assets']:
        for name,digest in asset['files'].items():
            assert fig.sha((tmp_path/'a'/name).read_bytes())==digest
    with (tmp_path/'a'/'f-06-approved-yield.csv').open() as stream:
        row,=csv.DictReader(stream)
    assert float(row['value'])==720.
    assert float(row['denominator'])==360.
    assert int(row['sample_count'])==6


def test_missing_and_observed_zero_distinct():
    obj=coverage()
    row=obj['efficiency']['regions']['north']
    row['observed_matched_approved_seconds']=0.
    row['observed_matched_approved_seconds_per_screened_hour']=0.
    assert fig.rolling(obj)[-1]['rows'][0]['value']==0.
    obj['efficiency']['approval_feedback_complete']=False
    row['observed_matched_approved_seconds']=None
    row['observed_matched_approved_seconds_per_screened_hour']=None
    chart=fig.rolling(obj)[-1]
    assert chart['rows'][0]['status']=='unavailable'
    assert 'N/A' in fig.svg(chart,'synthetic')


def test_small_groups_no_values_or_denominators():
    obj=coverage()
    row=obj['efficiency']['regions']['north']
    row.update(live_sources=1,sources_with_exposure=1)
    obj['research_corpus']['diversity']['north']['source_ids'].update(distinct=2,effective_count=1.5)
    for chart in fig.rolling(obj)+fig.diversity(obj):
        row,=chart['rows']
        assert row['status']=='withheld-small-group'
        assert all(row[k] is None for k in ('value','numerator','denominator','sample_count'))


def test_small_arm_suppresses_both_arms():
    obj=review()
    row=obj['arms']['rotation']
    row.update(approved_decisions=2,rejected_decisions=1,matched_corpus_clips=4,
               currently_qualified_approved_clips=2,completed_reviews_with_effort=3,
               observed_approved_seconds=12.,reported_active_review_seconds=60.,
               review_latency_sum_seconds=300.,approved_seconds_per_screened_hour=120.,
               approved_seconds_per_reported_completed_review_hour=720.)
    for chart in fig.followup(obj):
        assert all(r['status']=='withheld-small-group' and r['value'] is None for r in chart['rows'])


def test_incomplete_effort_and_horizon():
    obj=review()
    row=obj['arms']['adaptive']
    row.update(completed_reviews_missing_effort=1,completed_reviews_with_effort=14,
               completed_review_effort_complete=False,
               approved_seconds_per_reported_completed_review_hour=None)
    assert fig.followup(obj)[1]['rows'][0]['value'] is None
    row.update(followup_mature=False,approved_seconds_per_screened_hour=None)
    obj['status']='incomplete-followup'
    assert all(r['value'] is None for chart in fig.followup(obj) for r in chart['rows'])


def test_inconsistent_report_refused():
    obj=coverage()
    obj['efficiency']['regions']['north']['retained_clips_per_screened_hour']=100.
    with pytest.raises(ValueError,match='rate'):
        fig.rolling(obj)
    obj=review()
    obj['arms']['adaptive']['screened_seconds']=720.
    obj['arms']['adaptive']['approved_seconds_per_screened_hour']=360.
    with pytest.raises(ValueError,match='Unequal'):
        fig.followup(obj)


def test_duplicate_json_existing_output_and_no_data(tmp_path):
    path=tmp_path/'duplicate.json'
    path.write_text('{"schema":"a","schema":"b"}')
    with pytest.raises(ValueError,match='Duplicate'):
        fig.read_report(path)
    cov=write(tmp_path/'coverage.json',coverage())
    with pytest.raises(ValueError,match='new canonical'):
        fig.build(tmp_path,coverage=cov,evidence_class='synthetic')
    obj={'schema':fig.FOLLOWUP,'training_authorized':False,'status':'screening-incomplete'}
    rev=write(tmp_path/'review.json',obj)
    out=tmp_path/'missing'
    with pytest.raises(ValueError,match='No available'):
        fig.build(out,review=rev,evidence_class='synthetic')
    assert not out.exists()


def test_evidence_class_required(tmp_path):
    cov=write(tmp_path/'coverage.json',coverage())
    with pytest.raises(ValueError,match='evidence class'):
        fig.build(tmp_path/'out',coverage=cov,evidence_class='verified')
