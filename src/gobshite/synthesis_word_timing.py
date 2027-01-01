"""Bounded provisional timing diversity from existing native-clock evidence.

Word durations are not syllable durations. Inter-word gaps are not verified
silence. No inference of stress, rhythm class, speaker identity or accent.
"""
from collections import Counter
import math

SCHEMA='gobshite.synthesis-word-timing.v1'
FIELDS=('aligned-word-rate','inter-word-gap-share','word-duration-variation')


def describe(obs):
    rate,start,end=(obs[k] for k in ('rate','start','end'))
    if (type(rate) is not int or not 24000<=rate<=96000
            or type(start) is not int or type(end) is not int
            or not 0<=start<end or not 3*rate<=end-start<=25*rate):
        return None
    asr=obs.get('asr') or {}
    words=asr.get('words')
    rows=(obs.get('diarization') or {}).get('intervals')
    if (asr.get('flags')!=[] or not isinstance(words,list) or not 5<=len(words)<=300
            or not isinstance(rows,list) or not 1<=len(rows)<=8000):
        return None
    # A complete, non-overlapping anonymous activity track is required.
    # All activity in this conservative descriptor belongs to one cluster.
    cursor=start
    speaker=None
    quiet=[]
    for row in rows:
        a,b=row.get('start'),row.get('end')
        ids=row.get('speakers')
        if (type(a) is not int or type(b) is not int or a!=cursor or not a<b<=end):
            return None
        if row.get('activity')=='no-activity-detected' and ids==[]:
            quiet.append((a,b))
        elif (row.get('activity')=='single-cluster-detected' and isinstance(ids,list)
                and len(ids)==1 and isinstance(ids[0],str) and ids[0]
                and (speaker is None or speaker==ids[0])):
            speaker=ids[0]
        else:
            return None
        cursor=b
    if cursor!=end or speaker is None:
        return None
    durations=[]
    cursor=start
    for word in words:
        a,b=word.get('start'),word.get('end')
        conf=word.get('confidence')
        if (type(a) is not int or type(b) is not int or not cursor<=a<b<=end
                or word.get('inside_core') is not True or word.get('touches_block_edge') is not False
                or type(conf) not in (int,float) or not math.isfinite(conf) or not .8<=conf<=1
                or any(lo<b and hi>a for lo,hi in quiet)):
            return None
        durations.append(b-a)
        cursor=b
    first,last=words[0]['start'],words[-1]['end']
    span=last-first
    if span<rate:
        return None
    # Adjacent-word normalized pairwise duration difference, scale 0..200.
    variation=100*sum(2*abs(a-b)/(a+b) for a,b in zip(durations,durations[1:]))/(len(durations)-1)
    return dict(schema=SCHEMA,words=len(words),sample_rate=rate,span_frames=span,
                word_frames=sum(durations),word_duration_variation=round(variation,4),
                evidence='provisional-single-cluster-word-alignment')


def bins(d):
    if (not isinstance(d,dict) or d.get('schema')!=SCHEMA
            or d.get('evidence')!='provisional-single-cluster-word-alignment'):
        return {}
    n,rate,span,word_frames=(d.get(k) for k in ('words','sample_rate','span_frames','word_frames'))
    variation=d.get('word_duration_variation')
    if (any(type(v) is not int for v in (n,rate,span,word_frames))
            or not 5<=n<=300 or not 24000<=rate<=96000 or not rate<=span<=25*rate
            or not n<=word_frames<=span or type(variation) not in (int,float)
            or not math.isfinite(variation) or not 0<=variation<=200):
        return {}
    speed=60*n*rate/span
    if speed>600:
        return {}
    gap=(span-word_frames)/span
    return {
        'aligned-word-rate':'slow' if speed<100 else 'medium' if speed<180 else 'fast',
        'inter-word-gap-share':'low' if gap<.1 else 'medium' if gap<.3 else 'high',
        'word-duration-variation':'low' if variation<30 else 'medium' if variation<60 else 'high',
    }


class Priorities:
    """Region-local timing variety credit among otherwise comparable leads."""
    def __init__(self, approved=None):
        self.selected=Counter()
        self.approved=approved or {}

    def evaluate(self,row):
        reasons=[]
        for field,value in sorted(bins(row.get('word_timing')).items()):
            count=self.selected[row['region'],field,value]
            prior=self.approved.get(row['region'],{}).get(field,{}).get(value,0)
            reasons.append(dict(field=field,bin=value,already_selected=count,approved_clips=prior,
                evidence='provisional-single-cluster-word-alignment'))
        return sum(1/(1+r['already_selected']+r['approved_clips']) for r in reasons)/len(FIELDS),reasons

    def select(self,row):
        for field,value in bins(row.get('word_timing')).items():
            self.selected[row['region'],field,value]+=1
