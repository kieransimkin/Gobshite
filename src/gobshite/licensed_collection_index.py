"""Private workspace-wide historical collection exclusions.

Append-only audited evidence; cached history is not current corpus coverage.
No raw audio, transcripts, publisher IDs, or training authorization.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
from pathlib import Path

from . import licensed_speech_pending as cv
from . import pending_speech_inventory as inventory
from .dataset import write_jsonl

SCHEMA='gobshite.licensed-collection-index.v1'
FILENAME='licensed-collection-index.json'
LOCK='licensed-collection-index.lock'
MAX_COHORTS=256
MAX_BYTES=8*1024**2


def require(ok,message):
    if not ok:
        raise ValueError(message)


def state_path(workspace=None,*,create=False):
    from .daemon import default_workspace, initialise_workspace
    root=Path(workspace if workspace is not None else default_workspace()).expanduser().resolve()
    state=root/'.gobshite'
    require(not state.is_symlink() and state.resolve()==state and not state.is_junction(),
            'Invalid collection index state directory')
    if create:
        _,state=initialise_workspace(root)
    return state


def empty():
    return {'schema':SCHEMA,'cohorts':{},'training_eligible':False}


def validate(doc):
    require(isinstance(doc,dict) and set(doc)==set(empty()) and doc['schema']==SCHEMA
            and doc['training_eligible'] is False and isinstance(doc['cohorts'],dict)
            and len(doc['cohorts'])<=MAX_COHORTS,'Invalid collection index')
    for key,entry in doc['cohorts'].items():
        inventory.pin(key)
        require(isinstance(entry,dict) and set(entry)=={'kind','results_sha256','rows'}
                and entry['kind'] in inventory.KINDS and isinstance(entry['rows'],list)
                and 1<=len(entry['rows'])<=64,'Invalid historical cohort')
        inventory.pin(entry['results_sha256'])
        require(key==cv.row_hash(entry),'Historical cohort digest differs')
        seen=set()
        for row in entry['rows']:
            fields={'source','pcm','group'}
            require(isinstance(row,dict) and set(row)==fields,'Invalid historical record')
            identity=inventory.pin(row['source']),inventory.pin(row['pcm'])
            require(identity not in seen,'Repeated historical record')
            seen.add(identity)
            if entry['kind'] in ('common-voice','vctk'):
                inventory.pin(row['group'])
            else:
                require(row['group'] is None,'Unrelated group namespace')
    return doc


def read(state):
    state=Path(state)
    path=state/FILENAME
    require(not state.is_symlink() and state.resolve()==state and not state.is_junction()
            and not path.is_symlink() and not path.is_junction(),'Invalid collection index path')
    if not path.exists():
        return empty()
    return validate(cv.read_json(path,MAX_BYTES))


def hashes(doc):
    sources,groups,pcms=set(),set(),set()
    for entry in validate(doc)['cohorts'].values():
        for row in entry['rows']:
            sources.add(row['source'])
            pcms.add(row['pcm'])
            if entry['kind']=='common-voice':
                groups.add(row['group'])
    return sources,groups,pcms


def summary(doc):
    sources,groups,pcms=hashes(doc)
    return {'schema':SCHEMA,'cohorts':len(doc['cohorts']),
            'records':sum(len(c['rows']) for c in doc['cohorts'].values()),
            'source_hashes':len(sources),'common_voice_groups':len(groups),
            'vctk_groups':len({r['group'] for c in doc['cohorts'].values()
                               if c['kind']=='vctk' for r in c['rows']}),
            'pcm_hashes':len(pcms),'index_sha256':cv.row_hash(doc),
            'historical_exclusions_only':True,'training_eligible':False}


def audited_entries(plan):
    """Construct entries only after the entire source-specific audit succeeds."""
    collected={}
    def collect(directory,record,row):
        cohort=row['cohort']
        collected.setdefault(cohort,[]).append({
            'source':inventory.pin(row['source']),'pcm':inventory.pin(row['pcm']),
            'group':inventory.pin(record['speaker_group_sha256'])
                    if row['kind']=='common-voice' else
                    inventory.pin(record['publisher_group_sha256']) if row['kind']=='vctk' else None})
    inventory.inventory(plan,on_record=collect)
    entries={}
    for i,item in enumerate(plan['cohorts'],1):
        entry={'kind':item['kind'],'results_sha256':inventory.pin(item['results_sha256']),
               'rows':sorted(collected[i],key=lambda r:(r['source'],r['pcm']))}
        entries[cv.row_hash(entry)]=entry
    validate({**empty(),'cohorts':entries})
    return entries


class Index:
    """Caller holds the local index lease for each read-modify-write sequence."""
    def __init__(self,state):
        self.state=Path(state)
        self.doc=read(state)

    def add(self,entries):
        previous=self.doc
        updated=validate({**previous,'cohorts':{**previous['cohorts'],**entries}})
        if updated==previous:
            return summary(previous)
        require(len(json.dumps(updated,ensure_ascii=False).encode())<MAX_BYTES-1,
                'Collection index byte budget exceeded')
        path=self.state/FILENAME
        require(read(self.state)==previous,'Collection index changed during transaction')
        write_jsonl(path,[updated],overwrite=path.exists())
        self.doc=updated
        return summary(updated)

    def require_room(self):
        require(len(self.doc['cohorts'])<MAX_COHORTS,
                'Collection index capacity reached; inspect before preparing new audio')

    def register(self,plan):
        return self.add(audited_entries(plan))

    def exclusions(self):
        return hashes(self.doc)

    def vctk_groups(self):
        return {r['group'] for c in self.doc['cohorts'].values() if c['kind']=='vctk' for r in c['rows']}


@contextmanager
def locked(state):
    from .daemon import Lease
    state=cv.canonical_dir(state)
    lock=state/LOCK
    require(not lock.is_symlink() and not lock.is_junction()
            and (not lock.exists() or lock.is_file()),'Invalid collection index lock')
    with Lease(lock):
        yield Index(state)


def common_voice_plan(root,cohort,fingerprint,receipt):
    return {'schema':inventory.PLAN,'training_eligible':False,'cohorts':[
        {'kind':'common-voice','directory':str(cohort),'source_root':str(root),
         'fingerprint':fingerprint,'results_sha256':inventory.pin(receipt['results_sha256'])}]}


def main(argv=None):
    from .licensed_speech_exclusions import load
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path)
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('status')
    p=sub.add_parser('import-inventory')
    p.add_argument('inventory',type=Path)
    p.add_argument('--sha256',required=True)
    args=parser.parse_args(argv)
    state=state_path(args.workspace)
    if args.command=='status':
        result=summary(read(state))
    else:
        binding={'path':str(args.inventory),'sha256':args.sha256}
        _,plan=load(binding,writers=(state,))
        state=state_path(args.workspace,create=True)
        with locked(state) as index:
            entries=audited_entries(plan)
            _,latest=load(binding,writers=(state,))
            require(latest==plan,'Prior inventory changed during import')
            result=index.add(entries)
    print(json.dumps(result,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
