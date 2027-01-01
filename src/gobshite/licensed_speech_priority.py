"""Conservative regional leads and balanced selection for local licensed speech.

Only publisher self-report and bundled regional profile labels are used.
Never infer identity, confirmed accent, or regional training coverage.
"""
from collections import defaultdict, deque
from importlib.resources import files
import json
import math
import os
from pathlib import Path
import re

POLICY='regional-lead-round-robin-v1'
ADAPTIVE_POLICY='approved-duration-weighted-round-robin-v1'
MAX_WEIGHT=4
BROAD={'uk','united kingdom','british','british english','english','england',
       'england english','english english','standard english'}
EXPLICIT={'scottish':'scotland','welsh':'wales','northern irish':'northern-ireland',
          'liverpool':'north-west','manchester':'north-west','birmingham':'west-midlands',
          'newcastle upon tyne':'north-east','newcastle-upon-tyne':'north-east'}


def normalize(value):
    return ' '.join(value.casefold().replace('-',' ').split())


def aliases(profiles=None):
    if profiles is None:
        profiles=json.loads(files('gobshite.data').joinpath('dialects.json').read_text(encoding='utf-8'))
    mapping=defaultdict(set)
    for key,profile in profiles.items():
        if profile['kind']!='regional-target':
            continue
        region=profile['region'].lower().replace(' ','-')
        for label in (key,profile['region'],profile['label'],*profile['label'].split('/')):
            label=normalize(label)
            if label and label not in BROAD:
                mapping[label].add(region)
    regions={r for values in mapping.values() for r in values}
    for label,region in EXPLICIT.items():
        if region in regions:
            mapping[normalize(label)].add(region)
    return {label:next(iter(values)) for label,values in mapping.items() if len(values)==1}


def lead(value,mapping):
    """Recognize only exact labels or explicit same-region label lists."""
    if not isinstance(value,str) or not 1<=len(value)<=512:
        return None
    parts=[normalize(part) for part in re.split(r'[,;|]',value)]
    regions=set()
    for part in parts:
        if part in BROAD:
            continue
        if part not in mapping:
            return None
        regions.add(mapping[part])
    return next(iter(regions)) if len(regions)==1 else None


def coverage_feedback(workspace=None, *, now=None):
    """Read existing daemon feedback without opening or creating a corpus."""
    if not os.environ.get('GOBSHITE_SYNTHESIS_COLLECTION_PLAN'):
        return {},None,'not-configured'
    from .daemon import default_workspace
    from .street_interview_worklist import automatic_coverage
    try:
        root=Path(workspace if workspace is not None else default_workspace()).expanduser().resolve()
        state=root/'.gobshite'
        if state.is_symlink() or state.resolve()!=state:
            return {},None,'invalid'
        snapshot=state/'synthesis-collection-coverage.json'
        if snapshot.is_symlink() or snapshot.resolve()!=snapshot:
            return {},None,'invalid'
        return automatic_coverage(state,root,now=now,duration_only=True)
    except (OSError,ValueError,TypeError,RuntimeError):
        return {},None,'invalid'


def weights(regions, gaps):
    """A measured 0–100% shortfall gives 1–4 slots per cycle."""
    if not isinstance(gaps,dict) or any(
            not isinstance(k,str) or type(v) not in (int,float)
            or not math.isfinite(v) or not 0<=v<=1 for k,v in gaps.items()):
        raise ValueError('Invalid approved-duration shortfalls')
    return {r:1+math.floor((MAX_WEIGHT-1)*gaps.get(r,0)) for r in regions}


def ordered(rows, mapping, *, row_key, group_key, accept=lambda row:True, gaps=None):
    """Interleave regional buckets while preserving deterministic row order.

    Conflicting specific regional leads within a publisher group are left
    unassigned. Unknown and broad labels retain a slot per round.
    """
    regional=defaultdict(set)
    for row in rows:
        region=lead(row['accents'],mapping)
        if region is not None:
            regional[group_key(row)].add(region)
    buckets=defaultdict(deque)
    for row in sorted(rows,key=row_key):
        group=regional[group_key(row)]
        # Never inherit another row's label when this row is broad/unknown.
        region=lead(row['accents'],mapping) if len(group)==1 else None
        buckets[region].append(row)
    gaps={} if gaps is None else gaps
    quota=weights(buckets,gaps)
    keys=sorted(buckets,key=lambda r:(-gaps.get(r,0),r is None,r or ''))
    while keys:
        # First give every active bucket one opportunity. Only then allocate
        # bounded bonus rounds; rejected sources do not spend a slot.
        for turn in range(1,MAX_WEIGHT+1):
            for region in keys:
                if turn>quota[region]:
                    continue
                bucket=buckets[region]
                while bucket:
                    row=bucket.popleft()
                    if accept(row):
                        yield row
                        break
        keys=[r for r in keys if buckets[r]]
