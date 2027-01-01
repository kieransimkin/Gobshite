"""Evidence-labelled review hints for underrepresented corpus contexts."""
from collections import Counter, defaultdict
import math

from .synthesis_diversity import LABELS, KINDS

FIELDS = {'source-kind':KINDS, **LABELS}
EVIDENCE = {'human-reviewed','publisher-reported','operator-reported'}
SEED_SECONDS = 30.


def hint_weight(field,hint):
    if hint.get('value') not in FIELDS.get(field,()):
        return 0.
    status=hint.get('evidence')
    if field=='source-kind':
        return 1. if status=='capture-origin' else 0.
    return {'human-reviewed':1.,'publisher-reported':.5,'operator-reported':.5}.get(status,0.)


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
            weight=hint_weight(field,hint)
            if value not in counts or not weight:
                continue
            deficit = max(0.,1-(counts[value]+self.selected[region][field,value])/target)
            if deficit:
                score += weight*deficit
                reasons.append({'field':field,'value':value,'evidence':hint['evidence'],
                                'relative_shortfall':round(deficit,4),'evidence_weight':weight})
        return score/len(FIELDS),reasons

    def select(self,row):
        seconds = row.get('duration_seconds',0.)
        if type(seconds) not in (float,int) or not math.isfinite(seconds) or not 0<=seconds<=60:
            raise ValueError('Invalid candidate duration')
        for field,hint in row.get('context_hints',{}).items():
            value = hint.get('value')
            weight=hint_weight(field,hint)
            if weight:
                self.selected[row['region']][field,value] += seconds*weight


def review_fields(row):
    """Prompt review of all context dimensions; no automatic annotations."""
    hints = row.get('context_hints',{})
    return [{'field':field,'lead':hints.get(field,{}).get('value','unknown')}
            for field in LABELS]


# Fixed pilot bins, not population norms or inferred speaker attributes.
ACOUSTIC_BINS = {
    'pitch-range': ('narrow','medium','wide'),
    'word-rate': ('slow','medium','fast'),
    'turn-pattern': ('single-cluster','alternating-clusters'),
}


def acoustic_bins(row):
    """Use only sufficiently supported existing observations, not style labels."""
    d=row.get('acoustic_descriptors') or {}
    if d.get('evidence')!='existing-acoustic-observations':
        return {}
    duration=d.get('duration_seconds')
    if type(duration) not in (int,float) or not math.isfinite(duration) or not 3<=duration<=25:
        return {}
    result={}
    pitch=d.get('pitch') or {}
    span=pitch.get('central_range_semitones')
    frames=pitch.get('high_confidence_frames')
    if (type(frames) is int and frames>=24 and type(span) in (int,float)
            and math.isfinite(span) and 0<=span<=60):
        result['pitch-range']='narrow' if span<4 else 'medium' if span<8 else 'wide'
    words=d.get('word_rate') or {}
    n=words.get('aligned_word_hypotheses')
    rate=words.get('words_per_clip_minute')
    if (type(n) is int and 5<=n<=300 and type(rate) in (int,float)
            and math.isfinite(rate) and 0<rate<=600
            and abs(rate-60*n/duration)<=.02):
        result['word-rate']='slow' if rate<100 else 'medium' if rate<180 else 'fast'
    turn=d.get('turn_pattern') or {}
    if (turn.get('evidence')=='anonymous-clusters-only'
            and turn.get('pattern') in ACOUSTIC_BINS['turn-pattern']):
        result['turn-pattern']=turn['pattern']
    return result


class AcousticPriorities:
    """Round-robin feature-bin exploration within the current shortlist.

    No inference that pitch range, rate or anonymous turns identify an accent,
    speaker, emotion, spontaneity or verified conversational context.
    """
    def __init__(self):
        self.selected=defaultdict(Counter)

    def evaluate(self,row):
        bins=acoustic_bins(row)
        reasons=[]
        for field,value in sorted(bins.items()):
            n=self.selected[row['region']][field,value]
            reasons.append({'field':field,'bin':value,'already_selected':n,
                            'evidence':'provisional-acoustic-descriptor'})
        score=sum(1/(1+r['already_selected']) for r in reasons)/len(ACOUSTIC_BINS)
        return score,reasons

    def select(self,row):
        for field,value in acoustic_bins(row).items():
            self.selected[row['region']][field,value]+=1
