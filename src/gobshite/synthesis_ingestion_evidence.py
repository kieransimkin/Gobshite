"""Bounded descriptive evidence from existing source catalogue and analysis.

No network requests, inferred programme identities, speaker traits or new
model inference. Measurements remain distinct from reviewed context labels.
"""
from statistics import median
import math

from . import synthesis_qualification as q


def catalogue_context(source):
    """Snapshot publisher catalogue references, not claims about a live show."""
    kind=source.get('kind')
    refs=source.get('references')
    if (source.get('evidence')!='publisher' or kind not in ('community-radio','local-radio')
            or not isinstance(refs,list) or not 1<=len(refs)<=32
            or any(not isinstance(v,str) or not 1<=len(v)<=1000 for v in refs)):
        return None
    return {'source_kind':kind,'evidence':'publisher-catalogue',
            'references':list(refs),'catalogue_entry_sha256':q.digest(source),
            'programme_origin':'review-required'}


def finite(value,lo,hi):
    return type(value) in (float,int) and math.isfinite(value) and lo<=value<=hi


def _complete(rows,start,end,limit):
    if not isinstance(rows,list) or not 1<=len(rows)<=limit:
        return False
    cursor=start
    for row in rows:
        if (not isinstance(row,dict) or type(row.get('start')) is not int
                or type(row.get('end')) is not int or row['start']!=cursor
                or not cursor<row['end']<=end):
            return False
        cursor=row['end']
    return cursor==end


def turns(obs):
    """Conservative anonymous within-clip turn-pattern descriptor.

    Unknown, overlapping or incomplete coverage is not interpreted as a
    turn. A silence interval may separate two single-cluster intervals.
    """
    rate,start,end=(obs[k] for k in ('rate','start','end'))
    rows=(obs.get('diarization') or {}).get('intervals')
    if not _complete(rows,start,end,8000):
        return None
    runs=[]
    silence=0
    for row in rows:
        activity=row.get('activity')
        ids=row.get('speakers')
        frames=row['end']-row['start']
        if activity=='no-cluster-detected' and ids==[]:
            silence+=frames
            continue
        if (activity!='single-cluster-detected' or not isinstance(ids,list)
                or len(ids)!=1 or not isinstance(ids[0],str) or not ids[0]):
            return None
        if runs and runs[-1][0]==ids[0] and silence<=rate:
            runs[-1]=(ids[0],runs[-1][1]+frames)
        else:
            runs.append((ids[0],frames))
        silence=0
    if not runs or any(frames<rate*.5 for _,frames in runs):
        return None
    distinct=len({key for key,_ in runs})
    if sum(frames for _,frames in runs)<(end-start)*.6:
        return None
    pattern='single-cluster' if distinct==1 else 'alternating-clusters'
    return {'evidence':'anonymous-clusters-only','pattern':pattern,
            'cluster_runs':len(runs),'distinct_local_clusters':distinct}


def describe(obs):
    """Summarize full retained-region evidence; missing streams remain unknown."""
    rate,start,end=(obs[k] for k in ('rate','start','end'))
    if (type(rate) is not int or not 24000<=rate<=96000
            or type(start) is not int or type(end) is not int
            or not 0<=start<end or not 3*rate<=end-start<=25*rate):
        raise ValueError('Invalid retained descriptor clock')
    result={'schema':'gobshite.synthesis-review-descriptors.v1',
            'evidence':'existing-acoustic-observations','duration_seconds':(end-start)/rate,
            'waveform':None,'events':None,'pitch':None,'word_rate':None,
            'context_verified':False,'turn_pattern':turns(obs)}
    rows=obs.get('waveform')
    if _complete(rows,start,end,300) and all(
            finite(r.get('clipped_frame_fraction'),0,1) and
            finite(r.get('zero_frame_fraction'),0,1) for r in rows):
        result['waveform']={k:round(sum((r['end']-r['start'])*r[k] for r in rows)/(end-start),6)
                            for k in ('clipped_frame_fraction','zero_frame_fraction')}
    rows=(obs.get('events') or {}).get('intervals')
    if _complete(rows,start,end,100) and all(
            isinstance(r.get('scores'),dict) and all(finite(r['scores'].get(k),0,1)
            for k in ('Speech','Music','Singing')) for r in rows):
        result['events']={k.lower()+'_mean_score':round(sum(
            (r['end']-r['start'])*r['scores'][k] for r in rows)/(end-start),4)
            for k in ('Speech','Music','Singing')}
    frames=(obs.get('pitch') or {}).get('frames')
    if isinstance(frames,list) and 12<=len(frames)<=10000 and all(
            isinstance(f,dict) and type(f.get('frame')) is int and start<=f['frame']<end
            for f in frames) and all(a['frame']<b['frame'] for a,b in zip(frames,frames[1:])):
        voiced=sorted(f['f0_hz'] for f in frames if finite(f.get('confidence'),.85,1)
                      and finite(f.get('f0_hz'),50,1000))
        if len(voiced)>=12:
            lo,hi=voiced[int(.1*(len(voiced)-1))],voiced[int(.9*(len(voiced)-1))]
            result['pitch']={'high_confidence_frames':len(voiced),
                'median_hz':round(median(voiced),2),
                'central_range_semitones':round(12*math.log2(hi/lo),2)}
    asr=obs.get('asr') or {}
    words=asr.get('words')
    if asr.get('flags')==[] and isinstance(words,list) and 1<=len(words)<=300:
        from .synthesis_linguistic_coverage import cluster
        diar=(obs.get('diarization') or {}).get('intervals')
        cursor=start
        valid=isinstance(diar,list) and len(diar)<=8000
        for w in words:
            a,b=w.get('start'),w.get('end')
            if (not valid or type(a) is not int or type(b) is not int
                    or not cursor<=a<b<=end or w.get('inside_core') is not True
                    or w.get('touches_block_edge') is not False
                    or not finite(w.get('confidence'),.8,1) or cluster(diar,a,b) is None):
                valid=False
                break
            cursor=b
        if valid:
            result['word_rate']={'aligned_word_hypotheses':len(words),
                'words_per_clip_minute':round(60*len(words)*rate/(end-start),2)}
    return result
