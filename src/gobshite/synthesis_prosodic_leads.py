"""Conservative word-scoped pitch contour evidence and review opportunities."""
from statistics import median
import math

KINDS=('pitch-rise','pitch-fall')
PARTIAL='incomplete-pitch-contour'
WEIGHTS={PARTIAL:.5}


def finite(v,lo,hi):
    return type(v) in (int,float) and math.isfinite(v) and lo<=v<=hi


def contours(safe_ranges,pitch,rate):
    """Return valid net semitone changes and whether partial evidence exists.

    The original rise/fall gates are unchanged. A partial opportunity needs
    at least six ordered, high-confidence voiced frames spanning 120 ms.
    Completely absent pitch, bad clocks and unordered frames are not leads.
    """
    deltas=[]
    partial=False
    if not isinstance(pitch,list) or len(pitch)>10000:
        raise ValueError('Unbounded pitch evidence')
    for a,b in sorted(safe_ranges):
        if b-a<rate*.3:
            continue
        frames=[p for p in pitch if a<=p['frame']<b and finite(p.get('confidence'),.85,1)
                and finite(p.get('f0_hz'),50,1000)]
        if (not frames or any(type(p['frame']) is not int for p in frames)
                or any(x['frame']>=y['frame'] for x,y in zip(frames,frames[1:]))):
            continue
        complete=(len(frames)>=12 and frames[0]['frame']-a<=rate*.08
                  and b-frames[-1]['frame']<=rate*.08
                  and all(y['frame']-x['frame']<=rate*.05 for x,y in zip(frames,frames[1:])))
        if complete:
            k=len(frames)//3
            deltas.append(12*math.log2(median(p['f0_hz'] for p in frames[-k:])/
                                       median(p['f0_hz'] for p in frames[:k])))
        elif len(frames)>=6 and frames[-1]['frame']-frames[0]['frame']>=rate*.12:
            partial=True
    return deltas,partial


def evidence(entries,safe_ranges,pitch,rate):
    probes={k:v['kind'] for k,v in entries.items() if v['kind'] in KINDS}
    if not probes:
        return set(),{}
    deltas,partial=contours(safe_ranges,pitch,rate)
    hits={k for k,kind in probes.items() if any(
        (kind=='pitch-rise' and d>=3) or (kind=='pitch-fall' and d<=-3) for d in deltas)}
    return hits,{k:PARTIAL for k in sorted(probes) if partial and k not in hits}
