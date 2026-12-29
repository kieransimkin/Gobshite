"""Bounded source-local yield history; estimates are discovery proxies only."""
import math

from .synthesis_collection_metrics import recent_yield

MAX_SAMPLES = 64
MAX_AGE = 30*86400
HALF_LIFE = 7*86400
BUCKET_SECONDS = 4*3600


def _stamp(value):
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<10**11:
        raise ValueError('Invalid yield history timestamp')
    return value


def _sample(started, finished, counts):
    started,finished = _stamp(started),_stamp(finished)
    if finished < started:
        raise ValueError('Invalid yield history interval')
    if counts.get('status') == 'cancelled' or recent_yield(counts) is None:
        return None
    return {'started_epoch':started,'finished_epoch':finished,
            **{k:counts[k] for k in ('screened_seconds','speech_event_seconds','retained_clips')}}


def validate(history):
    if not isinstance(history,list) or len(history)>MAX_SAMPLES:
        raise ValueError('Invalid bounded yield history')
    previous = -1
    for item in history:
        if (not isinstance(item,dict) or set(item)!={'started_epoch','finished_epoch',
                'screened_seconds','speech_event_seconds','retained_clips'}):
            raise ValueError('Invalid yield history sample')
        sample = _sample(item['started_epoch'],item['finished_epoch'],item)
        if sample != item or item['started_epoch']<=previous:
            raise ValueError('Invalid or repeated yield history sample')
        previous = item['started_epoch']
    return list(history)


def from_status(status, cfg, *, now):
    """Import legacy last-success counts once; never use uncertain runs."""
    from .synthesis_schedule import STATUS, validate_result
    _stamp(now)
    if (status.get('schema')!=STATUS or status.get('config_sha256')!=cfg['config_sha256']
            or status.get('training_authorized') is not False):
        raise ValueError('Yield history source pin changed')
    history = validate(status.get('yield_history',[]))
    if status.get('status')=='waiting':
        counts = validate_result(status['counts'],cfg)
        sample = _sample(status['started_epoch'],status['finished_epoch'],counts)
        if sample is not None:
            history = append(history,sample,now=now)
    return [s for s in history if now-MAX_AGE<=s['finished_epoch']<=now]


def append(history, sample, *, now):
    history = validate(history)
    if sample is not None:
        validate([sample])
        existing = next((s for s in history if s['started_epoch']==sample['started_epoch']),None)
        if existing is not None and existing!=sample:
            raise ValueError('Conflicting yield sample for same run')
        if existing is None:
            history.append(sample)
    history.sort(key=lambda s:s['started_epoch'])
    return [s for s in history if now-MAX_AGE<=s['finished_epoch']<=now][-MAX_SAMPLES:]


def record(history, started, finished, counts):
    return append(history,_sample(started,finished,counts),now=finished)


def forecast(history, now):
    """Recency-weighted source estimate with a shrunken UTC time-bin adjustment."""
    _stamp(now)
    rows = [s for s in validate(history) if now-MAX_AGE<=s['finished_epoch']<=now]
    if not rows:
        return {'samples':0,'time_bin_samples':0,'estimated_yield':None,'source_mean':None}
    bucket = int(now//BUCKET_SECONDS)%6
    weighted = [(s,2**(-(now-s['finished_epoch'])/HALF_LIFE),recent_yield(s)) for s in rows]
    weight = sum(w for _,w,_ in weighted)
    mean = sum(w*y for _,w,y in weighted)/weight
    local = [(w,y) for s,w,y in weighted if int(s['started_epoch']//BUCKET_SECONDS)%6==bucket]
    # Three prior pseudo-observations at the source mean limit overfitting.
    local_weight = sum(w for w,_ in local)
    estimate = (3*mean+sum(w*y for w,y in local))/(3+local_weight)
    return {'samples':len(rows),'time_bin_samples':len(local),
            'estimated_yield':estimate,'source_mean':mean}
