"""Private diversity accounting over reviewed clips; no inferred identities."""
from collections import Counter, defaultdict
import math

from . import synthesis_qualification as q

LABELS = {
    'delivery': ('conversational','read','formal','animated','quiet','projected','other'),
    'conversation-context': ('interview','discussion','monologue','narration','spontaneous-dialogue','other'),
    'recording-conditions': ('studio','outdoors','indoor','telephone','remote','other'),
}
KINDS = ('radio','podcast','interview','field-recording','licensed-corpus','other')


def source_key(source_id):
    return q.digest({'kind':'source','id':source_id})


def reviewed_label(claims, field, scope):
    # Partial-range notes and model guesses are not whole-clip labels.
    values = set()
    for claim in claims:
        if claim['field'] != field or claim['status'] != 'human-reviewed':
            continue
        if claim['interval'] not in (None, scope):
            continue
        value = claim['value']
        if isinstance(value,str) and value in LABELS[field]:
            values.add(value)
    if len(values)>1:
        return 'conflicting'
    return next(iter(values),'unknown')


def extract(record, review):
    origin = record['context']['origin']
    clip = record['candidate']
    scope = [clip['start'],clip['end']]
    return {'speaker':q.digest({'kind':'reviewed-speaker','alias':review['speaker']}),
            'source':source_key(origin['source_id']), 'source_kind':origin['source_kind'],
            'labels':{field:reviewed_label(review['context'],field,scope) for field in LABELS}}


def concentration(values):
    seconds = sum(values.values())
    if not seconds:
        return {'distinct':0,'largest_duration_share':None,'effective_count':None}
    shares = [v/seconds for v in values.values()]
    return {'distinct':len(shares), 'largest_duration_share':max(shares),
            'effective_count':1/sum(v*v for v in shares)}


class Diversity:
    def __init__(self, regions):
        self.regions = {r:{'clips':0,'seconds':0.,'speakers':Counter(),'sources':Counter(),
                           'source_kind':Counter(),
                           'labels':{f:Counter() for f in LABELS}} for r in regions}

    def add(self, region, seconds, item):
        if type(seconds) not in (int,float) or not math.isfinite(seconds) or not 0<seconds<=60:
            raise ValueError('Invalid diversity duration')
        if item['source_kind'] not in KINDS or set(item['labels']) != set(LABELS):
            raise ValueError('Invalid diversity category')
        row = self.regions[region]
        row['clips'] += 1
        row['seconds'] += seconds
        row['speakers'][q.sha(item['speaker'])] += seconds
        row['sources'][q.sha(item['source'])] += seconds
        row['source_kind'][item['source_kind']] += seconds
        for field,value in item['labels'].items():
            if value not in (*LABELS[field],'unknown','conflicting'):
                raise ValueError('Invalid reviewed context category')
            row['labels'][field][value] += seconds

    def report(self):
        return {r:{'approved_clips':v['clips'],'approved_seconds':v['seconds'],
                   'reviewed_speaker_aliases':concentration(v['speakers']),
                   'source_ids':concentration(v['sources']),
                   'source_kind_seconds':dict(v['source_kind']),
                   'reviewed_context_seconds':{f:{k:counts[k] for k in (*LABELS[f],'unknown','conflicting')}
                                              for f,counts in v['labels'].items()}}
                for r,v in self.regions.items()}

    def source_shares(self, sources):
        result = {}
        for slot,source in sources.items():
            row = self.regions.get(source['region'])
            # Small samples are too unstable for a diversity adjustment.
            if row is None or row['clips']<5 or row['seconds']<30 or 'source_key' not in source:
                continue
            result[slot] = row['sources'][q.sha(source['source_key'])]/row['seconds']
        return result
