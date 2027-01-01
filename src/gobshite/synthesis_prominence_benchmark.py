"""Offline held-out perceived word prominence evaluation, not lexical stress.

Reference labels must be established independently of the evaluated pipeline.
Pins and exclusion lists are operator attestations, not proof of independence.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

from . import synthesis_relative_vowel_cues as cues
from . import synthesis_vowel_occupancy as vowel

REFERENCE='gobshite.prominence-reference.v1'
PREDICTIONS='gobshite.prominence-observations.v1'
REPORT='gobshite.prominence-benchmark.v1'
LABELS=('not-prominent','prominent','uncertain')
TASKS=('perceived-word-prominence','ivie-rhythmic-word-prominence')
RULES={'occupancy':lambda m:bool(m&1),'pitch':lambda m:bool(m&2),
       'level':lambda m:bool(m&4),'any':lambda m:bool(m),
       'two-of-three':lambda m:m.bit_count()>=2,'all-three':lambda m:m==7}
MAX_BYTES=32*1024**2


def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def pin(value):
    if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{64}',value):
        raise ValueError('Require SHA-256 pin')
    return value


def attested(value):
    if not isinstance(value,str) or not 20<=len(value.strip())<=2000:
        raise ValueError('Require independent reference or rights attestation')


def spans(rows,start,end):
    if not isinstance(rows,list) or not 1<=len(rows)<=300:
        raise ValueError('Require bounded reference word inventory')
    cursor=start
    for row in rows:
        a,b=row['start'],row['end']
        if (set(row)!={'start','end','label'} or type(a) is not int or type(b) is not int
                or not cursor<=a<b<=end or row['label'] not in LABELS):
            raise ValueError('Invalid independent word interval or label')
        cursor=b


def reference_cases(reference):
    if (reference['schema']!=REFERENCE or reference['label_task'] not in TASKS
            or reference['held_out'] is not True or reference['training_authorized'] is not False):
        raise ValueError('Require independent held-out word prominence reference')
    for k in ('rights_evidence','independence_evidence','annotation_evidence'):
        attested(reference[k])
    pin(reference['pipeline_sha256'])
    excluded={}
    for field in ('pcm_sha256','source_group_sha256','speaker_group_sha256'):
        values=reference['excluded'][field]
        if not isinstance(values,list) or len(values)>10000:
            raise ValueError('Bound development/training exclusions')
        excluded[field]={pin(v) for v in values}
    cases=reference['cases']
    if not isinstance(cases,list) or not 1<=len(cases)<=2000:
        raise ValueError('Bound held-out clip inventory')
    minimum_rate=16000 if reference['label_task']=='ivie-rhythmic-word-prominence' else 24000
    seen=set()
    for case in cases:
        for field,values in excluded.items():
            if pin(case[field]) in values:
                raise ValueError('Held-out reference overlaps declared exclusions')
        if reference['label_task']=='ivie-rhythmic-word-prominence':
            from .synthesis_ivie_selection import participants
            if participants(case)&excluded['speaker_group_sha256']:
                raise ValueError('Held-out participant overlaps declared exclusions')
        pcm=case['pcm_sha256']
        if pcm in seen:
            raise ValueError('Duplicate held-out PCM')
        seen.add(pcm)
        rate,start,end=case['rate'],case['start'],case['end']
        if (type(rate) is not int or not minimum_rate<=rate<=96000
                or type(case.get('channels')) is not int or case['channels'] not in (1,2)
                or type(start) is not int or type(end) is not int or not 0<=start<end
                or not 3*rate<=end-start<=25*rate):
            raise ValueError('Invalid held-out native clock')
        spans(case['words'],start,end)
    return cases


def observed(case,obs,cluster,*,ivie_native=False):
    expected={'native_pcm_sha256':case['pcm_sha256'],
        **{k:case[k] for k in ('rate','channels','start','end')},
        'core_start':case['start'],'core_end':case['end']}
    if (obs.get('schema')!='gobshite.synthesis-acoustic-evidence.v1'
            or obs.get('training_eligible') is not False
            or any(obs.get(k)!=v for k,v in expected.items())):
        raise ValueError('Observation differs from reference native source')
    analysis=obs.get('analysis') or {}
    for name in ('asr','diarization','phones'):
        part=obs.get(name)
        if part is not None and (part.get('native_pcm_sha256')!=case['pcm_sha256']
                or part.get('session')!=obs.get('session') or part.get('native_start')!=case['start']
                or part.get('native_end')!=case['end']
                or part.get('analysis_wav_sha256')!=pin(analysis.get('wav_sha256'))):
            raise ValueError('Observation stream provenance differs')
    pitch=obs.get('pitch')
    if pitch is not None and pitch.get('provenance',{}).get('crop_sha256')!=pin(analysis.get('wav_sha256')):
        raise ValueError('Pitch observation provenance differs')
    words=vowel.observed_words(obs,cluster=cluster,ivie_native=ivie_native)
    masks=cues.measured_masks(obs,words)
    if masks is None:
        return []
    return [(words[i]['word_start'],words[i]['word_end'],mask) for i,mask in masks[0]]


def match(ref,pred):
    a,b=ref['start'],ref['end']
    x,y,_=pred
    intersection=max(0,min(b,y)-max(a,x))
    # Exact integer IoU >= 0.8, no boundary tuning against held-out labels.
    return 5*intersection>=4*(max(b,y)-min(a,x))


def ratio(n,d):
    return n/d if d else None


def evaluate(reference,observations,*,reference_sha256,observations_sha256,cluster):
    if digest(reference)!=pin(reference_sha256) or digest(observations)!=pin(observations_sha256):
        raise ValueError('Benchmark input pin differs')
    cases=reference_cases(reference)
    if (observations['schema']!=PREDICTIONS or observations['reference_sha256']!=reference_sha256
            or observations['pipeline_sha256']!=reference['pipeline_sha256']
            or observations['training_authorized'] is not False):
        raise ValueError('Observation inventory binding differs')
    rows=observations['cases']
    if not isinstance(rows,list) or len(rows)>len(cases):
        raise ValueError('Bound observation inventory')
    known={c['pcm_sha256'] for c in cases}
    by_pcm={}
    for row in rows:
        pcm=pin(row['pcm_sha256'])
        if (pcm not in known or pcm in by_pcm or not isinstance(row['observation'],dict)
                or digest(row['observation'])!=pin(row['observation_sha256'])):
            raise ValueError('Unknown, duplicate or changed observation')
        by_pcm[pcm]=row['observation']
    counts=[[0]*9 for _ in range(2)]  # masks 0..7, abstention 8
    uncertain=unmatched=missing_clips=0
    for case in cases:
        obs=by_pcm.get(case['pcm_sha256'])
        pred=observed(case,obs,cluster,ivie_native=reference['label_task']=='ivie-rhythmic-word-prominence') if obs is not None else []
        missing_clips+=int(obs is None)
        used=set()
        for ref in case['words']:
            hits=[i for i,p in enumerate(pred) if match(ref,p)]
            if len(hits)>1 or hits and hits[0] in used:
                raise ValueError('Ambiguous reference alignment')
            if hits:
                used.add(hits[0])
            if ref['label']=='uncertain':
                uncertain+=1
                continue
            label=int(ref['label']=='prominent')
            counts[label][pred[hits[0]][2] if hits else 8]+=1
        unmatched+=len(pred)-len(used)
    rules={}
    for name,rule in RULES.items():
        tn,fp,fn,tp=(sum(counts[label][m] for m in range(8) if rule(m)==positive)
                     for label,positive in ((0,False),(0,True),(1,False),(1,True)))
        n0,n1=sum(counts[0]),sum(counts[1])
        strict=(tn/n0+tp/n1)/2 if n0 and n1 else None
        conditional=(tn/(tn+fp)+tp/(tp+fn))/2 if tn+fp and tp+fn else None
        rules[name]=dict(tp=tp,tn=tn,fp=fp,fn=fn,abstain_negative=counts[0][8],
            abstain_positive=counts[1][8],strict_balanced_accuracy=strict,
            conditional_balanced_accuracy=conditional)
    total=sum(map(sum,counts))
    measured=total-counts[0][8]-counts[1][8]
    speaker_groups={c['speaker_group_sha256'] for c in cases}
    if reference['label_task']=='ivie-rhythmic-word-prominence':
        from .synthesis_ivie_selection import participants
        speaker_groups=set().union(*(participants(c) for c in cases))
    return dict(schema=REPORT,reference_sha256=reference_sha256,observations_sha256=observations_sha256,
        pipeline_sha256=reference['pipeline_sha256'],task=reference['label_task'],
        primary_rule='two-of-three',clips=len(cases),missing_clips=missing_clips,
        source_groups=len({c['source_group_sha256'] for c in cases}),
        speaker_groups=len(speaker_groups),
        reference_words=total+uncertain,uncertain_reference_words=uncertain,
        labelled_words=total,measured_labelled_words=measured,coverage=ratio(measured,total),
        coverage_by_label={LABELS[i]:ratio(sum(counts[i][:8]),sum(counts[i])) for i in range(2)},
        masks_by_label={LABELS[i]:counts[i][:8] for i in range(2)},unmatched_predictions=unmatched,
        rules=rules,training_authorized=False,qualification_passed=False)


def load(path):
    path=Path(path)
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError('Require local regular benchmark JSON')
    with path.open('rb') as stream:
        raw=stream.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError('Benchmark input exceeds size limit')
    return json.loads(raw)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference')
    parser.add_argument('observations')
    parser.add_argument('--reference-sha256',required=True)
    parser.add_argument('--observations-sha256',required=True)
    args=parser.parse_args()
    from .synthesis_linguistic_coverage import cluster
    result=evaluate(load(args.reference),load(args.observations),
        reference_sha256=args.reference_sha256,observations_sha256=args.observations_sha256,cluster=cluster)
    print(json.dumps(result,indent=2,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
