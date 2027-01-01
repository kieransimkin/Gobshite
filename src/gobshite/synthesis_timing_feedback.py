"""Counts-only provisional timing feedback from currently approved clips."""
from collections import Counter
import math

from . import synthesis_word_timing as timing

SCHEMA='gobshite.approved-word-timing-coverage.v1'
MIN_MEASURED=5
MIN_SOURCE=3
ALLOWED={'aligned-word-rate':('slow','medium','fast'),
         'inter-word-gap-share':('low','medium','high'),
         'word-duration-variation':('low','medium','high')}


def extract(entry):
    record=entry['record']
    clip=record['candidate']
    obs=record.get('observations') or {}
    if obs.get('scope')!=[clip['start'],clip['end']]:
        return None
    descriptor=timing.describe({**obs,'rate':record['source']['rate'],
                                'start':clip['start'],'end':clip['end']})
    return descriptor if timing.bins(descriptor) else None


class Coverage:
    def __init__(self,regions):
        self.rows={r:dict(measured=0,unavailable=0,unenriched=0,
            bins={k:Counter() for k in ALLOWED}) for r in regions}

    def add(self,item):
        row=self.rows[item['region']]
        if 'word_timing' not in item:
            row['unenriched']+=1
            return
        descriptor=item['word_timing']
        if descriptor is None:
            row['unavailable']+=1
            return
        values=timing.bins(descriptor)
        if not values or descriptor['span_frames']/descriptor['sample_rate']>item['seconds']+1e-8:
            raise ValueError('Invalid indexed word timing')
        row['measured']+=1
        for field,value in values.items():
            row['bins'][field][value]+=1

    def report(self,pin):
        return dict(schema=SCHEMA,targets_sha256=pin,training_authorized=False,
            complete=not any(r['unenriched'] for r in self.rows.values()),
            regions={r:{**v,'bins':{k:dict(c) for k,c in v['bins'].items()}}
                     for r,v in self.rows.items()})


def histogram(value,maximum):
    """Validate a common measured-clip denominator across all dimensions."""
    if not isinstance(value,dict) or set(value)!=set(ALLOWED):
        return None
    totals=set()
    for field,counts in value.items():
        if (not isinstance(counts,dict) or not set(counts)<=set(ALLOWED[field])
                or any(type(n) is not int or not 0<=n<=maximum for n in counts.values())):
            return None
        totals.add(sum(counts.values()))
    if len(totals)!=1:
        return None
    n=next(iter(totals))
    return n if n<=maximum else None


def baseline(report,pin):
    """Optional advisory baseline; caller already verified overall completeness."""
    try:
        data=report['word_timing_coverage']
        regions=report['regions']
        if (report['training_authorized'] is not False or report['targets_sha256']!=pin
                or data['schema']!=SCHEMA or data['targets_sha256']!=pin
                or data['training_authorized'] is not False or data['complete'] is not True
                or set(data['regions'])!=set(regions)):
            return {}
        out={}
        for region,row in data['regions'].items():
            total=regions[region]['approved_clips']
            measured,unavailable,unenriched=(row[k] for k in ('measured','unavailable','unenriched'))
            if (any(type(n) is not int or not 0<=n<=10**9 for n in
                    (total,measured,unavailable,unenriched))
                    or unenriched or measured+unavailable!=total
                    or histogram(row['bins'],total)!=measured):
                return {}
            if measured>=MIN_MEASURED:
                out[region]=row['bins']
        return out
    except (KeyError,TypeError,AttributeError,ValueError):
        return {}


def source_bonus(stats,approved,score):
    """At most 5% of remaining headroom, only from measured pending evidence."""
    if not approved or not isinstance(stats,dict) or type(score) not in (int,float) or not math.isfinite(score) or not 0<=score<=1:
        return 0.
    scanned=stats.get('scanned_clips',0)
    if type(scanned) is not int or not 0<=scanned<=5000:
        return 0.
    observed=stats.get('word_timing_coverage')
    n=histogram(observed,scanned)
    if n is None or n<MIN_SOURCE or histogram(approved,10**9) is None:
        return 0.
    demand=0.
    for field in ALLOWED:
        counts=approved[field]
        target=max(3,max(counts.values(),default=0))
        demand+=sum(v*(1-counts.get(k,0)/target) for k,v in observed[field].items())/n
    return .05*(1-score)*demand/len(ALLOWED)
