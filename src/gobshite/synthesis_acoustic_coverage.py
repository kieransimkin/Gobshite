"""Provisional acoustic diversity from already verified StemLab observations.

Bins are engineering sampling cues, never dialect, identity, emotion, or
verified conversation labels. No new DSP or inference; no raw text or IDs.
"""
from collections import Counter

from .synthesis_ingestion_evidence import describe, _complete
from .synthesis_review_diversity import hints

POLICY = 'acoustic-coverage-v1'
MIN_SAMPLES = 3
TARGET = 5
BINS = {
    'activity': ('one-cluster', 'multiple-clusters', 'overlap'),
    'word-rate': ('under-90', '90-to-180', 'over-180'),
    'pitch-range': ('under-4', '4-to-8', 'over-8'),
    'programme-context': ('interview', 'discussion', 'monologue', 'narration',
                          'spontaneous-dialogue', 'other'),
}


def classify(record, obs):
    """At most one bin per dimension; absent evidence is unknown."""
    result = {}
    rate, start, end = (obs[k] for k in ('rate','start','end'))
    desc = describe(obs)
    diar = obs.get('diarization') or {}
    rows = diar.get('intervals')
    if _complete(rows,start,end,8000):
        frames = Counter()
        overlap = 0
        valid = True
        for row in rows:
            activity, speakers = row.get('activity'), row.get('speakers')
            duration = row['end']-row['start']
            if (not isinstance(speakers,list) or len(speakers)>32
                    or any(not isinstance(s,str) or not 1<=len(s)<=128 for s in speakers)
                    or len(set(speakers))!=len(speakers)):
                valid = False
                break
            if activity=='single-cluster-detected' and len(speakers)==1:
                frames[speakers[0]] += duration
            elif activity=='overlap-detected' and len(speakers)>=2:
                overlap += duration
            elif speakers:
                valid = False
                break
        if valid:
            # Require substantial evidence, not a transient cluster label.
            substantial = sum(v>=rate*.35 for v in frames.values())
            if overlap>=rate*.35:
                result['activity']='overlap'
            elif substantial>=2:
                result['activity']='multiple-clusters'
            elif substantial==1 and len(frames)==1 and not overlap:
                result['activity']='one-cluster'
    word = desc['word_rate']
    if word is not None and word['aligned_word_hypotheses']>=3:
        v=word['words_per_clip_minute']
        result['word-rate']='under-90' if v<90 else '90-to-180' if v<=180 else 'over-180'
    pitch=desc['pitch']
    if pitch is not None:
        v=pitch['central_range_semitones']
        result['pitch-range']='under-4' if v<4 else '4-to-8' if v<=8 else 'over-8'
    lead=hints(record).get('conversation-context',{})
    if lead.get('value') in BINS['programme-context']:
        result['programme-context']=lead['value']
    return result


def empty():
    return {'policy':POLICY,'scanned_clips':0,'truncated':False,
            'dimensions':{k:{'known_clips':0,'unknown_clips':0,'bins':dict.fromkeys(v,0)}
                          for k,v in BINS.items()},'hypotheses_only':True}


def add(report, labels):
    report['scanned_clips']+=1
    for field,dim in report['dimensions'].items():
        value=labels.get(field)
        if value in dim['bins']:
            dim['bins'][value]+=1
            dim['known_clips']+=1
        else:
            dim['unknown_clips']+=1


def merge(reports):
    result=empty()
    for report in reports:
        if report.get('policy')!=POLICY or report.get('hypotheses_only') is not True:
            raise ValueError('Unknown acoustic coverage policy')
        n=report['scanned_clips']
        if type(n) is not int or n<0 or type(report['truncated']) is not bool:
            raise ValueError('Invalid acoustic scan counts')
        result['scanned_clips']+=n
        result['truncated']|=report['truncated']
        for field,dim in result['dimensions'].items():
            other=report['dimensions'][field]
            if set(other['bins'])!=set(dim['bins']):
                raise ValueError('Invalid acoustic bins')
            values=[other['known_clips'],other['unknown_clips'],*other['bins'].values()]
            if (any(type(v) is not int or v<0 for v in values)
                    or other['known_clips']+other['unknown_clips']!=n
                    or sum(other['bins'].values())!=other['known_clips']):
                raise ValueError('Invalid acoustic coverage counts')
            for k in ('known_clips','unknown_clips'):
                dim[k]+=other[k]
            for k in dim['bins']:
                dim['bins'][k]+=other['bins'][k]
    return result


def bonus(source, regional):
    """Positive evidence only, with no hard quota or inference from missing bins."""
    if not source or not regional:
        return 0.
    scores=[]
    for field, dim in regional['dimensions'].items():
        src=source['dimensions'][field]
        if src['known_clips']<MIN_SAMPLES or dim['known_clips']<MIN_SAMPLES:
            continue
        # Reward observed examples in bins still under the exploratory target.
        # A zero count in a bounded scan is not evidence of impossibility.
        value=sum(n*max(0.,1-dim['bins'][key]/TARGET)
                  for key,n in src['bins'].items())/src['known_clips']
        scores.append(value)
    return sum(scores)/len(BINS)
