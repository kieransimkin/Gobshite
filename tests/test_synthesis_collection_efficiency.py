"""Synthetic checks for rolling exposure denominators and missing feedback."""
import json

import pytest

from gobshite import synthesis_collection_efficiency as efficiency
from gobshite import synthesis_yield_history as history

NOW=history.MAX_AGE+1000.


def run(start,finish,screened=30.,speech=15.,retained=3):
    return {'started_epoch':start,'finished_epoch':finish,'screened_seconds':screened,
            'speech_event_seconds':speech,'retained_clips':retained}


def source(rows,region='north',status='available'):
    return {'region':region,'history':rows,'history_status':status,
            'grant':'private-grant','policy':'private-policy'}


def report(sources,outcomes=None):
    return efficiency.report(sources,['north','south'],now=NOW,outcomes=outcomes)


def test_pool_exposure_instead_of_averaging_source_rates():
    sources={'private-slot-a':source([run(NOW-100,NOW-90,10.,5.,1)]),
             'private-slot-b':source([run(NOW-80,NOW-10,90.,45.,9)])}
    results=report(sources,{'private-slot-a':{'observed_approved_seconds':5.,
                   'matched_runs':1,'historical_runs':1}})
    north=results['regions']['north']
    assert north['screened_seconds']==100.
    assert north['successful_screening_runs']==2
    assert north['speech_event_fraction']==.5
    assert north['retained_clips_per_screened_hour']==360.
    assert north['observed_matched_approved_seconds_per_screened_hour']==180.
    assert north['earliest_run_start_epoch']==NOW-100
    assert north['latest_run_finish_epoch']==NOW-10
    assert results['approval_feedback_complete']
    assert 'private-' not in json.dumps(results)
    assert not results['training_authorized']
    assert not results['lifetime_totals']
    assert not results['review_effort_measured']


def test_missing_feedback_is_not_zero_matched_approvals():
    sources={'a':source([run(NOW-60,NOW-30)])}
    unknown=report(sources)
    empty=report(sources,{})
    assert not unknown['approval_feedback_complete']
    assert unknown['regions']['north']['observed_matched_approved_seconds'] is None
    assert unknown['regions']['north']['observed_matched_approved_seconds_per_screened_hour'] is None
    assert empty['approval_feedback_complete']
    assert empty['regions']['north']['observed_matched_approved_seconds']==0.
    assert empty['regions']['north']['observed_matched_approved_seconds_per_screened_hour']==0.
    assert empty['regions']['south']['observed_matched_approved_seconds_per_screened_hour'] is None
    assert empty['regions']['south']['observed_matched_approved_seconds'] is None


def test_invalid_and_overlapping_history_does_not_inflate_denominator():
    sources={'a':source([run(NOW-100,NOW-50),run(NOW-90,NOW-40)]),
             'b':source([],status='invalid'),
             'c':source([],status='not-started'),
             'd':source([run(NOW-40,NOW-10)])}
    north=report(sources)['regions']['north']
    assert north['live_sources']==4
    assert north['invalid_history_sources']==2
    assert north['sources_without_exposure']==1
    assert north['sources_with_exposure']==1
    assert north['screened_seconds']==30.


def test_rolling_history_filters_aged_and_future_samples():
    rows=[run(0,1),run(NOW-60,NOW-30),run(NOW+1,NOW+2)]
    north=report({'a':source(rows)})['regions']['north']
    assert north['successful_screening_runs']==1
    assert north['screened_seconds']==30.


def test_sample_cap_is_visible():
    rows=[run(NOW-200+i*2,NOW-199+i*2) for i in range(history.MAX_SAMPLES)]
    north=report({'a':source(rows)})['regions']['north']
    assert north['history_at_sample_cap_sources']==1
    assert north['successful_screening_runs']==history.MAX_SAMPLES


@pytest.mark.parametrize('change',[
    {'observed_approved_seconds':31.},
    {'observed_approved_seconds':float('nan')},
    {'matched_runs':2},
    {'historical_runs':2},
])
def test_inconsistent_approval_attribution_refused(change):
    item={'observed_approved_seconds':10.,'matched_runs':1,'historical_runs':1,**change}
    with pytest.raises(ValueError,match='attribution'):
        report({'a':source([run(NOW-60,NOW-30)])},{'a':item})


def test_unknown_outcome_source_refused():
    with pytest.raises(ValueError,match='inventory'):
        report({'a':source([])},{'other':{}})
