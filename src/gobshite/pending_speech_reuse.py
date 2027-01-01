"""Bounded private recording-reuse screen for audited licensed pending cohorts.

StemLab owns fingerprinting; no speaker identification or corpus admission.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import wave

from . import pending_speech_inventory as inventory
from . import synthesis_duplicates as reuse
from . import licensed_speech_pending as cv
from . import publisher_speech_pending as publisher

SCHEMA='gobshite.pending-speech-reuse/1'
MAX_PAIRS=reuse.MAX_COMPARISONS
MAX_WAV=1024*1024
STATUSES=('suspected-reuse','no-match-detected','inconclusive')


def require(condition,message):
    if not condition:
        raise ValueError(message)


def read_pcm(directory,record,row):
    ident=record['id']
    require(isinstance(ident,str) and publisher.ID.fullmatch(ident),
            'Invalid audited recording ID')
    require(record['rate']==16000 and record['wav']==ident+'.wav',
            'Invalid prepared WAV binding')
    path=publisher.child(directory,record['wav'],MAX_WAV)
    with path.open('rb') as stream:
        raw=stream.read(MAX_WAV+1)
    require(len(raw)<=MAX_WAV and hashlib.sha256(raw).hexdigest()==inventory.pin(record['wav_sha256']),
            'Prepared WAV changed after source audit')
    with wave.open(io.BytesIO(raw),'rb') as stream:
        frames=stream.getnframes()
        require((stream.getframerate(),stream.getnchannels(),stream.getsampwidth(),
                 stream.getcomptype(),frames)==(16000,1,2,'NONE',row['frames']),
                'Prepared WAV clock differs')
        pcm=stream.readframes(frames)
    require(len(pcm)==frames*2 and hashlib.sha256(pcm).hexdigest()==row['pcm'],
            'Prepared PCM changed after source audit')
    return pcm


def screen(rows,api,*,progress=None):
    """Screen all unordered pairs, including acoustically held recordings."""
    n=len(rows)
    pairs=n*(n-1)//2
    require(2<=n and pairs<=MAX_PAIRS,'Bound complete reuse screen to 2–71 recordings')
    require(api.PROTOCOL==reuse.PROTOCOL,'Unsupported StemLab fingerprint protocol')
    counts=Counter()
    flagged=set()
    uncertain=set()
    findings=[]
    fingerprints=[]
    for index,(row,pcm) in enumerate(rows):
        fp=api.fingerprint(pcm,16000,1)
        for other,(prior,prior_fp) in enumerate(fingerprints):
            detail={}
            if prior['pcm']==row['pcm']:
                status,basis='suspected-reuse','exact-pcm'
            elif prior['source']==row['source']:
                status,basis='suspected-reuse','exact-source'
            else:
                result=api.compare(prior_fp,fp)
                status,basis=result['status'],'stemlab-fingerprint'
                detail={k:result[k] for k in ('agreement','left_start_seconds',
                    'right_start_seconds','matched_window_seconds','informative_frames') if k in result}
            require(status in STATUSES,'Unknown recording reuse status')
            counts[status]+=1
            if status!='no-match-detected':
                findings.append(dict(left=other+1,right=index+1,status=status,basis=basis,**detail))
            if status=='suspected-reuse':
                flagged.update((other,index))
            elif status=='inconclusive':
                uncertain.update((other,index))
        fingerprints.append((row,fp))
        if progress is not None and ((index+1)%10==0 or index+1==n):
            progress(f'Recordings screened: {index+1}/{n}; comparisons: {sum(counts.values())}/{pairs}')
    require(sum(counts.values())==pairs,'Incomplete reuse comparison')
    totals=Counter()
    for i,(row,_) in enumerate(rows):
        if not row['passed']:
            totals['held_acoustic']+=1
        else:
            # Suspected matches take precedence over inconclusive results.
            state=('suspected_pending' if i in flagged else
                   'inconclusive_pending' if i in uncertain else 'no_match_pending')
            totals[state]+=1
            totals[state+'_frames']+=row['frames']
    pending={k:totals[k] for k in ('held_acoustic','suspected_pending',
                                  'inconclusive_pending','no_match_pending')}
    pending.update({k+'_seconds':totals[k+'_frames']/16000 for k in
                    ('suspected_pending','inconclusive_pending','no_match_pending')})
    return dict(schema=SCHEMA,protocol=reuse.PROTOCOL,records=n,comparisons=pairs,
                counts={k:counts[k] for k in STATUSES},pending=pending,
                findings=findings,requires_human_review=bool(findings),
                independence_verified=False,formal_qualification=False,
                training_eligible=False)


def audit(plan,*,api=None,progress=None):
    candidates=[]
    def collect(directory,record,row):
        if progress is not None and (not candidates or candidates[-1][2]['cohort']!=row['cohort']):
            progress(f'Validated pending cohort {row["cohort"]}/{len(plan["cohorts"])}')
        candidates.append((directory,record,row))
        n=len(candidates)
        require(n*(n-1)//2<=MAX_PAIRS,'Complete reuse screen exceeds comparison budget')
    exact=inventory.inventory(plan,on_record=collect)
    require(len(candidates)>=2,'Require at least two audited recordings')
    if progress is not None:
        progress('Reading pinned prepared WAVs and running bounded local StemLab reuse screen')
    if api is None:
        api=reuse._api()
    rows=[(row,read_pcm(directory,record,row)) for directory,record,row in candidates]
    report=screen(rows,api,progress=progress)
    report['inventory_plan_sha256']=exact['plan_sha256']
    report['exact_inventory']=exact
    # These opaque local locators let an operator resolve findings without
    # emitting private paths or persistent spectral fingerprints.
    report['record_index']=[dict(index=i,cohort=row['cohort'],kind=row['kind'],
                                 id=record['id'])
                            for i,(_,record,row) in enumerate(candidates,1)]
    return report


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('plan',type=Path)
    ap.add_argument('--private-report',type=Path,required=True)
    args=ap.parse_args(argv)
    target=args.private_report
    require(target.is_absolute() and target.resolve()==target and target.parent.is_dir()
            and not target.exists() and not target.is_symlink(),
            'Choose a new absolute private report path')
    def progress(message):
        print('gobshite: '+message,file=sys.stderr,flush=True)
    progress('Auditing source cohorts before local acoustic reuse screening')
    report=audit(cv.read_json(args.plan),progress=progress)
    raw=json.dumps(report,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as stream:
        stream.write(raw)
    summary={k:v for k,v in report.items() if k not in ('findings','record_index')}
    summary['private_report_sha256']=hashlib.sha256(raw).hexdigest()
    print(json.dumps(summary,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
