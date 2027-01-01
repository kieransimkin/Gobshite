"""Bounded scheduling policy for historical metadata discovery, not speech yield."""

import math
import re

DAY=86400
OVERDUE=DAY
STALE=7*DAY
MAX_LEADS=500
SCALE=1000


def update(previous, count):
    """One quarter-weight on the newest successful scan; failures aren't samples.

    previous is (successful_samples, score_milli) or None for a new binding.
    """
    if type(count) is not int or not 0<=count<=MAX_LEADS:
        raise ValueError('Invalid discovery yield')
    if previous is None:
        return 1,count*SCALE
    samples,score=previous
    return min(samples+1,1000000),(3*score+count*SCALE+2)//4


def priority(watch_id, last_attempt, next_due, now, history, *, approved_bonus=0):
    """Choose among already due watches without altering permission or cadence.

    history is (successful_samples, score_milli, last_success) for this
    exact channel binding, or None. Oldest overdue first; then exploration;
    then recent estimated novel located metadata per successful scan.
    """
    due=next_due if next_due is not None else now
    if now-due>=OVERDUE:
        return (0,due,watch_id)
    if (history is None or history[0]<2 or not 0<=now-history[2]<=STALE):
        return (1,last_attempt if last_attempt is not None else -1,watch_id)
    return (2,-history[1]-approved_bonus,due,watch_id)


def publisher_bonuses(report, shortfalls):
    """Bound positive evidence to five estimated leads, never penalize unknowns.

    Only reviewed regional labels and currently approved seconds contribute.
    Acoustic quality histograms are diagnostic, not independent ratings.
    """
    if (not isinstance(report,dict)
            or report.get('schema')!='gobshite.youtube-publisher-outcomes.v1'
            or report.get('complete') is not True
            or report.get('training_authorized') is not False
            or type(report.get('unenriched_approved_rows')) is not int
            or report['unenriched_approved_rows']!=0
            or report.get('channel_limit_exceeded') is not False):
        raise ValueError('Require complete publisher outcomes')
    channels=report.get('channels')
    if not isinstance(channels,dict) or len(channels)>1000:
        raise ValueError('Invalid publisher aggregate')
    result={}
    for channel,regions in channels.items():
        if (not re.fullmatch(r'UC[A-Za-z0-9_-]{22}',channel)
                or not isinstance(regions,dict) or len(regions)>32):
            raise ValueError('Invalid publisher region map')
        clips=0
        duration=weighted=0.
        for region,row in regions.items():
            if not isinstance(region,str) or not isinstance(row,dict):
                raise ValueError('Invalid publisher region')
            n=row['approved_clips']
            s=row['approved_seconds']
            quality=row['quality_seconds']
            good=row['speech_quality_ge_08_seconds']
            if (type(n) is not int or not 1<=n<=10**7
                    or any(type(x) not in (int,float) or not math.isfinite(x)
                           for x in (s,quality,good))
                    or not 0<s<=60*n or not 0<=good<=quality+1e-7
                    or not 0<=quality<=s+1e-7):
                raise ValueError('Invalid publisher metrics')
            clips+=n
            duration+=s
            gap=shortfalls.get(region,0.)
            if type(gap) not in (int,float) or not math.isfinite(gap) or not 0<=gap<=1:
                raise ValueError('Invalid regional shortfall')
            weighted+=s*(1+gap)
        if clips>=3 and duration>=15:
            result[channel]=min(5000,int(weighted*1000/30))
    return result
