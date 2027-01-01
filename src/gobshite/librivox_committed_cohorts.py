"""Append-only index of parent-committed reader cohort evidence.

This retains private bindings, not audio or grants. It never discovers arbitrary
cohort directories and cannot make an uncommitted preparation eligible.
"""
from pathlib import Path
import math
import json

from . import licensed_speech_pending as cv
from . import pending_speech_inventory as pending
from . import publisher_speech_pending as publisher
from . import librivox_acoustic_history as acoustic
from .dataset import write_jsonl

SCHEMA='gobshite.librivox-committed-cohorts.v1'
FILENAME='librivox-committed-cohorts.json'
MAX_COHORTS=1024
MAX_PAGES=MAX_COHORTS//acoustic.MAX_COHORTS
require=pending.require


def paths(state):
    state=cv.canonical_dir(str(state))
    files=(state/FILENAME,state/(FILENAME+'.lock'))
    for path in files:
        require(path.resolve()==path and not path.is_symlink() and not path.is_junction()
                and (not path.exists() or path.is_file()),'Invalid committed cohort index path')
    return state,*files


def validate(doc,state):
    require(isinstance(doc,dict) and set(doc)=={'schema','cohorts','training_authorized'}
            and doc['schema']==SCHEMA and doc['training_authorized'] is False
            and isinstance(doc['cohorts'],list) and len(doc['cohorts'])<=MAX_COHORTS,
            'Invalid committed cohort index')
    seen=set()
    for row in doc['cohorts']:
        require(isinstance(row,dict) and set(row)=={'directory','source_plan_sha256','results_sha256',
                'fingerprint','config_sha256','committed_epoch'}
                and isinstance(row['directory'],str),'Invalid committed cohort entry')
        root=Path(row['directory'])
        require(root.is_absolute() and not root.is_relative_to(state)
                and not state.is_relative_to(root) and str(root)==row['directory']
                and root not in seen,'Repeated or overlapping committed cohort')
        seen.add(root)
        for field in ('source_plan_sha256','results_sha256','fingerprint','config_sha256'):
            pending.pin(row[field])
        stamp=row['committed_epoch']
        require(type(stamp) in (int,float) and math.isfinite(stamp) and 0<=stamp<10**11,
                'Invalid committed cohort timestamp')
    return doc


def read(state,path):
    if not path.exists():
        return {'schema':SCHEMA,'cohorts':[],'training_authorized':False}
    return validate(cv.read_json(publisher.child(state,path.name,cv.MAX_METADATA),cv.MAX_METADATA),state)


def merge(state,groups):
    """Add only bindings already checked against an authorized parent status."""
    from .daemon import Lease
    state,path,lock=paths(state)
    if not groups:
        return read(state,path)['cohorts']
    with Lease(lock):
        state,path,_=paths(state)
        doc=read(state,path)
        previous={r['directory']:r for r in doc['cohorts']}
        changed=False
        for stamp,config,fingerprint,cohorts in groups:
            for item in cohorts:
                root=cv.canonical_dir(item['directory'])
                plan=publisher.child(root,'source-plan.json',cv.MAX_METADATA)
                journal=publisher.child(root,'results.jsonl',cv.MAX_METADATA)
                require(cv.file_sha(plan)==item['source_plan_sha256']
                        and cv.file_sha(journal)==item['results_sha256'],
                        'Committed cohort changed before archival')
                row={**item,'fingerprint':fingerprint,'config_sha256':config,'committed_epoch':stamp}
                old=previous.get(item['directory'])
                if old is not None:
                    require(all(old[k]==v for k,v in row.items() if k!='committed_epoch'),
                            'Conflicting committed cohort index binding')
                    continue
                require(len(doc['cohorts'])<MAX_COHORTS,'Committed cohort index full; preserve historical evidence')
                doc['cohorts'].append(row)
                previous[item['directory']]=row
                changed=True
        validate(doc,state)
        if changed:
            require(len((json.dumps(doc,ensure_ascii=False,sort_keys=True)+'\n').encode('utf-8'))
                    <=cv.MAX_METADATA,'Committed cohort index exceeds byte budget')
            write_jsonl(path,[doc],overwrite=path.exists())
        return doc['cohorts']


def select(rows,*,fingerprint=None,page=0):
    require(type(page) is int and 0<=page<MAX_PAGES,
            'Invalid historical cohort page')
    if fingerprint is not None:
        pending.pin(fingerprint)
    if not rows:
        return None,[]
    # Newest first; stable insertion ordinal breaks equal timestamps.
    ranked=sorted(enumerate(rows),key=lambda pair:(pair[1]['committed_epoch'],pair[0]),reverse=True)
    if fingerprint is None:
        fingerprint=ranked[0][1]['fingerprint']
    selected=[{k:row[k] for k in ('directory','source_plan_sha256','results_sha256')}
              for _,row in ranked if row['fingerprint']==fingerprint]
    start=page*acoustic.MAX_COHORTS
    return fingerprint,selected[start:start+acoustic.MAX_COHORTS]
