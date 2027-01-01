"""Bounded scheduling policy for historical metadata discovery, not speech yield."""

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


def priority(watch_id, last_attempt, next_due, now, history):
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
    return (2,-history[1],due,watch_id)
