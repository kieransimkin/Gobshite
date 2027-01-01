"""Deterministic capacity selection for unverified historical metadata only."""
from collections import defaultdict, deque


def interleave(groups):
    """Yield one item per nonempty queue on each round."""
    queues=deque(deque(group) for group in groups if group)
    while queues:
        group=queues.popleft()
        yield group.popleft()
        if group:
            queues.append(group)


def select(rows, approved, capacity, region):
    """Return retained (watch, video) keys.

    Rows are (watch, video, channel, title), in existing-before-new order.
    Current approved channels share capacity; duplicates across watches
    don't outrank distinct IDs. Within each channel, rotate geographic
    lead buckets (unknown last). Inactive observations use only leftovers.
    No locality lead is evidence of speaker origin or actual dialect.
    """
    if type(capacity) is not int or capacity<0:
        raise ValueError('Invalid historical metadata capacity')
    if len(rows)<=capacity:
        return {(r[0],r[1]) for r in rows}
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
        ordered=list(interleave([buckets[key] for key in sorted(
            buckets,key=lambda key:(key is None,key or ''))]))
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
