"""Authenticated panel bridge for host-pinned licensed excerpt review.

Browser input is limited to opaque task IDs and exact evidence pins.
The private review store records usefulness, never corpus admission.
"""
import base64
import json
import os
from pathlib import Path
import sys
import tempfile

from . import librivox_acoustic_history as acoustic
from . import librivox_review_feedback as human
from . import librivox_speech_pending as excerpt
from . import licensed_speech_pending as cv
from . import publisher_speech_pending as publisher
from . import pending_speech_inventory as pending
from .dataset import write_jsonl

MAX_BODY=4096
HISTORY='GOBSHITE_PANEL_LIBRIVOX_HISTORY'
PIN=HISTORY+'_SHA256'
STATE='GOBSHITE_PANEL_STATE'
MODEL='GOBSHITE_PANEL_LIBRIVOX_MODEL_SHA256'
PAGE='GOBSHITE_PANEL_LIBRIVOX_HISTORY_PAGE'
require=pending.require


def tasks(history,pin):
    fingerprint,bindings=acoustic.load(history,pin)
    output={}
    for root,plan,journal,item in bindings:
        manifest=cv.read_json(plan,cv.MAX_METADATA)
        require(manifest.get('schema')==excerpt.READER_SCHEMA,'Require reader-attributed cohort')
        rows=publisher.jsonl(journal)
        sources={r['id']:r for r in manifest['source_rows']}
        require(len(rows)==len(sources)<=excerpt.MAX_CASES
                and {r['id'] for r in rows}==set(sources),'Incomplete excerpt journal')
        for row in rows:
            if row['speech_gate_pass'] is not True:
                continue
            ident=cv.row_hash([item['source_plan_sha256'],item['results_sha256'],row['id']])
            require(ident not in output,'Repeated review task')
            output[ident]=(root,item,row,sources[row['id']])
        require(cv.file_sha(plan)==item['source_plan_sha256']
                and cv.file_sha(journal)==item['results_sha256'],'Review inputs changed')
    return fingerprint,output


def store_document(store,fingerprint):
    if not store.exists():
        return {'schema':human.SCHEMA,'fingerprint':fingerprint,
                'cohorts':[],'training_authorized':False}
    pin=cv.file_sha(store)
    doc,_=human.read(store,pin)
    require(doc['fingerprint']==fingerprint,'Review store model differs')
    return doc


def decision_map(doc):
    result={}
    for cohort in doc['cohorts']:
        for row in cohort['decisions']:
            key=cv.row_hash([cohort['source_plan_sha256'],cohort['results_sha256'],row['id']])
            require(key not in result,'Repeated decision')
            result[key]=row
    return result


def audit_task(fingerprint,task):
    root,item,row,source=task
    audit=publisher.audit(root,'librivox',fingerprint=fingerprint)
    require(audit['results_sha256']==item['results_sha256']
            and cv.file_sha(root/'source-plan.json')==item['source_plan_sha256'],
            'Review cohort changed')
    matches=[r for r in audit['rows'] if r['id']==row['id']]
    require(len(matches)==1 and matches[0]['speech_gate_pass'] is True
            and matches[0]['pcm_sha256']==row['pcm_sha256']
            and matches[0]['source_sha256']==source['actual_sha256'],
            'Review task evidence differs')
    return matches[0]


def dispatch(history,pin,store,req):
    from .daemon import Lease
    store=human.store_path(store)
    fingerprint,items=tasks(history,pin)
    _,bindings=acoustic.load(history,pin)
    protected=[Path(history),*(binding[0] for binding in bindings)]
    lock=human.store_path(store.with_name(store.name+'.lock'))
    require(not any(p.is_relative_to(x) or x.is_relative_to(p)
                    for p in (store,lock) for x in protected),
            'Separate review store from evidence')
    require(isinstance(req,dict),'Invalid request')
    op=req.get('operation')
    doc=store_document(store,fingerprint)
    decisions=decision_map(doc)
    if op=='licensed-review-list' and set(req)=={'operation'}:
        return {'history_sha256':pin,'tasks':[{'task_id':key,'pcm_sha256':pending.pin(row['pcm_sha256']),
                 'reader_id':source['reader_id'],'frames':row['frames'],'rate':row['rate'],
                 'decision':decisions[key]['decision'] if key in decisions else None}
                 for key,(_,_,row,source) in items.items()],'training_authorized':False}
    require(req.get('history_sha256')==pin,'Review history changed')
    key=pending.pin(req.get('task_id'))
    task=items[key]
    row=task[2]
    require(req.get('pcm_sha256')==row['pcm_sha256'],'Review PCM changed')
    if op=='licensed-review-audio' and set(req)=={'operation','history_sha256','task_id','pcm_sha256'}:
        audited=audit_task(fingerprint,task)
        data=publisher.child(task[0],row['id']+'.wav',2*excerpt.RATE*excerpt.SECONDS+65536).read_bytes()
        require(cv.sha(data)==audited['wav_sha256'],'Review WAV changed')
        return {'wav_base64':base64.b64encode(data).decode('ascii')}
    if op=='licensed-review-save' and set(req)=={'operation','history_sha256','task_id','pcm_sha256','decision','confirmed'}:
        require(req['confirmed'] is True and req['decision'] in ('useful','not-useful'),
                'Require explicit human listening judgment')
        with Lease(lock):
            store=human.store_path(store)
            fingerprint,latest=tasks(history,pin)
            require(latest[key]==task,'Review task changed')
            audit_task(fingerprint,task)
            doc=store_document(store,fingerprint)
            previous=decision_map(doc).get(key)
            receipt={'id':row['id'],'pcm_sha256':row['pcm_sha256'],'decision':req['decision'],
                     'evidence_sha256':cv.row_hash({'task_id':key,'pcm_sha256':row['pcm_sha256'],
                        'decision':req['decision'],'attestation':'operator-confirmed-listening-v1'})}
            if previous is not None:
                require(previous==receipt,'Existing judgment differs; retain original decision')
            else:
                binding=task[1]
                cohort=next((c for c in doc['cohorts'] if c['directory']==str(task[0])),None)
                if cohort is None:
                    require(len(doc['cohorts'])<human.MAX_COHORTS,'Review store capacity reached')
                    cohort={**binding,'decisions':[]}
                    doc['cohorts'].append(cohort)
                require(all(cohort[k]==v for k,v in binding.items()),'Stored cohort binding differs')
                cohort['decisions'].append(receipt)
                # The selected cohort has just passed the full publisher audit.
                # Rebuild the cross-cohort chapter index from exact metadata
                # pins; do not reread historical audio on every judgment.
                # Discovery feedback still performs a full audio audit.
                with tempfile.TemporaryDirectory(prefix='.review-',dir=store.parent) as tmp:
                    candidate=Path(tmp)/'review.json'
                    write_jsonl(candidate,[doc])
                    human.observation_index(candidate,cv.file_sha(candidate),verify_audio=False)
                write_jsonl(store,[doc],overwrite=store.exists())
            return {'task_id':key,'pcm_sha256':row['pcm_sha256'],'decision':receipt['decision'],
                    'training_authorized':False}
    raise ValueError('Unknown licensed review request')


def configured_dispatch(req):
    """Rebuild a deterministic, private snapshot from host-authorized jobs.

    A browser never selects a schedule or path. If the completed cohort set
    changes between requests, the existing packet pin rejects stale actions.
    The explicit pinned history remains a deliberate host override.
    """
    require(isinstance(req,dict),'Invalid review request')
    history=os.environ.get(HISTORY)
    pin=os.environ.get(PIN)
    require(bool(history)==bool(pin),'Pair the explicit history and digest')
    base=human.store_path(os.environ[human.STORE_ENV])
    op=req.get('operation')
    scoped='model_sha256' in req or 'page' in req
    if scoped:
        require('model_sha256' in req and 'page' in req,'Incomplete historical review selection')
        requested=pending.pin(req['model_sha256'])
        page=req['page']
        require(type(page) is int and 0<=page<8,'Invalid historical cohort page')
        req={k:v for k,v in req.items() if k not in ('model_sha256','page')}
    if history:
        if op=='licensed-review-catalogue' and set(req)=={'operation'} and not scoped:
            return {'models':[],'default_model':None,'training_authorized':False}
        require(not scoped,'Explicit history cannot be changed by the browser')
        fingerprint,_=acoustic.load(history,pin)
        return dispatch(history,pin,human.model_store(base,fingerprint),req)
    from . import licensed_speech_schedule as speech
    from . import licensed_speech_queue as queue
    from . import librivox_scheduled_acoustic_feedback as scheduled
    from . import librivox_committed_cohorts as archive
    require(not (os.environ.get(speech.ENV) and os.environ.get(queue.ENV)),
            'Choose a configured preparation schedule or queue')
    state=speech.local(os.environ[STATE],directory=True)
    _,index,lock=archive.paths(state)
    require(base not in (index,lock) and base.with_name(base.name+'.lock') not in (index,lock),
            'Separate review store from committed cohort index')
    from . import librivox_review_catalogue as catalogue
    cache=state/catalogue.DIRECTORY
    require(not base.is_relative_to(cache) and not cache.is_relative_to(base),
            'Separate review store from catalogue shards')
    fingerprint=os.environ.get(MODEL)
    if fingerprint:
        pending.pin(fingerprint)
    elif base.exists():
        doc,_=human.read(base,cv.file_sha(base))
        fingerprint=doc['fingerprint']
    raw_page=os.environ.get(PAGE,'0')
    require(raw_page in tuple(str(i) for i in range(archive.MAX_COHORTS//acoustic.MAX_COHORTS)),
            'Invalid historical cohort page')
    if op=='licensed-review-catalogue':
        require(set(req)=={'operation'} and not scoped,'Invalid historical catalogue request')
        rows=scheduled.refresh_index(state)
        counts={}
        for row in rows:
            model=row['fingerprint']
            counts[model]=counts.get(model,0)+1
        default=fingerprint if fingerprint in counts else archive.select(rows)[0]
        summaries=catalogue.summarize(state,rows)
        models=[]
        for model,n in sorted(counts.items()):
            summary=summaries[model]
            store=human.model_store(base,model)
            decisions=decision_map(store_document(store,model))
            eligible=summary['task_ids']
            models.append({'model_sha256':model,'cohorts':n,'pages':(n+31)//32,
                           'eligible_excerpts':len(eligible),
                           'unreviewed_excerpts':len(eligible-set(decisions)),
                           'unavailable_cohorts':summary['unavailable_cohorts']})
        return {'models':models,'default_model':default,'training_authorized':False}
    if scoped:
        fingerprint=requested
    else:
        page=int(raw_page)
    with tempfile.TemporaryDirectory(prefix='gobshite-licensed-review-') as tmp:
        destination=Path(tmp).resolve()/'acoustic-history.json'
        path,pin=scheduled.snapshot(state,destination,fingerprint=fingerprint,page=page)
        if path is None:
            require(req=={'operation':'licensed-review-list'},'No completed reader review tasks')
            return {'history_sha256':cv.row_hash({'schema':acoustic.SCHEMA,'cohorts':[]}),
                    'tasks':[],'training_authorized':False}
        selected,_=acoustic.load(path,pin)
        store=human.model_store(base,selected)
        return dispatch(path,pin,store,req)


def main():
    try:
        raw=sys.stdin.buffer.read(MAX_BODY+1)
        require(len(raw)<=MAX_BODY,'Request exceeds bound')
        result=configured_dispatch(json.loads(raw))
        print(json.dumps(result,allow_nan=False,separators=(',',':')))
        return 0
    except Exception:
        print('Licensed review unavailable',file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
