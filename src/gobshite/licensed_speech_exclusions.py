"""Reuse fully audited prior cohorts as exact intake exclusions.

Local, private, bounded evidence only. Not speaker identification, acoustic
independence, a concurrent reservation service, or training authorization.
"""
from pathlib import Path
import hashlib
import json

from . import licensed_speech_pending as cv
from . import pending_speech_inventory as inventory


def require(ok,message):
    if not ok:
        raise ValueError(message)


def load(binding, *, writers=()):
    """Read a byte-pinned inventory and reject overlap with any writer tree."""
    require(isinstance(binding,dict) and set(binding)=={'path','sha256'},
            'Require pinned prior cohort inventory binding')
    expected=inventory.pin(binding['sha256'])
    path=Path(binding['path'])
    def protected(value):
        p=Path(value)
        require(p.is_absolute() and p.resolve()==p and not p.is_symlink()
                and not p.is_junction(),'Require canonical prior evidence path')
        require(not any(p.is_relative_to(w) or w.is_relative_to(p) for w in writers),
                'Separate prior evidence from new intake writers')
        return p
    path=protected(path)
    require(path.is_file(),'Missing prior inventory')
    with path.open('rb') as stream:
        raw=stream.read(cv.MAX_METADATA+1)
    require(len(raw)<=cv.MAX_METADATA and hashlib.sha256(raw).hexdigest()==expected,
            'Prior inventory bytes differ')
    def unique(pairs):
        result={}
        for k,v in pairs:
            require(k not in result,'Duplicate inventory JSON key')
            result[k]=v
        return result
    plan=json.loads(raw,object_pairs_hook=unique)
    require(isinstance(plan,dict) and plan.get('schema')==inventory.PLAN
            and isinstance(plan.get('cohorts'),list)
            and 1<=len(plan['cohorts'])<=inventory.MAX_COHORTS,
            'Invalid prior inventory')
    for entry in plan['cohorts']:
        protected(entry['directory'])
        for key in ('source_root','combined_index'):
            if key in entry:
                protected(entry[key])
        # SLR83's acquisition archive and metadata live above the cohort.
        if entry['kind']=='slr83':
            protected(Path(entry['directory']).parent)
    return path,plan


def exclusions(binding, *, writers=()):
    """Collect only after every source-specific audit succeeds."""
    path,plan=load(binding,writers=writers)
    sources,groups,pcms=set(),set(),set()
    def collect(directory,record,row):
        sources.add(inventory.pin(row['source']))
        pcms.add(inventory.pin(row['pcm']))
        # Only the same fixed Common Voice release has a comparable
        # publisher-group namespace. Do not equate other publisher IDs.
        if row['kind']=='common-voice':
            groups.add(inventory.pin(record['speaker_group_sha256']))
    report=inventory.inventory(plan,on_record=collect)
    with path.open('rb') as stream:
        raw=stream.read(cv.MAX_METADATA+1)
    require(len(raw)<=cv.MAX_METADATA and hashlib.sha256(raw).hexdigest()==binding['sha256'],
            'Prior inventory changed during audit')
    return sources,groups,pcms,{
        'inventory_sha256':binding['sha256'],
        'cohorts':report['cohorts'],'records':report['totals']['records'],
        'source_hashes':len(sources),'common_voice_groups':len(groups),
        'pcm_hashes':len(pcms),'training_eligible':False}
