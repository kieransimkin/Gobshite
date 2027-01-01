"""Rebuildable per-cohort metadata projections for historical catalogue counts.

Shards are advisory display evidence, never an authorization or a substitute
for the canonical task lookup, selected-cohort audit or ranking feedback audit.
"""
from pathlib import Path
import json
from . import licensed_speech_pending as cv
from . import librivox_review_feedback as human
from . import librivox_speech_pending as excerpt
from . import librivox_reader_discovery as discovery
from . import pending_speech_inventory as pending
from . import publisher_speech_pending as publisher
from .dataset import write_jsonl

SCHEMA='gobshite.librivox-review-catalogue-shard.v1'
DIRECTORY='librivox-review-catalogue'
MAX_SHARD=8192
require=pending.require


def projection(plan_raw,journal_raw,row):
    manifest=json.loads(plan_raw,object_pairs_hook=human.unique_keys)
    require(manifest.get('schema')==excerpt.READER_SCHEMA,'Require reader-attributed cohort')
    sources=manifest['source_rows']
    results=[json.loads(line,object_pairs_hook=human.unique_keys) for line in journal_raw.splitlines()]
    require(1<=len(sources)==len(results)<=excerpt.MAX_CASES,'Incomplete catalogue evidence')
    by_id={r['id']:r for r in sources}
    require(len(by_id)==len(sources) and len({r['id'] for r in results})==len(results)
            and set(by_id)=={r['id'] for r in results},'Duplicate or missing catalogue row')
    ids=[]
    for result in results:
        source=by_id[result['id']]
        require(source['reader_id'] in discovery.READERS and
                result['actual_sha256']==pending.pin(source['actual_sha256'])
                and result['model_fingerprint']==row['fingerprint']
                and result['training_eligible'] is False and result['accent_confirmed'] is False
                and type(result['speech_gate_pass']) is bool,'Invalid catalogue observation')
        if result['speech_gate_pass']:
            pending.pin(result['pcm_sha256'])
            ids.append(cv.row_hash([row['source_plan_sha256'],row['results_sha256'],result['id']]))
    return ids


def shard(state,row,*,stats=None):
    """Verify live metadata pins even on a warm hit, never open audio."""
    state=cv.canonical_dir(str(state))
    root=cv.canonical_dir(row['directory'])
    directory=state/DIRECTORY
    require(not directory.is_symlink() and not directory.is_junction()
            and directory.resolve()==directory,'Invalid catalogue shard directory')
    require(not directory.is_relative_to(root) and not root.is_relative_to(directory),
            'Separate catalogue cache from cohort evidence')
    directory.mkdir(mode=0o700,exist_ok=True)
    directory=cv.canonical_dir(directory)
    binding={k:row[k] for k in ('directory','source_plan_sha256','results_sha256','fingerprint')}
    key=cv.row_hash(binding)
    path=directory/(key+'.json')
    require(not path.is_symlink() and not path.is_junction() and path.resolve()==path,
            'Invalid catalogue shard path')
    plan=human.pinned_bytes(root/'source-plan.json',row['source_plan_sha256'])
    journal=human.pinned_bytes(root/'results.jsonl',row['results_sha256'])
    if stats is not None:
        stats['metadata_bytes']+=len(plan)+len(journal)
    if path.exists():
        try:
            doc=cv.read_json(publisher.child(directory,path.name,MAX_SHARD),MAX_SHARD)
            require(isinstance(doc,dict) and set(doc)=={'schema','binding_sha256','task_ids'}
                    and doc['schema']==SCHEMA and doc['binding_sha256']==key
                    and isinstance(doc['task_ids'],list) and len(doc['task_ids'])<=excerpt.MAX_CASES
                    and len(set(doc['task_ids']))==len(doc['task_ids']),
                    'Invalid catalogue shard')
            for ident in doc['task_ids']:
                pending.pin(ident)
            if stats is not None:
                stats['hits']+=1
            return doc['task_ids']
        except (OSError,ValueError,TypeError,KeyError):
            # A malformed advisory cache must not override canonical evidence.
            # Do not overwrite an unrelated or damaged file.
            if stats is not None:
                stats['invalid_shards']+=1
    ids=projection(plan,journal,row)
    if stats is not None:
        stats['misses']+=1
    if not path.exists():
        try:
            write_jsonl(path,[{'schema':SCHEMA,'binding_sha256':key,'task_ids':ids}])
        except FileExistsError:
            pass
    return ids


def summarize(state,rows,*,stats=None):
    """Advisory unique task IDs and unavailable-cohort counts per model."""
    groups={}
    for row in rows:
        model=row['fingerprint']
        group=groups.setdefault(model,{'task_ids':set(),'unavailable_cohorts':0})
        try:
            group['task_ids'].update(shard(state,row,stats=stats))
        except (OSError,ValueError,KeyError,TypeError):
            group['unavailable_cohorts']+=1
    return groups


def benchmark(*,cohorts=256,excerpts=10,repeats=3):
    """Reproducible synthetic metadata-only cold/warm catalogue benchmark."""
    import tempfile
    import time
    import platform
    import sys
    require(type(cohorts) is int and 1<=cohorts<=1024
            and type(excerpts) is int and 1<=excerpts<=excerpt.MAX_CASES
            and type(repeats) is int and 1<=repeats<=20,'Invalid benchmark bounds')
    model='a'*64
    with tempfile.TemporaryDirectory(prefix='gobshite-review-benchmark-') as tmp:
        root=Path(tmp).resolve()
        state=root/'state'
        state.mkdir()
        rows=[]
        for i in range(cohorts):
            directory=root/f'cohort-{i:04d}'
            directory.mkdir()
            sources=[]
            results=[]
            for j in range(excerpts):
                source={'id':cv.row_hash([i,j,'id']),'reader_id':'2487',
                        'actual_sha256':cv.row_hash([i,j,'chapter'])}
                sources.append(source)
                results.append({**source,'model_fingerprint':model,
                    'training_eligible':False,'accent_confirmed':False,
                    'speech_gate_pass':j%3!=0,'pcm_sha256':cv.row_hash([i,j,'pcm']),
                    'candidates':[{'start_frame':k*16000,'score':{'passes':True,
                        'speech_segments':[{'start':a,'end':a+1,'score':0.9}
                                           for a in range(32)]}} for k in range(6)]})
            plan=directory/'source-plan.json'
            journal=directory/'results.jsonl'
            write_jsonl(plan,[{'schema':excerpt.READER_SCHEMA,'source_rows':sources}])
            write_jsonl(journal,results)
            rows.append({'directory':str(directory),'source_plan_sha256':cv.file_sha(plan),
                         'results_sha256':cv.file_sha(journal),'fingerprint':model})
        measurements=[]
        expected=cohorts*sum(j%3!=0 for j in range(excerpts))
        for index in range(repeats+1):
            stats={'hits':0,'misses':0,'metadata_bytes':0,'invalid_shards':0}
            start=time.perf_counter()
            groups=summarize(state,rows,stats=stats)
            elapsed=time.perf_counter()-start
            group=groups[model]
            require(group['unavailable_cohorts']==0 and len(group['task_ids'])==expected,
                    'Synthetic benchmark projection differs')
            require(stats['hits']==(0 if index==0 else cohorts)
                    and stats['misses']==(cohorts if index==0 else 0),
                    'Unexpected benchmark cache reuse')
            measurements.append({'phase':'cold' if index==0 else 'warm',
                                 'elapsed_seconds':elapsed,**stats})
        sizes=[p.stat().st_size for p in (state/DIRECTORY).glob('*.json')]
        return {'schema':'gobshite.review-catalogue-benchmark.v1',
                'scope':'synthetic metadata projections only; no audio or inference',
                'python':sys.version.split()[0],'platform':platform.platform(),
                'cohorts':cohorts,'excerpts_per_cohort':excerpts,'eligible_excerpts':expected,
                'cache_bytes':sum(sizes),'measurements':measurements,
                'training_authorized':False}


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cohorts',type=int,default=256)
    parser.add_argument('--excerpts',type=int,default=10)
    parser.add_argument('--repeats',type=int,default=3)
    args=parser.parse_args()
    print(json.dumps(benchmark(cohorts=args.cohorts,excerpts=args.excerpts,
                               repeats=args.repeats),sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
