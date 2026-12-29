"""Counts-only rolling exposure and observed approval efficiency.

This is a descriptive snapshot of retained successful-run history, not
a lifetime counter, approval rate, or matched-budget experiment.
"""
import math

from . import synthesis_yield_history as history

SCHEMA = 'gobshite.synthesis-collection-efficiency.v1'


def _finite(value, low, high):
    return type(value) in (int,float) and math.isfinite(value) and low<=value<=high


def _region():
    return {'live_sources':0, 'sources_with_exposure':0,
            'sources_without_exposure':0, 'invalid_history_sources':0,
            'history_at_sample_cap_sources':0, 'successful_screening_runs':0,
            'screened_seconds':0., 'speech_event_seconds':0., 'retained_clips':0,
            'earliest_run_start_epoch':None, 'latest_run_finish_epoch':None,
            'matched_approved_runs':None, 'observed_matched_approved_seconds':None}


def report(sources, regions, *, now, outcomes=None):
    """Use only active, pin-checked sources and their bounded history.

    None outcomes means incomplete/unavailable corpus feedback. An empty
    mapping means complete feedback, but no currently attributable approval.
    No source identity, transcript, grant or recording is returned.
    """
    if not _finite(now,0,10**11-1):
        raise ValueError('Invalid efficiency observation time')
    result={region:_region() for region in sorted(regions)}
    if outcomes is not None:
        if not isinstance(outcomes,dict) or not set(outcomes)<=set(sources):
            raise ValueError('Outcome sources differ from exposure inventory')
        for out in result.values():
            out['matched_approved_runs']=0
            out['observed_matched_approved_seconds']=0.
    for slot,source in sources.items():
        out=result[source['region']]
        out['live_sources']+=1
        status=source.get('history_status','available')
        if status not in ('available','not-started','invalid'):
            raise ValueError('Unknown exposure history status')
        try:
            if status=='invalid':
                raise ValueError('Unavailable source history')
            rows=[r for r in history.validate(source['history'])
                  if now-history.MAX_AGE<=r['finished_epoch']<=now]
            if any(a['finished_epoch']>b['started_epoch'] for a,b in zip(rows,rows[1:])):
                raise ValueError('Overlapping source runs')
            if status=='not-started' and rows:
                raise ValueError('Unexpected history for unstarted source')
        except (ValueError,TypeError,KeyError):
            out['invalid_history_sources']+=1
            continue
        if not rows:
            out['sources_without_exposure']+=1
            continue
        out['sources_with_exposure']+=1
        out['history_at_sample_cap_sources']+=int(len(rows)==history.MAX_SAMPLES)
        out['successful_screening_runs']+=len(rows)
        exposure=sum(r['screened_seconds'] for r in rows)
        out['screened_seconds']+=exposure
        out['speech_event_seconds']+=sum(r['speech_event_seconds'] for r in rows)
        out['retained_clips']+=sum(r['retained_clips'] for r in rows)
        start=rows[0]['started_epoch']
        finish=rows[-1]['finished_epoch']
        old_start=out['earliest_run_start_epoch']
        old_finish=out['latest_run_finish_epoch']
        out['earliest_run_start_epoch']=start if old_start is None else min(old_start,start)
        out['latest_run_finish_epoch']=finish if old_finish is None else max(old_finish,finish)
        if outcomes is not None and slot in outcomes:
            item=outcomes[slot]
            seconds=item['observed_approved_seconds']
            matched=item['matched_runs']
            if (not _finite(seconds,0,exposure) or type(matched) is not int
                    or not 1<=matched<=len(rows) or seconds<=0
                    or item['historical_runs']!=len(rows)):
                raise ValueError('Approval attribution differs from exposure history')
            out['matched_approved_runs']+=matched
            out['observed_matched_approved_seconds']+=seconds
    for out in result.values():
        seconds=out['screened_seconds']
        approved=out['observed_matched_approved_seconds']
        out['speech_event_fraction']=out['speech_event_seconds']/seconds if seconds else None
        out['retained_clips_per_screened_hour']=3600*out['retained_clips']/seconds if seconds else None
        out['observed_matched_approved_seconds_per_screened_hour']=(
            3600*approved/seconds if seconds and approved is not None else None)
        if not seconds:
            out['matched_approved_runs']=None
            out['observed_matched_approved_seconds']=None
    return {'schema':SCHEMA, 'as_of_epoch':now,
            'scope':'active-sources-retained-successful-run-history',
            'max_history_age_seconds':history.MAX_AGE,
            'max_samples_per_source':history.MAX_SAMPLES,
            'approval_feedback_complete':outcomes is not None,
            'review_effort_measured':False, 'lifetime_totals':False,
            'regions':result, 'training_authorized':False}
