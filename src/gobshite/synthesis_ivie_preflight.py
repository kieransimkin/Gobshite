"""Inspect a private, locally acquired IViE asset inventory before review.

No networking, resampling, label inference, word-start guessing or training.
The resulting asset pins are inputs to the separate reviewed import plan.
"""
import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import wave

from . import synthesis_ivie_import as ivie
from . import synthesis_ivie_selection as selection
from . import synthesis_prominence_benchmark as bench

SCHEMA='gobshite.ivie-local-inventory.v1'
REPORT='gobshite.ivie-local-preflight.v1'
MAX_RECORDINGS=200
FIELDS=('wav','orthographic','prominence')


def read(root,name,limit):
    if not isinstance(name,str) or not name or Path(name).is_absolute():
        raise ValueError('Require relative local asset path')
    path=root/name
    if path.resolve()!=path or not path.is_relative_to(root):
        raise ValueError('Invalid local asset path')
    if not path.exists():
        return None
    if not path.is_file() or path.is_symlink() or path.is_junction():
        raise ValueError('Require local regular asset')
    with path.open('rb') as stream:
        data=stream.read(limit+1)
    if len(data)>limit:
        raise ValueError('Asset exceeds remaining preflight read budget')
    return data


def inspect(data):
    if any(data[k] is None for k in FIELDS):
        return {'status':'missing-assets','missing':[k for k in FIELDS if data[k] is None]}
    try:
        with wave.open(io.BytesIO(data['wav']),'rb') as audio:
            rate,channels,frames,width=(audio.getframerate(),audio.getnchannels(),
                audio.getnframes(),audio.getsampwidth())
            clock=dict(rate=rate,channels=channels,frames=frames,sample_width=width)
            if not 16000<=rate<=96000 or channels not in (1,2) or width!=2 or audio.getcomptype()!='NONE':
                return {'status':'unsupported-native-format','clock':clock}
            if frames<3*rate:
                return {'status':'too-short','clock':clock}
            if len(audio.readframes(frames))!=frames*channels*width:
                return {'status':'truncated-pcm','clock':clock}
    except (wave.Error,EOFError):
        return {'status':'invalid-wav'}
    try:
        words=ivie.tier(data['orthographic'],rate,frames)
        marks=ivie.tier(data['prominence'],rate,frames)
    except (ValueError,UnicodeError):
        return {'status':'invalid-annotation-clock-or-format','clock':clock}
    counts=Counter(tag for _,tag in marks)
    result=dict(clock=clock,orthographic_endpoints=len(words),prominence_points=len(marks),
        known_mark_counts={k:counts[k] for k in ('P','%','#')},
        other_mark_count=sum(v for k,v in counts.items() if k not in ('P','%','#')))
    if result['other_mark_count']:
        result['status']='unsupported-annotation-label'
    elif not words or not marks:
        result['status']='empty-annotation-tier'
    else:
        result['status']='needs-independent-word-review'
    return result


def audit(root,inventory,*,inventory_sha256):
    root=Path(root)
    if not root.is_absolute() or root.resolve()!=root or not root.is_dir():
        raise ValueError('Require canonical private local corpus directory')
    if (bench.digest(inventory)!=bench.pin(inventory_sha256)
            or inventory['schema']!=SCHEMA or inventory['terms_acknowledged'] is not True
            or inventory['training_authorized'] is not False):
        raise ValueError('Inventory pin or research terms differ')
    bench.attested(inventory['rights_evidence'])
    rows=inventory['recordings']
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_RECORDINGS:
        raise ValueError('Bound inventory batch to 1–200 recordings')
    results=[]
    total=0
    seen=set()
    wav_groups={}
    for row in rows:
        if row['region'] not in ivie.REGIONS or row['style'] not in ivie.STYLES:
            raise ValueError('Require declared region and style')
        group=bench.pin(row['source_group_sha256'])
        people=selection.participants(row)
        if row['wav'] in seen:
            raise ValueError('Duplicate local WAV path')
        seen.add(row['wav'])
        data={}
        for k in FIELDS:
            limit=ivie.MAX_ASSET if k=='wav' else 2*1024**2
            data[k]=read(root,row[k],min(limit,ivie.MAX_TOTAL-total))
            if data[k] is not None:
                total+=len(data[k])
        assets={k:dict(path=row[k],sha256=hashlib.sha256(data[k]).hexdigest())
                for k in FIELDS if data[k] is not None}
        if 'wav' in assets:
            wav_pin=assets['wav']['sha256']
            if wav_groups.setdefault(wav_pin,group)!=group:
                raise ValueError('Same WAV assigned different source groups')
        results.append(dict(region=row['region'],style=row['style'],
            source_group_sha256=group,speaker_group_sha256=row['speaker_group_sha256'],
            participant_group_sha256s=sorted(people),assets=assets,**inspect(data)))
    counts=Counter(r['status'] for r in results)
    strata=Counter((r['region'],r['style'],r['status']) for r in results)
    return dict(schema=REPORT,inventory_sha256=inventory_sha256,recordings=results,
        bytes_read=total,status_counts=dict(sorted(counts.items())),
        strata=[dict(region=r,style=s,status=t,recordings=n) for (r,s,t),n in sorted(strata.items())],
        review_required=True,training_authorized=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root')
    parser.add_argument('inventory')
    parser.add_argument('--inventory-sha256',required=True)
    args=parser.parse_args()
    print(json.dumps(audit(args.root,bench.load(args.inventory),inventory_sha256=args.inventory_sha256),
        indent=2,sort_keys=True,ensure_ascii=False,allow_nan=False))


if __name__=='__main__':
    main()
