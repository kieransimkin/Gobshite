"""Within-clip vowel cue co-occurrence; never a lexical stress classifier.

Only compare the same recognized token and anonymous cluster. CTC occupancy,
F0 and backend level are provisional, and not independent stress evidence.
"""
from collections import defaultdict
import math
from statistics import median

SCHEMA='gobshite.relative-vowel-cues.v1'
EVIDENCE='same-token-cluster-relative-ctc-f0-level'
MIN_GROUP=3


def finite(v,lo,hi):
    return type(v) in (int,float) and math.isfinite(v) and lo<=v<=hi


def measured_masks(obs,words):
    """Internal word indices and cue masks, without changing the public histogram."""
    if not words or len(words)>300:
        return None
    rate,start,end=(obs[k] for k in ('rate','start','end'))
    frames=(obs.get('pitch') or {}).get('frames')
    if (not isinstance(frames,list) or not 3<=len(frames)<=10000
            or any(not isinstance(f,dict) or type(f.get('frame')) is not int
                or not start<=f['frame']<end for f in frames)
            or any(a['frame']>=b['frame'] for a,b in zip(frames,frames[1:]))):
        return None
    groups=defaultdict(list)
    for index,word in enumerate(words):
        a,b=word['start'],word['end']
        usable=[f for f in frames if a<=f['frame']<b
                and finite(f.get('confidence'),.85,1)
                and finite(f.get('f0_hz'),50,1000)
                and finite(f.get('loudness_db'),-180,60)]
        # Require coverage, not just three isolated valid pitch samples.
        if (len(usable)<3 or usable[-1]['frame']-usable[0]['frame']<.032*rate
                or usable[0]['frame']-a>.032*rate or b-usable[-1]['frame']>.032*rate
                or any(y['frame']-x['frame']>.032*rate+1 for x,y in zip(usable,usable[1:]))):
            continue
        groups[word['cluster'],word['token']].append((
            b-a,median(f['f0_hz'] for f in usable),
            median(f['loudness_db'] for f in usable),index))
    masks=[]
    n_groups=0
    for rows in groups.values():
        if len(rows)<MIN_GROUP:
            continue
        n_groups+=1
        duration,pitch,level=(median(v[i] for v in rows) for i in range(3))
        for d,p,l,index in rows:
            # Separate transparent pilot cue flags, not a learned stress score.
            mask=int(d>=1.25*duration)+2*int(12*math.log2(p/pitch)>=2)+4*int(l-level>=3)
            masks.append((index,mask))
    if not n_groups:
        return None
    return sorted(masks),n_groups


def describe(obs,words):
    measured=measured_masks(obs,words)
    if measured is None:
        return None
    masks,n_groups=measured
    counts=[0]*8
    for _,mask in masks:
        counts[mask]+=1
    return dict(schema=SCHEMA,evidence=EVIDENCE,words=sum(counts),
                comparable_groups=n_groups,cue_counts=counts)


def valid(d):
    if (not isinstance(d,dict) or d.get('schema')!=SCHEMA or d.get('evidence')!=EVIDENCE):
        return False
    n,g,c=(d.get(k) for k in ('words','comparable_groups','cue_counts'))
    return (type(n) is int and 3<=n<=300 and type(g) is int and 1<=g<=n//3
            and isinstance(c,list) and len(c)==8
            and all(type(v) is int and 0<=v<=n for v in c) and sum(c)==n)
