"""Assemble private acoustic feedback from committed preparation schedules."""
from __future__ import annotations

import math
import os
from pathlib import Path

from . import licensed_speech_schedule as speech
from . import licensed_speech_queue as queue
from . import licensed_speech_pending as cv
from . import librivox_acoustic_history as acoustic
from . import publisher_speech_pending as publisher
from .dataset import write_jsonl

require=speech.require


def snapshot(state,destination):
    """Use committed batches from quiescent configured reader schedules.

    Select the model fingerprint of the most recent committed batch,
    then retain at most 32 cohorts of that model, newest schedule first.
    Missing, running or blocked schedules provide no observations.
    """
    state=speech.local(str(state),directory=True)
    single=os.environ.get(speech.ENV)
    queued=os.environ.get(queue.ENV)
    require(not (single and queued),'Choose one licensed preparation configuration')
    if not single and not queued:
        return None,None
    jobs=[]
    queue_pin=None
    if queued:
        queue_pin,entries=queue.inventory(queued,state)
        for ident,entry in entries.items():
            jobs.append((entry['config'],entry['sha256'],(queued,queue_pin,ident)))
    else:
        path=speech.local(single)
        jobs.append((path,speech.file_sha(path),None))
    groups=[]
    for config,pin,context in jobs:
        queue.pinned(config,pin)
        obj=cv.read_json(config,64*1024)
        require(isinstance(obj,dict) and obj.get('schema')==speech.SCHEMA,
                'Invalid acoustic preparation configuration')
        if obj.get('kind')!='librivox-reader':
            continue
        job=speech.LicensedSpeechSchedule(state,config=config,queue=context)
        require(not job.path.is_symlink() and not job.path.is_junction(),
                'Invalid preparation status path')
        if not job.path.exists():
            continue
        status_pin=speech.file_sha(job.path)
        status=cv.read_json(job.path,64*1024)
        require(isinstance(status,dict) and status.get('schema')==speech.STATUS
                and status.get('config_sha256')==pin
                and status.get('training_authorized') is False
                and status.get('status') in ('waiting','running','blocked','complete'),
                'Invalid preparation status for acoustic feedback')
        if status['status'] not in ('waiting','complete'):
            continue
        cfg=speech.load(config,state)
        require(cfg['config_sha256']==pin
                and speech.queue_reservation(state,config,pin,context)==job.path,
                'Preparation authorization changed')
        completed,_,pins=job.prior(cfg,0)
        require((status['status']=='complete' and completed==cfg['max_batches'])
                or (status['status']=='waiting' and completed<cfg['max_batches']),
                'Inconsistent committed preparation progress')
        if not completed:
            continue
        # Waiting is quiescent: refuse extra or partially produced batches.
        expected={f'batch-{i:04d}' for i in range(1,completed+1)}
        require({p.name for p in cfg['output_root'].iterdir()}==expected,
                'Unexpected or incomplete preparation output inventory')
        finished=status.get('finished_epoch')
        require(type(finished) in (int,float) and math.isfinite(finished) and finished>=0,
                'Invalid preparation completion time')
        entries=[]
        for i,batch in enumerate(pins,1):
            root=speech.local(str(speech.cohort_path(cfg,i)),directory=True)
            reserved=publisher.child(cfg['output_root']/f'batch-{i:04d}','plan.json',cv.MAX_METADATA)
            manifest=publisher.child(root,'source-plan.json',cv.MAX_METADATA)
            journal=publisher.child(root,'results.jsonl',cv.MAX_METADATA)
            require(cv.file_sha(reserved)==cv.file_sha(manifest)==batch['plan_sha256']
                    and cv.file_sha(journal)==batch['results_sha256'],
                    'Committed preparation batch evidence differs')
            entries.append({'directory':str(root),'source_plan_sha256':batch['plan_sha256'],
                            'results_sha256':batch['results_sha256']})
        speech.check_live_pins(config,cfg)
        require(speech.file_sha(job.path)==status_pin,'Preparation status changed')
        groups.append((finished,pin,cfg['model_fingerprint'],entries))
    if queued:
        queue.pinned(queued,queue_pin)
    if not groups:
        return None,None
    groups.sort(key=lambda item:(item[0],item[1]),reverse=True)
    fingerprint=groups[0][2]
    entries=[]
    seen={}
    for _,_,model,cohorts in groups:
        if model!=fingerprint:
            continue
        for item in reversed(cohorts):
            path=item['directory']
            require(path not in seen or seen[path]==item,'Conflicting cohort evidence')
            if path not in seen:
                seen[path]=item
                entries.append(item)
    destination=Path(destination)
    require(destination.is_absolute() and destination.resolve()==destination
            and destination.parent.is_dir() and not destination.exists()
            and not destination.is_symlink() and not destination.is_junction(),
            'Require fresh private acoustic feedback destination')
    doc={'schema':acoustic.SCHEMA,'fingerprint':fingerprint,'training_authorized':False,
         'cohorts':entries[:acoustic.MAX_COHORTS]}
    write_jsonl(destination,[doc])
    pin=cv.file_sha(destination)
    acoustic.load(destination,pin)
    return destination,pin
