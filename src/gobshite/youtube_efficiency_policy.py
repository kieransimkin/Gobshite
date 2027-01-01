"""Conservative positive-only efficiency weighting for established due watches."""
import math
import re

SCHEMA='gobshite.youtube-efficiency-feedback.v1'
AUDIT='gobshite.youtube-publisher-efficiency.v1'
INTERVAL=6*3600
RETRY=900
MIN_EXPOSURE=600
MIN_REVIEWED=10
MIN_REVIEWED_VIDEOS=3
MAX_BONUS=2000


def fresh(snapshot, binding, now):
    if (not isinstance(snapshot,dict) or snapshot.get('schema')!=SCHEMA
            or snapshot.get('training_authorized') is not False
            or any(snapshot.get(k)!=v for k,v in binding.items())):
        return False
    stamp=snapshot.get('as_of_epoch')
    if type(stamp) not in (int,float) or not math.isfinite(stamp):
        return False
    age=now-stamp
    if snapshot.get('status')=='ready':
        audit=snapshot.get('audit')
        exposure=audit.get('exposure_audit') if isinstance(audit,dict) else None
        # Only a budget-limited incremental pass needs rapid continuation.
        more=(isinstance(exposure,dict) and exposure.get('incremental') is True
              and type(exposure.get('budget_omitted_videos')) is int
              and exposure['budget_omitted_videos']>0)
        corpus=audit.get('corpus_audit') if isinstance(audit,dict) else None
        more=more or (isinstance(corpus,dict) and corpus.get('incremental') is True
                      and corpus.get('budget_pending') is True)
        return 0<=age<(RETRY if more else INTERVAL)
    if snapshot.get('status')=='unavailable':
        return 0<=age<RETRY
    return False


def bonuses(snapshot, binding, now):
    """Positive heuristic, not a confidence interval or unbiased yield estimate."""
    if not fresh(snapshot,binding,now) or snapshot.get('status')!='ready':
        return {}
    report=snapshot.get('audit')
    if (not isinstance(report,dict) or report.get('schema')!=AUDIT
            or report.get('complete') is not True
            or report.get('training_authorized') is not False
            or report.get('cohort')!='current-inventory-committed-receipts'):
        return {}
    channels=report.get('channels')
    if not isinstance(channels,dict) or len(channels)>128:
        raise ValueError('Invalid efficiency channels')
    result={}
    for channel,row in channels.items():
        if not re.fullmatch(r'UC[A-Za-z0-9_-]{22}',channel) or not isinstance(row,dict):
            raise ValueError('Invalid efficiency channel')
        counts=[row[k] for k in ('videos','reviewed_videos','pending','approved','rejected',
                                  'inactive_approved','unverified_approved')]
        if any(type(n) is not int or not 0<=n<=100000 for n in counts):
            raise ValueError('Invalid efficiency counts')
        videos,reviewed_videos,pending,approved,rejected,inactive,unknown=counts
        exposure,seconds=row['analysed_seconds'],row['current_approved_seconds']
        if (videos>128 or pending+approved+rejected>100000
                or reviewed_videos>min(videos,approved+rejected)
                or inactive+unknown>approved
                or any(type(v) not in (int,float) or not math.isfinite(v) for v in (exposure,seconds))
                or not 0<=seconds<=exposure+1e-8 or not 0<=exposure<=3600*videos):
            raise ValueError('Invalid efficiency denominator')
        if (pending or unknown or reviewed_videos<MIN_REVIEWED_VIDEOS
                or approved+rejected<MIN_REVIEWED or exposure<MIN_EXPOSURE):
            continue
        # Shrink duration yield toward zero using ten minutes of extra
        # exposure. Do not multiply by acceptance: it is a different
        # denominator, correlated with duration and subject to selection.
        result[channel]=min(MAX_BONUS,int(MAX_BONUS*seconds/(exposure+MIN_EXPOSURE)))
    return result
