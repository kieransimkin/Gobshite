"""Offline feedback from pinned, audited narrator screening cohorts.

A passing native gate is not human approval, accent confirmation or training yield.
"""
from pathlib import Path
from . import licensed_speech_pending as cv
from . import publisher_speech_pending as publisher
from . import librivox_demonstration_acquisition as demo
from . import librivox_speech_pending as excerpt
from . import pending_speech_inventory as pending

SCHEMA='gobshite.librivox-acoustic-history.v1'
MAX_COHORTS=32
require=pending.require


def load(path,pin):
    path=Path(path)
    require(path.is_absolute() and path.resolve()==path and not path.is_symlink()
            and not path.is_junction(),'Require canonical acoustic history manifest')
    raw=publisher.child(path.parent,path.name,cv.MAX_METADATA)
    require(cv.file_sha(raw)==pending.pin(pin),'Acoustic history digest differs')
    doc=cv.read_json(raw,cv.MAX_METADATA)
    require(isinstance(doc,dict) and set(doc)=={'schema','fingerprint','cohorts','training_authorized'}
            and doc['schema']==SCHEMA and doc['training_authorized'] is False
            and isinstance(doc['cohorts'],list) and 1<=len(doc['cohorts'])<=MAX_COHORTS,
            'Invalid acoustic history manifest')
    fingerprint=pending.pin(doc['fingerprint'])
    seen=set()
    bindings=[]
    for item in doc['cohorts']:
        require(isinstance(item,dict) and set(item)=={'directory','source_plan_sha256','results_sha256'}
                and isinstance(item['directory'],str),'Invalid acoustic cohort binding')
        root=cv.canonical_dir(item['directory'])
        require(root not in seen,'Repeated acoustic cohort')
        seen.add(root)
        plan=publisher.child(root,'source-plan.json',cv.MAX_METADATA)
        journal=publisher.child(root,'results.jsonl',cv.MAX_METADATA)
        require(cv.file_sha(plan)==pending.pin(item['source_plan_sha256'])
                and cv.file_sha(journal)==pending.pin(item['results_sha256']),
                'Pinned acoustic cohort differs')
        bindings.append((root,plan,journal,item))
    require(cv.file_sha(raw)==pin,'Acoustic history changed')
    return fingerprint,bindings


def feedback(path=None,pin=None):
    if path is None:
        require(pin is None,'Acoustic history path and digest must be paired')
        return {},None
    fingerprint,bindings=load(path,pin)
    observations={}
    for root,plan,journal,item in bindings:
        manifest=cv.read_json(plan,cv.MAX_METADATA)
        require(manifest.get('schema')==excerpt.READER_SCHEMA,'Require reader-attributed excerpt cohort')
        audit=publisher.audit(root,'librivox',fingerprint=fingerprint)
        require(audit['results_sha256']==item['results_sha256']
                and audit['training_eligible'] is False and audit['formal_qualification'] is False,
                'Acoustic audit differs')
        sources={r['id']:r for r in manifest['source_rows']}
        rows=audit['rows']
        require(len(rows)==len(sources)==audit['source_count']
                and {r['id'] for r in rows}==set(sources),'Incomplete acoustic observations')
        for row in rows:
            source=sources[row['id']]
            ident=source['reader_id']
            digest=pending.pin(source['actual_sha256'])
            require(demo.valid_source(source) and row['source_sha256']==digest
                    and type(row['speech_gate_pass']) is bool,'Acoustic source binding differs')
            observation=(ident,row['speech_gate_pass'])
            require(digest not in observations or observations[digest]==observation,
                    'Conflicting repeated acoustic observation')
            observations[digest]=observation
        require(cv.file_sha(plan)==item['source_plan_sha256']
                and cv.file_sha(journal)==item['results_sha256'],'Acoustic cohort changed during audit')
    load(path,pin)
    counts={}
    for ident,passed in observations.values():
        row=counts.setdefault(ident,{'checked':0,'accepted':0})
        row['checked']+=1
        row['accepted']+=int(passed)
    return counts,fingerprint
