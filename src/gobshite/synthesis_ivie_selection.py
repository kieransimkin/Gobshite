"""Select complete source/participant-connected components before inference.

Selection uses only declared inventory metadata, never labels or predictions.
The result is a bounded greedy allocation, not proof of speaker identity,
representativeness, or global optimality.
"""
import argparse
from collections import Counter, defaultdict
import json

from . import synthesis_prominence_benchmark as bench

MULTI=('map-task','free-conversation')
SCHEMA='gobshite.ivie-stratified-selection.v1'


def participants(row):
    primary=bench.pin(row['speaker_group_sha256'])
    values=row.get('participant_group_sha256s')
    if values is None:
        if row.get('style') in MULTI:
            raise ValueError('Declare all participant groups for paired speech')
        return {primary}
    if not isinstance(values,list) or not 1<=len(values)<=16:
        raise ValueError('Bound participant group inventory')
    result={bench.pin(v) for v in values}
    if primary not in result or len(result)!=len(values):
        raise ValueError('Participant groups must include primary without duplicates')
    if row.get('style') in MULTI and len(result)<2:
        raise ValueError('Declare both participant groups for paired speech')
    return result


def select(plan,*,plan_sha256,max_clips,target_per_stratum):
    from .synthesis_ivie_import import SCHEMA as PLAN, REGIONS, STYLES
    if (bench.digest(plan)!=bench.pin(plan_sha256) or plan['schema']!=PLAN
            or plan['training_authorized'] is not False or plan['terms_acknowledged'] is not True):
        raise ValueError('Inventory pin or research terms differ')
    rows=plan['cases']
    if (not isinstance(rows,list) or not 1<=len(rows)<=2000
            or type(max_clips) is not int or not 1<=max_clips<=2000
            or type(target_per_stratum) is not int or not 1<=target_per_stratum<=max_clips):
        raise ValueError('Bound inventory and selection quotas')
    excluded={}
    for field in ('pcm_sha256','source_group_sha256','speaker_group_sha256'):
        values=plan['excluded'][field]
        if not isinstance(values,list) or len(values)>10000:
            raise ValueError('Bound declared exclusions')
        excluded[field]={bench.pin(v) for v in values}
    parent=list(range(len(rows)))
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    owner={}
    metadata=[]
    seen=set()
    wav_source={}
    for i,row in enumerate(rows):
        region,style=row['region'],row['style']
        if region not in REGIONS or style not in STYLES:
            raise ValueError('Unknown region or style')
        source=bench.pin(row['source_group_sha256'])
        people=participants(row)
        wav=bench.pin(row['wav']['sha256'])
        if wav_source.setdefault(wav,source)!=source:
            raise ValueError('Same original audio assigned different source groups')
        a,b=row['start'],row['end']
        if type(a) is not int or type(b) is not int or not 0<=a<b:
            raise ValueError('Invalid inventory interval')
        key=(wav,a,b)
        if key in seen:
            raise ValueError('Duplicate inventory interval')
        seen.add(key)
        metadata.append((region,style,source,people,key))
        for group in [('source',source),('wav',wav)]+[('speaker',p) for p in sorted(people)]:
            parent[find(i)]=find(owner.setdefault(group,i))
    components=defaultdict(list)
    for i in range(len(rows)):
        components[find(i)].append(i)
    available=Counter((r,s) for r,s,*_ in metadata)
    chosen=set()
    counts=Counter()
    eligible=[]
    blocked=0
    for indices in components.values():
        if any(metadata[i][2] in excluded['source_group_sha256']
                or metadata[i][3]&excluded['speaker_group_sha256'] for i in indices):
            blocked+=len(indices)
            continue
        histogram=Counter(metadata[i][:2] for i in indices)
        key=tuple(sorted(metadata[i][4] for i in indices))
        eligible.append((indices,histogram,key))
    while eligible:
        budget=max_clips-len(chosen)
        fitting=[]
        for indices,histogram,key in eligible:
            if len(indices)>budget:
                continue
            gain=sum(min(n,max(0,target_per_stratum-counts[k])) for k,n in histogram.items())
            if gain:
                new=sum(counts[k]==0 for k in histogram)
                fitting.append(((-new,-gain/len(indices),-gain,key),indices,histogram,key))
        if not fitting:
            break
        _,indices,histogram,key=min(fitting,key=lambda item:item[0])
        chosen.update(indices)
        counts.update(histogram)
        eligible=[item for item in eligible if item[2]!=key]
    if not chosen:
        raise ValueError('No eligible complete group fits selection budget')
    for i,(_,_,source,people,_) in enumerate(metadata):
        if i not in chosen:
            excluded['source_group_sha256'].add(source)
            excluded['speaker_group_sha256'].update(people)
    if any(len(v)>10000 for v in excluded.values()):
        raise ValueError('Selected exclusion inventory exceeds bound')
    output={**plan,'cases':[rows[i] for i in sorted(chosen,key=lambda i:metadata[i][4])],
            'excluded':{k:sorted(v) for k,v in excluded.items()}}
    output['selection']={'schema':SCHEMA,'inventory_sha256':plan_sha256,
        'max_clips':max_clips,'target_per_stratum':target_per_stratum,
        'inventory_clips':len(rows),'selected_clips':len(chosen),'blocked_clips':blocked,
        'component_count':len(components),
        'selected_components':sum(all(i in chosen for i in v) for v in components.values()),
        'strata':[dict(region=r,style=s,available=n,selected=counts[r,s],
                       shortfall=max(0,target_per_stratum-counts[r,s]))
                  for (r,s),n in sorted(available.items())],
        'training_authorized':False}
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inventory')
    parser.add_argument('--inventory-sha256',required=True)
    parser.add_argument('--max-clips',type=int,required=True)
    parser.add_argument('--target-per-stratum',type=int,required=True)
    args=parser.parse_args()
    print(json.dumps(select(bench.load(args.inventory),plan_sha256=args.inventory_sha256,
        max_clips=args.max_clips,target_per_stratum=args.target_per_stratum),
        indent=2,sort_keys=True,ensure_ascii=False,allow_nan=False))


if __name__=='__main__':
    main()
