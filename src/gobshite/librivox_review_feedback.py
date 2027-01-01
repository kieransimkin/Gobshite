"""Private operator-reviewed excerpt feedback; not corpus admission or rights evidence."""
from pathlib import Path
import json
import os
from . import licensed_speech_pending as cv
from . import publisher_speech_pending as publisher
from . import librivox_speech_pending as excerpt
from . import librivox_reader_discovery as discovery
from . import pending_speech_inventory as pending

SCHEMA='gobshite.librivox-human-review-feedback.v1'
ENV='GOBSHITE_LIBRIVOX_REVIEW_HISTORY'
PIN_ENV=ENV+'_SHA256'
STORE_ENV='GOBSHITE_LIBRIVOX_REVIEW_STORE'
MAX_COHORTS=1024
MAX_FEEDBACK_COHORTS=256
require=pending.require


def pinned_bytes(path,pin):
    """Parse the exact bounded bytes whose digest was verified."""
    path=Path(path)
    path=publisher.child(path.parent,path.name,cv.MAX_METADATA)
    with path.open('rb') as stream:
        raw=stream.read(cv.MAX_METADATA+1)
    require(len(raw)<=cv.MAX_METADATA and cv.sha(raw)==pending.pin(pin),
            'Pinned review evidence differs')
    return raw


def unique_keys(pairs):
    result={}
    for key,value in pairs:
        require(key not in result,'Duplicate JSON key')
        result[key]=value
    return result


def pinned_json(path,pin):
    return json.loads(pinned_bytes(path,pin),object_pairs_hook=unique_keys)


def pinned_journal(path,pin):
    return [json.loads(line,object_pairs_hook=unique_keys)
            for line in pinned_bytes(path,pin).splitlines()]


def read(path,pin):
    path=Path(path)
    require(path.is_absolute() and path.resolve()==path and not path.is_symlink()
            and not path.is_junction(),'Require canonical private review manifest')
    raw=pinned_bytes(path,pin)
    doc=json.loads(raw,object_pairs_hook=unique_keys)
    require(isinstance(doc,dict)
            and set(doc)=={'schema','fingerprint','cohorts','training_authorized'}
            and doc['schema']==SCHEMA and doc['training_authorized'] is False
            and isinstance(doc['cohorts'],list) and 1<=len(doc['cohorts'])<=MAX_COHORTS,
            'Invalid review history manifest')
    pending.pin(doc['fingerprint'])
    return doc,raw


def observation_index(path,pin,*,verify_audio=True,cohort_chapters=None):
    """Build a chapter-keyed index from exact manifest/plan/journal pins.

    Metadata mode is for appending an already fully audited selected cohort.
    It never constitutes an audio audit or authorizes ranking feedback.
    """
    doc,_=read(path,pin)
    if verify_audio:
        require(len(doc['cohorts'])<=MAX_FEEDBACK_COHORTS,'Feedback audit cohort budget exceeded; select a bounded manifest')
    observations={}
    chapters_by_cohort=[]
    seen=set()
    for item in doc['cohorts']:
        require(isinstance(item,dict)
                and set(item)=={'directory','source_plan_sha256','results_sha256','decisions'}
                and isinstance(item['directory'],str) and isinstance(item['decisions'],list)
                and 1<=len(item['decisions'])<=excerpt.MAX_CASES,'Invalid reviewed cohort')
        root=cv.canonical_dir(item['directory'])
        require(root not in seen,'Repeated reviewed cohort')
        seen.add(root)
        plan=publisher.child(root,'source-plan.json',cv.MAX_METADATA)
        journal=publisher.child(root,'results.jsonl',cv.MAX_METADATA)
        manifest=pinned_json(plan,item['source_plan_sha256'])
        # Read and parse each metadata file from the same verified bytes.
        journal_rows=pinned_journal(journal,item['results_sha256'])
        require(manifest.get('schema')==excerpt.READER_SCHEMA,'Require reader-attributed cohort')
        source_rows=manifest['source_rows']
        if verify_audio:
            audited=publisher.audit(root,'librivox',fingerprint=doc['fingerprint'])
            require(audited['results_sha256']==item['results_sha256']
                    and audited['training_eligible'] is False and audited['formal_qualification'] is False,
                    'Reviewed cohort audit differs')
            result_rows=audited['rows']
            require(len(result_rows)==audited['source_count'],'Incomplete reviewed source evidence')
        else:
            result_rows=journal_rows
        require(isinstance(source_rows,list) and isinstance(result_rows,list)
                and 1<=len(source_rows)==len(result_rows)<=excerpt.MAX_CASES,
                'Incomplete reviewed source evidence')
        sources={r['id']:r for r in source_rows}
        results={r['id']:r for r in result_rows}
        require(len(sources)==len(results)==len(source_rows)
                and set(sources)==set(results),'Incomplete reviewed source evidence')
        decided=set()
        chapters={}
        for decision in item['decisions']:
            require(isinstance(decision,dict)
                    and set(decision)=={'id','pcm_sha256','decision','evidence_sha256'}
                    and isinstance(decision['id'],str) and decision['id'] in results
                    and decision['id'] not in decided
                    and decision['decision'] in ('useful','not-useful'),
                    'Invalid explicit review decision')
            pending.pin(decision['evidence_sha256'])
            ident=decision['id']
            decided.add(ident)
            row,source=results[ident],sources[ident]
            require(row['speech_gate_pass'] is True
                    and row['training_eligible'] is False
                    and row['accent_confirmed'] is False
                    and row['model_fingerprint']==doc['fingerprint']
                    and row['pcm_sha256']==pending.pin(decision['pcm_sha256'])
                    and row['source_sha256' if verify_audio else 'actual_sha256']==source['actual_sha256']
                    and source['reader_id'] in discovery.READERS,'Review excerpt binding differs')
            key=pending.pin(source['actual_sha256'])
            value=(source['reader_id'],decision['decision'],decision['pcm_sha256'])
            require(key not in observations or observations[key]==value,
                    'Conflicting repeated human review')
            observations[key]=value
            chapters[key]=source['reader_id']
        chapters_by_cohort.append(chapters)
        require(cv.file_sha(plan)==item['source_plan_sha256']
                and cv.file_sha(journal)==item['results_sha256'],'Reviewed cohort changed')
    read(path,pin)
    if cohort_chapters is not None:
        cohort_chapters.extend(chapters_by_cohort)
    return observations,doc['fingerprint']


def feedback(path=None,pin=None):
    """Re-audit every contributing cohort before using human feedback."""
    if path is None:
        require(pin is None,'Review history path and digest must be paired')
        return {},None
    observations,fingerprint=observation_index(path,pin,verify_audio=True)
    counts={}
    for reader,decision,_ in observations.values():
        row=counts.setdefault(reader,{'checked':0,'accepted':0})
        row['checked']+=1
        row['accepted']+=int(decision=='useful')
    return counts,fingerprint


def store_path(value):
    path=Path(value)
    require(path.is_absolute() and path.resolve()==path and path.parent.is_dir()
            and not path.is_symlink() and not path.is_junction()
            and (not path.exists() or path.is_file()),
            'Require canonical private review store file')
    return path


def model_store(base,fingerprint):
    """Stable per-model sibling file, retaining a compatible legacy store."""
    base=store_path(base)
    pending.pin(fingerprint)
    if base.exists():
        doc,_=read(base,cv.file_sha(base))
        if doc['fingerprint']==fingerprint:
            return base
    return store_path(base.with_name(base.name+'.model-'+fingerprint+'.json'))


def snapshot(destination,*,fingerprint=None,workspace=None,selection_report=None):
    path=os.environ.get(ENV)
    pin=os.environ.get(PIN_ENV)
    require(bool(path)==bool(pin),'Review history path and digest must be paired')
    store=os.environ.get(STORE_ENV)
    require(not (store and path),'Choose either pinned review history or panel review store')
    if store:
        store=store_path(store)
        if fingerprint is not None:
            store=model_store(store,fingerprint)
        if not store.exists():
            return None,None
        # Atomic panel publication means each reader observes a complete
        # document. Concurrent replacement may fail closed, never mix bytes.
        path=store
        pin=cv.file_sha(store)
    if not path:
        return None,None
    doc,raw=read(path,pin)
    if store and len(doc['cohorts'])>MAX_FEEDBACK_COHORTS:
        # Validate all chapter bindings and conflicts before sampling, without
        # treating metadata as audio qualification. Audit selected audio later.
        from . import librivox_review_sampling as sampling
        from . import licensed_speech_priority as coverage
        chapters=[]
        observation_index(path,pin,verify_audio=False,cohort_chapters=chapters)
        require(len(chapters)==len(doc['cohorts']),'Review population changed')
        gaps,coverage_pin,status=coverage.coverage_feedback(workspace)
        indices,report=sampling.select(chapters,budget=MAX_FEEDBACK_COHORTS,gaps=gaps)
        selected={**doc,'cohorts':[doc['cohorts'][i] for i in indices]}
        if selection_report is not None:
            selection_report.update({**report,'source_store_sha256':pin,
                                     'coverage_sha256':coverage_pin,'coverage_status':status,
                                     'model_fingerprint':doc['fingerprint']})
        raw=(json.dumps(selected,ensure_ascii=False,sort_keys=True)+'\n').encode('utf-8')
        pin=cv.sha(raw)
        if selection_report is not None:
            selection_report['selected_manifest_sha256']=pin
    destination=Path(destination)
    require(destination.is_absolute() and destination.resolve()==destination
            and destination.parent.is_dir() and not destination.exists()
            and not destination.is_symlink() and not destination.is_junction(),
            'Require fresh private review snapshot')
    with os.fdopen(os.open(destination,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as stream:
        stream.write(raw)
    require(cv.file_sha(destination)==pin,'Review snapshot differs')
    return destination,pin
