"""Deterministic capacity selection for unverified historical metadata only."""
from collections import defaultdict, deque
import math


def interleave(groups):
    """Yield one item per nonempty queue on each round."""
    queues=deque(deque(group) for group in groups if group)
    while queues:
        group=queues.popleft()
        yield group.popleft()
        if group:
            queues.append(group)


def regional_order(buckets, shortfalls):
    """One base slot per bucket, plus up to three deficit-weighted slots.

    Missing coverage is unknown, never a measured zero or full deficit.
    Preserve a base share for every represented bucket. Within each cycle
    give the base slots before any extra slots.
    """
    def gap(key):
        value=shortfalls.get(key)
        if key is None or type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1:
            return None
        return value

    keys=sorted(buckets,key=lambda key:(
        0 if (gap(key) or 0)>0 else 1 if key is not None and gap(key) is None
        else 2 if key is not None else 3,
        -(gap(key) or 0),key or ''))
    queues={key:deque(buckets[key]) for key in keys}
    weights={key:1+math.ceil(3*(gap(key) or 0)) for key in keys}
    while queues:
        for slot in range(4):
            for key in keys:
                if key not in queues or slot>=weights[key]:
                    continue
                queue=queues[key]
                yield queue.popleft()
                if not queue:
                    del queues[key]


def select(rows, approved, capacity, region, *, shortfalls=None):
    """Return retained (watch, video) keys.

    Rows are (watch, video, channel, title), in existing-before-new order.
    Current approved channels share capacity; duplicates across watches
    don't outrank distinct IDs. Within each channel, rotate geographic
    lead buckets, with bounded extra slots for measured shortfalls.
    Inactive observations use only leftovers.
    No locality lead is evidence of speaker origin or actual dialect.
    """
    if type(capacity) is not int or capacity<0:
        raise ValueError('Invalid historical metadata capacity')
    if len(rows)<=capacity:
        return {(r[0],r[1]) for r in rows}
    shortfalls=shortfalls or {}
    active=defaultdict(list)
    inactive=[]
    for row in rows:
        if approved.get(row[0])==row[2]:
            active[row[2]].append(row)
        else:
            inactive.append(row)
    channels=[]
    for channel,items in sorted(active.items()):
        buckets=defaultdict(list)
        duplicates=[]
        seen=set()
        for row in items:
            if row[1] in seen:
                duplicates.append(row)
                continue
            seen.add(row[1])
            buckets[region(row[3])].append(row)
        ordered=list(regional_order(buckets,shortfalls))
        channels.append((ordered,duplicates))
    selected=set()
    # First share the budget among channels with distinct video IDs.
    # Redundant watch observations are considered only after unique leads.
    for stream in (interleave([a for a,_ in channels]),
                   interleave([b for _,b in channels]),iter(inactive)):
        for row in stream:
            if len(selected)>=capacity:
                return selected
            selected.add((row[0],row[1]))
    return selected
