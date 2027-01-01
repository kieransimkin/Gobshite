"""Local IViE xwaves import for a distinct rhythmic-word prominence task."""
import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
import wave

from . import synthesis_prominence_benchmark as bench

SCHEMA='gobshite.ivie-import-plan.v1'
TASK='ivie-rhythmic-word-prominence'
REGIONS=('belfast','bradford','cambridge','cardiff','dublin','leeds','liverpool','london','newcastle')
STYLES=('sentences','passage','retold','map-task','free-conversation')
MAX_ASSET=64*1024**2
MAX_TOTAL=512*1024**2


def asset(root,name,sha,maximum):
    if not isinstance(name,str) or not name or Path(name).is_absolute():
        raise ValueError('Require relative local asset path')
    path=root/name
    if path.resolve()!=path or not path.is_relative_to(root) or not path.is_file():
        raise ValueError('Invalid local asset path')
    with path.open('rb') as stream:
        data=stream.read(maximum+1)
    if len(data)>maximum or hashlib.sha256(data).hexdigest()!=bench.pin(sha):
        raise ValueError('Asset size or digest differs')
    return data


def tier(data,rate,frames):
    """Strict single-field xwaves subset; preserve labels, exact decimal clock."""
    lines=data.decode('utf-8-sig').splitlines()
    if len(lines)>20000 or any(len(line)>4096 for line in lines):
        raise ValueError('Bound xwaves tier')
    try:
        sep=lines.index('#')
    except ValueError as exc:
        raise ValueError('Missing xwaves header terminator') from exc
    if not any(line.strip()=='nfields 1' for line in lines[:sep]):
        raise ValueError('Require single-field xwaves tier')
    rows=[]
    previous=-1
    for line in lines[sep+1:]:
        if not line.strip():
            continue
        parts=line.split(maxsplit=2)
        if len(parts)!=3 or not re.fullmatch(r'[0-9]+',parts[1]):
            raise ValueError('Invalid xwaves row')
        try:
            t=Decimal(parts[0])
            if not t.is_finite() or not 0<=t<=Decimal(frames)/rate:
                raise ValueError('Annotation outside source clock')
            pos=int((t*rate).to_integral_value(rounding=ROUND_HALF_UP))
        except InvalidOperation as exc:
            raise ValueError('Invalid annotation time') from exc
        if not previous<pos<=frames:
            raise ValueError('Unordered or colliding annotation points')
        rows.append((pos,parts[2]))
        previous=pos
    return rows


def labels(ortho,prominence,review,start,end):
    ends=[p for p,_ in ortho if start<p<=end]
    if (not isinstance(review,list) or not 1<=len(review)<=300
            or [r['end'] for r in review]!=ends):
        raise ValueError('Reviewed spans must account for every orthographic endpoint')
    cursor=start
    for row in review:
        a,b=row['start'],row['end']
        if (set(row)!={'start','end','kind'} or type(a) is not int or type(b) is not int
                or not cursor<=a<b<=end or row['kind'] not in ('word','uncertain','nonword')):
            raise ValueError('Invalid independently reviewed word span')
        cursor=b
    flags=[set() for _ in review]
    for p,tag in prominence:
        if tag not in ('P','%','#'):
            raise ValueError('Unsupported prominence-tier label')
        if not start<=p<end or tag=='%':
            continue
        matches=[i for i,w in enumerate(review) if w['start']<p<w['end']]
        if len(matches)!=1 or review[matches[0]]['kind']=='nonword':
            raise ValueError('Prominence or hesitation point lacks unambiguous word scope')
        flags[matches[0]].add(tag)
    result=[]
    for row,seen in zip(review,flags):
        if row['kind']=='nonword':
            continue
        label=('uncertain' if row['kind']=='uncertain' or '#' in seen
               else 'prominent' if 'P' in seen else 'not-prominent')
        result.append(dict(start=row['start'],end=row['end'],label=label))
    bench.spans(result,start,end)
    return result


def build(root,plan,*,plan_sha256):
    import io
    from .synthesis_ivie_selection import participants
    root=Path(root)
    if not root.is_absolute() or root.resolve()!=root or not root.is_dir():
        raise ValueError('Require canonical private local corpus directory')
    if (bench.digest(plan)!=bench.pin(plan_sha256) or plan['schema']!=SCHEMA
            or plan['training_authorized'] is not False or plan['terms_acknowledged'] is not True):
        raise ValueError('Plan pin or research terms differ')
    rows=plan['cases']
    if not isinstance(rows,list) or not 1<=len(rows)<=2000:
        raise ValueError('Bound selected clip inventory')
    reference={k:plan[k] for k in ('pipeline_sha256','rights_evidence','independence_evidence',
                                  'annotation_evidence','excluded')}
    reference.update(schema=bench.REFERENCE,label_task=TASK,held_out=True,
                     training_authorized=False,cases=[])
    strata=Counter()
    sources={}
    intervals={}
    speakers={}
    strata_groups={}
    total=0
    for row in rows:
        if (row['region'] not in REGIONS or row['style'] not in STYLES
                or row['complete_annotation_reviewed'] is not True):
            raise ValueError('Require explicit region/style and complete independent annotation review')
        for k in ('source_group_sha256','speaker_group_sha256'):
            bench.pin(row[k])
        people=participants(row)
        data={}
        for k in ('wav','orthographic','prominence'):
            spec=row[k]
            data[k]=asset(root,spec['path'],spec['sha256'],MAX_ASSET if k=='wav' else 2*1024**2)
            total+=len(data[k])
            if total>MAX_TOTAL:
                raise ValueError('Import read budget exceeded')
        wav_pin=row['wav']['sha256']
        group=row['source_group_sha256']
        if sources.setdefault(wav_pin,group)!=group:
            raise ValueError('Same original audio assigned different source groups')
        with wave.open(io.BytesIO(data['wav']),'rb') as stream:
            rate,channels,frames=stream.getframerate(),stream.getnchannels(),stream.getnframes()
            a,b=row['start'],row['end']
            if (not 24000<=rate<=96000 or channels not in (1,2) or stream.getsampwidth()!=2
                    or stream.getcomptype()!='NONE' or type(a) is not int or type(b) is not int
                    or not 0<=a<b<=frames or not 3*rate<=b-a<=25*rate):
                raise ValueError('Unsupported native WAV or clip clock; do not silently resample')
            stream.setpos(a)
            pcm=stream.readframes(b-a)
            if len(pcm)!=(b-a)*channels*2:
                raise ValueError('Truncated native PCM')
        spans=intervals.setdefault(wav_pin,[])
        if any(x<b and a<y for x,y in spans):
            raise ValueError('Overlapping held-out slices of original WAV')
        spans.append((a,b))
        speaker=row['speaker_group_sha256']
        if speakers.setdefault(speaker,row['region'])!=row['region']:
            raise ValueError('Speaker group has inconsistent regional metadata')
        words=labels(tier(data['orthographic'],rate,frames),tier(data['prominence'],rate,frames),
                     row['reviewed_spans'],a,b)
        reference['cases'].append(dict(pcm_sha256=hashlib.sha256(pcm).hexdigest(),rate=rate,
            channels=channels,start=a,end=b,source_group_sha256=group,
            speaker_group_sha256=row['speaker_group_sha256'],participant_group_sha256s=sorted(people),
            region=row['region'],style=row['style'],
            words=words,ivie_asset_sha256={k:row[k]['sha256'] for k in data}))
        key=row['region'],row['style']
        strata[key]+=1
        groups=strata_groups.setdefault(key,(set(),set()))
        groups[0].add(group); groups[1].update(people)
    bench.reference_cases(reference)
    reference['ivie_import']={'plan_sha256':plan_sha256,
        'strata':[dict(region=r,style=s,clips=n,source_groups=len(strata_groups[r,s][0]),
                       speaker_groups=len(strata_groups[r,s][1])) for (r,s),n in sorted(strata.items())]}
    return reference


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root')
    parser.add_argument('plan')
    parser.add_argument('--plan-sha256',required=True)
    args=parser.parse_args()
    print(json.dumps(build(args.root,bench.load(args.plan),plan_sha256=args.plan_sha256),
                     ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False))


if __name__=='__main__':
    main()
