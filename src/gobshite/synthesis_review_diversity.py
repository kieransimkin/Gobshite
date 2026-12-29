"""Evidence-labelled review hints for underrepresented corpus contexts."""
from collections import Counter, defaultdict
import math

from .synthesis_diversity import LABELS, KINDS

FIELDS = {'source-kind':KINDS, **LABELS}
EVIDENCE = {'human-reviewed','publisher-reported','operator-reported'}
SEED_SECONDS = 30.


def hints(record):
    """Extract only controlled labels; never expose free text or infer style."""
    context = record.get('context') or {}
    scope = [record['start'],record['end']]
    result = {}
    kind = context.get('origin',{}).get('source_kind')
    if kind in KINDS:
        result['source-kind'] = {'value':kind,'evidence':'capture-origin'}
    for field, allowed in LABELS.items():
        claims = [c for c in context.get('claims',[])
                  if c['field']==field and c['status'] in EVIDENCE
                  and c['interval'] in (None,scope)
                  and isinstance(c['value'],str) and c['value'] in allowed]
        values = {c['value'] for c in claims}
        if len(values)==1:
            value = next(iter(values))
            # Preserve the weakest provenance when reports agree.
            status = next(s for s in ('operator-reported','publisher-reported','human-reviewed')
                          if any(c['status']==s for c in claims))
            result[field] = {'value':value,'evidence':status}
        elif len(values)>1:
            result[field] = {'value':'conflicting','evidence':'conflicting-reports'}
    return result


class Priorities:
    """Greedy provisional diversity credit, separate from approved counts."""
    def __init__(self, diversity):
        self.regions = {}
        self.selected = defaultdict(Counter)
        for region,row in (diversity or {}).items():
            counts = {'source-kind':row['source_kind_seconds'],
                      **row['reviewed_context_seconds']}
            self.regions[region] = {}
            for field, allowed in FIELDS.items():
                known = counts.get(field,{})
                values = {k:known.get(k,0.) for k in allowed}
                if any(type(v) not in (float,int) or not math.isfinite(v) or v<0
                       for v in values.values()):
                    raise ValueError('Invalid approved diversity durations')
                # A modest exploratory seed, not a hard quota or an
                # assertion that every category is attainable.
                target = max(SEED_SECONDS, sum(values.values())/len(allowed))
                self.regions[region][field] = (values,target)

    def evaluate(self,row):
        region = row['region']
        hints = row.get('context_hints',{})
        if region not in self.regions:
            return 0.,[]
        score = 0.
        reasons = []
        for field,(counts,target) in self.regions[region].items():
            hint = hints.get(field,{})
            value = hint.get('value')
            if value not in counts:
                continue
            deficit = max(0.,1-(counts[value]+self.selected[region][field,value])/target)
            if deficit:
                score += deficit
                reasons.append({'field':field,'value':value,'evidence':hint['evidence'],
                                'relative_shortfall':round(deficit,4)})
        return score/len(FIELDS),reasons

    def select(self,row):
        seconds = row.get('duration_seconds',0.)
        if type(seconds) not in (float,int) or not math.isfinite(seconds) or not 0<=seconds<=60:
            raise ValueError('Invalid candidate duration')
        for field,hint in row.get('context_hints',{}).items():
            value = hint.get('value')
            if field in FIELDS and value in FIELDS[field]:
                self.selected[row['region']][field,value] += seconds


def review_fields(row):
    """Prompt review of all context dimensions; no automatic annotations."""
    hints = row.get('context_hints',{})
    return [{'field':field,'lead':hints.get(field,{}).get('value','unknown')}
            for field in LABELS]
