"""Conservative regional leads and balanced selection for local licensed speech.

Only publisher self-report and bundled regional profile labels are used.
Never infer identity, confirmed accent, or regional training coverage.
"""
from collections import defaultdict, deque
from importlib.resources import files
import json
import re

POLICY='regional-lead-round-robin-v1'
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


def ordered(rows, mapping, *, row_key, group_key, accept=lambda row:True):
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
    keys=sorted(buckets,key=lambda r:(r is None,r or ''))
    while keys:
        active=[]
        for region in keys:
            bucket=buckets[region]
            while bucket:
                row=bucket.popleft()
                if accept(row):
                    yield row
                    break
            if bucket:
                active.append(region)
        keys=active
