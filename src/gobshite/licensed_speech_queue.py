"""Pinned multi-source licensed preparation queue on the ordinary worker."""
from __future__ import annotations

from pathlib import Path
import re
import sys
import time

from . import licensed_speech_schedule as speech
from . import licensed_speech_pending as cv
from .dataset import write_jsonl

ENV='GOBSHITE_LICENSED_SPEECH_QUEUE'
SCHEMA='gobshite.licensed-speech-queue.v1'
STATUS='gobshite.licensed-speech-queue-status.v1'
FILENAME='licensed-speech-queue.json'
MAX_SCHEDULES=16
ID=re.compile(r'[a-z0-9][a-z0-9-]{0,31}')
require=speech.require


def pinned(path,pin):
    require(isinstance(pin,str) and cv.HEX.fullmatch(pin),'Require exact queue evidence digest')
    path=speech.local(str(path))
    require(path.stat().st_size<=64*1024 and speech.file_sha(path)==pin,
            'Pinned queue evidence changed')
    return path


def inventory(config,state):
    """Protect every schedule's inputs, even before publisher acquisition completes."""
    path=speech.local(str(config))
    require(path.stat().st_size<=64*1024,'Queue inventory exceeds budget')
    digest=speech.file_sha(path)
    doc=cv.read_json(path,64*1024)
    require(isinstance(doc,dict) and set(doc)=={'schema','schedules','training_authorized'}
            and doc['schema']==SCHEMA and doc['training_authorized'] is False
            and isinstance(doc['schedules'],list) and 1<=len(doc['schedules'])<=MAX_SCHEDULES,
            'Invalid licensed speech queue')
    entries={}
    protected=[path]
    outputs=[]
    configs=set()
    slr_writers=[]
    for item in doc['schedules']:
        require(isinstance(item,dict) and set(item)=={'id','config','sha256'}
                and isinstance(item['id'],str) and ID.fullmatch(item['id'])
                and item['id'] not in entries,'Invalid or repeated queue schedule ID')
        config_path=pinned(item['config'],item['sha256'])
        require(config_path not in configs,'Repeated queue schedule configuration')
        configs.add(config_path)
        obj=cv.read_json(config_path,64*1024)
        require(isinstance(obj,dict) and obj.get('schema')==speech.SCHEMA
                and obj.get('acknowledge_source_terms') is True,'Invalid queued speech authorization')
        output=speech.local(obj['output_root'],directory=True)
        speech_config=pinned(obj['speech_config'],obj['speech_config_sha256'])
        model=speech.local(cv.read_json(speech_config,64*1024)['path'],directory=True)
        protected.extend((config_path,speech_config,model))
        kind=obj.get('kind','common-voice')
        if kind=='common-voice':
            protected.append(speech.local(obj['source_root'],directory=True))
            if 'prior_inventory' in obj:
                from .licensed_speech_exclusions import load as prior_load
                prior,plan=prior_load(obj['prior_inventory'])
                protected.append(prior)
                for cohort in plan['cohorts']:
                    directory=Path(cohort['directory'])
                    protected.append(directory)
                    if cohort['kind']=='slr83':
                        protected.append(directory.parent)
                    protected.extend(Path(cohort[k]) for k in ('source_root','combined_index') if k in cohort)
        elif kind in ('vctk','slr83','librivox','librivox-reader'):
            from . import licensed_acquisition_schedule as acq
            acq_config=pinned(obj['acquisition_config'],obj['acquisition_config_sha256'])
            acquired=acq.load(acq_config,state)
            require(acquired['config_sha256']==obj['acquisition_config_sha256']
                    and obj['source_id'] in acquired['sources']
                    and acquired['entries'][obj['source_id']]['kind']==speech.acquisition_kind(kind),
                    'Invalid queued acquisition source')
            protected.extend((acq_config,acquired['inventory']))
            if kind=='slr83':
                source_root=acquired['entries'][obj['source_id']]['directory']
                slr_writers.extend((source_root,dest) for dest in speech.slr_destinations(
                    source_root,item['sha256'],obj['max_batches']))
            for source in acquired['entries'].values():
                protected.append(source['directory'])
                if source['kind']=='slr83':
                    protected.extend((source['directory'].parent,Path(source['combined_index'])))
        else:
            raise ValueError('Unsupported queued speech adapter')
        outputs.append(output)
        entries[item['id']]={**item,'config':config_path}
    require(not any(speech.overlaps(writer,p) for writer in (state,*outputs) for p in protected)
            and not any(speech.overlaps(a,b) for i,a in enumerate((state,*outputs))
                        for b in (state,*outputs)[i+1:]),'Separate all queued output and protected input trees')
    # OpenSLR's direct-child cohort layout is the only exception to
    # source-tree separation; protect every other input and writer path.
    for i,(root,dest) in enumerate(slr_writers):
        require(not any(speech.overlaps(dest,p) for p in (state,*outputs,*protected) if p!=root)
                and not any(speech.overlaps(dest,other) for _,other in slr_writers[i+1:]),
                'Separate scheduled OpenSLR cohort destinations from queue evidence')
    for item in entries.values():
        pinned(item['config'],item['sha256'])
    pinned(path,digest)
    return digest,entries


def status_path(state,pin,ident):
    require(isinstance(pin,str) and cv.HEX.fullmatch(pin) and isinstance(ident,str)
            and ID.fullmatch(ident),'Invalid queue reservation identity')
    return Path(state)/f'licensed-speech-{pin}-{ident}.json'


def authorize(state,queue_path,queue_pin,ident,config,config_pin):
    actual,entries=inventory(queue_path,state)
    require(actual==queue_pin and ident in entries,'Queue authorization changed')
    entry=entries[ident]
    require(entry['config']==Path(config) and entry['sha256']==config_pin,
            'Queue schedule authorization changed')
    return status_path(state,queue_pin,ident)


class LicensedSpeechQueue:
    def __init__(self,state,*,config):
        self.state=Path(state).resolve()
        self.config=str(config)
        self.path=self.state/FILENAME
        self.next_check=0.
        self.archived_prefixes={}

    def read(self,digest,entries):
        require(not self.path.is_symlink() and not self.path.is_junction(),'Invalid queue status path')
        if not self.path.exists():
            return 0
        old=cv.read_json(self.path,64*1024)
        require(isinstance(old,dict) and old.get('schema')==STATUS
                and old.get('queue_sha256')==digest and old.get('training_authorized') is False
                and type(old.get('cursor')) is int and 0<=old['cursor']<len(entries),
                'Queue changed; inspect status while stopped')
        return old['cursor']

    def save(self,report):
        require(not self.path.is_symlink() and not self.path.is_junction(),'Invalid queue status path')
        if self.path.exists():
            require(cv.read_json(self.path,64*1024).get('schema')==STATUS,
                    'Refusing unrelated queue status overwrite')
        write_jsonl(self.path,[report],overwrite=self.path.exists())

    @staticmethod
    def state_of(job,entry):
        try:
            require(not job.path.is_symlink() and not job.path.is_junction(),'Invalid schedule status path')
            if not job.path.exists():
                return {'status':'pending','completed_batches':0}
            old=cv.read_json(job.path,64*1024)
            require(old.get('schema')==speech.STATUS and old.get('config_sha256')==entry['sha256']
                    and old.get('training_authorized') is False
                    and old.get('status') in ('waiting','running','blocked','complete')
                    and type(old.get('completed_batches')) is int
                    and 0<=old['completed_batches']<=speech.MAX_BATCHES,'Invalid queued schedule status')
            return {'status':old['status'],'completed_batches':old['completed_batches']}
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            return {'status':'invalid-local-evidence','completed_batches':0}

    def tick(self,release_model,*,stopping=lambda:False):
        if stopping() or time.monotonic()<self.next_check:
            return False
        self.next_check=time.monotonic()+60
        try:
            digest,entries=inventory(self.config,self.state)
            cursor=self.read(digest,entries)
            jobs=[(ident,entry,speech.LicensedSpeechSchedule(self.state,config=entry['config'],
                        queue=(self.config,digest,ident))) for ident,entry in entries.items()]
            def report(next_cursor,active=None):
                return {'schema':STATUS,'queue_sha256':digest,'cursor':next_cursor,
                        'active_schedule':active,'updated_epoch':time.time(),
                        'schedules':[{'id':ident,**self.state_of(job,entry)}
                                     for ident,entry,job in jobs],'training_authorized':False}
            for offset in range(len(jobs)):
                if stopping():
                    break
                i=(cursor+offset)%len(jobs)
                ident,entry,job=jobs[i]
                status=self.state_of(job,entry)
                if status['status'] not in ('pending','waiting'):
                    # Recover terminal or interrupted committed prefixes after
                    # a restart, including a crash between status and archival.
                    prefix=(digest,status['completed_batches'])
                    if prefix[1] and self.archived_prefixes.get(ident)!=prefix:
                        from .librivox_scheduled_acoustic_feedback import record_schedule
                        record_schedule(self.state,entry['config'],entry['sha256'],job.queue)
                        self.archived_prefixes[ident]=prefix
                    continue
                # Persist rotation before dispatch; per-plan reservation is authoritative.
                self.save(report((i+1)%len(jobs),ident))
                if job.tick(release_model,stopping=stopping):
                    self.save(report((i+1)%len(jobs)))
                    return True
            self.save(report(cursor))
            return False
        except Exception as exc:
            print(f'gobshite: licensed speech queue deferred ({type(exc).__name__})',
                  file=sys.stderr,flush=True)
            return False
