"""Explicitly authorized publisher acquisition on a dedicated daemon worker."""
from __future__ import annotations

import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from .dataset import write_jsonl

ENV='GOBSHITE_LICENSED_ACQUISITION_SCHEDULE'
SCHEMA='gobshite.licensed-acquisition-schedule.v1'
STATUS='gobshite.licensed-acquisition-schedule-status.v1'
FILENAME='licensed-acquisition-schedule.json'
LOCK='licensed-acquisition-worker.lock'
MAX_SOURCES=16
# Conservative preflight for VCTK archive + selected extraction + reserve.
VCTK_FREE=36*2**30+16*1024**2
SLR83_FREE=12*2**30+160*1024**2


def require(ok,message):
    if not ok:
        raise ValueError(message)


def load(config,state):
    config=manager.canonical(config)
    state=manager.canonical(state,directory=True)
    digest=cv.file_sha(config)
    obj=cv.read_json(config,64*1024)
    fields={'schema','inventory','inventory_sha256','sources','acknowledge_source_terms',
            'interval_seconds','timeout_seconds'}
    require(isinstance(obj,dict) and set(obj)==fields and obj['schema']==SCHEMA
            and obj['acknowledge_source_terms'] is True,'Require explicit acquisition authorization')
    for key,lo,hi in (('interval_seconds',900,86400),('timeout_seconds',60,28800)):
        require(type(obj[key]) is int and lo<=obj[key]<=hi,'Invalid acquisition schedule limits')
    inventory=manager.canonical(obj['inventory'])
    manager.pending.pin(obj['inventory_sha256'])
    require(cv.file_sha(inventory)==obj['inventory_sha256'],'Acquisition inventory changed')
    _,entries=manager.load(inventory)
    ids=obj['sources']
    require(isinstance(ids,list) and 1<=len(ids)<=MAX_SOURCES
            and all(isinstance(i,str) and i in entries for i in ids)
            and len(set(ids))==len(ids),'Invalid scheduled source IDs')
    workspace=state.parent
    require(not manager.overlap(workspace,config) and not manager.overlap(workspace,inventory),
            'Keep acquisition authorization outside the ordinary daemon workspace')
    for entry in entries.values():
        require(not manager.overlap(state,entry['directory'])
                and not manager.overlap(config,entry['directory']),
                'Separate schedule state and configuration from source trees')
        if entry['kind']=='slr83':
            for p in (entry['directory'].parent,Path(entry['combined_index'])):
                require(not manager.overlap(state,p),'Separate daemon state from SLR83 evidence')
    for ident in ids:
        require(manager.CATALOGUE[entries[ident]['kind']]['acquisition']=='publisher-download',
                'Scheduled source has no publisher downloader')
        require(not manager.overlap(workspace,entries[ident]['directory']),
                'Keep acquisition writers outside the ordinary daemon workspace')
    require(cv.file_sha(config)==digest and cv.file_sha(inventory)==obj['inventory_sha256'],
            'Schedule inputs changed while reading')
    return {**obj,'inventory':inventory,'entries':entries,'config_sha256':digest}


def unchanged(config,cfg):
    if not (cv.file_sha(Path(config))==cfg['config_sha256']
            and cv.file_sha(cfg['inventory'])==cfg['inventory_sha256']):
        return False
    # The inventory pins each dynamic reader plan, including its metadata snapshots.
    for entry in cfg['entries'].values():
        if entry['kind']=='librivox-reader-source':
            manager.reader_plan(entry)
    return True


def result_pin(entry,result):
    require(isinstance(result,dict) and result.get('id')==entry['id']
            and result.get('kind')==entry['kind'] and result.get('training_eligible') is False
            and result.get('status') in ('acquired','publisher-assets-verified'),
            'Invalid acquisition result')
    pin=manager.pending.pin(result['receipt_sha256'])
    status=manager.local_status(entry)
    require(status['status']=='receipt-present' and status['receipt_sha256']==pin,
            'Published acquisition receipt differs')
    return pin


def read_status(path,cfg):
    require(not path.is_symlink() and not path.is_junction(),'Invalid schedule status path')
    if not path.exists():
        return {'schema':STATUS,'config_sha256':cfg['config_sha256'],
                'inventory_sha256':cfg['inventory_sha256'],'status':'waiting',
                'completed':{},'next_due_epoch':0,'training_authorized':False}
    old=cv.read_json(path,64*1024)
    require(isinstance(old,dict) and old.get('schema')==STATUS
            and old.get('config_sha256')==cfg['config_sha256']
            and old.get('inventory_sha256')==cfg['inventory_sha256']
            and old.get('training_authorized') is False
            and old.get('status') in ('waiting','running','blocked','complete')
            and isinstance(old.get('completed'),dict),'Changed or uncertain acquisition schedule')
    completed=old['completed']
    require(set(completed)<=set(cfg['sources'])
            and set(completed)==set(cfg['sources'][:len(completed)]),
            'Invalid completed source sequence')
    for ident,pin in completed.items():
        manager.pending.pin(pin)
        status=manager.local_status(cfg['entries'][ident])
        require(status['status']=='receipt-present' and status['receipt_sha256']==pin,
                'Completed acquisition evidence changed')
    if old['status']=='complete':
        require(len(completed)==len(cfg['sources']),'Incomplete terminal acquisition status')
    elif old['status']=='waiting':
        due=old.get('next_due_epoch')
        require(type(due) in (int,float) and math.isfinite(due) and 0<=due<10**11
                and len(completed)<len(cfg['sources']),'Invalid acquisition deadline')
    else:
        require(len(completed)<len(cfg['sources'])
                and old.get('active_source')==cfg['sources'][len(completed)],
                'Invalid active acquisition reservation')
    return old


def completed_path(state,cfg):
    pin=manager.pending.pin(cfg['config_sha256'])
    return Path(state)/f'licensed-acquisition-completed-{pin}.json'


def preparation_status(state,cfg):
    """Read preserved completed evidence for old preparation configurations."""
    archive=completed_path(state,cfg)
    if archive.exists() or archive.is_symlink() or archive.is_junction():
        require(archive.exists(),'Invalid archived acquisition status')
        old=read_status(archive,cfg)
        require(old['status']=='complete','Archived acquisition must be complete')
        return old
    return read_status(Path(state)/FILENAME,cfg)


def predecessor(config,state,*,config_sha256,status_sha256):
    cfg=load(config,state)
    require(cfg['config_sha256']==manager.pending.pin(config_sha256),
            'Predecessor configuration digest differs')
    path=manager.canonical(Path(state)/FILENAME)
    require(path.stat().st_size<=64*1024 and cv.file_sha(path)==manager.pending.pin(status_sha256),
            'Predecessor status digest differs')
    old=read_status(path,cfg)
    require(old['status']=='complete','Only completed acquisition schedules may succeed')
    require(cv.file_sha(path)==status_sha256,'Predecessor status changed')
    return cfg,old


def validate_successor(previous,current):
    require(previous['config_sha256']!=current['config_sha256'],
            'Successor must have a new configuration')
    require(all(current['entries'].get(ident)==entry
                for ident,entry in previous['entries'].items()),
            'Successor must retain predecessor inventory entries')
    require(not set(previous['sources'])&set(current['sources']),
            'Successor cannot reschedule completed source IDs')


def succeed(state,previous_config,new_config,*,previous_sha256,status_sha256,new_sha256):
    """Offline operator handoff. Preserve exact terminal status before replacement."""
    from .daemon import Lease
    state=manager.canonical(state,directory=True)
    require(state.name=='.gobshite','Require daemon private state directory')
    with Lease(manager.canonical(state/'daemon.lock',missing=True)):
        with Lease(manager.canonical(state/LOCK,missing=True)):
            return handoff_locked(state,previous_config,new_config,
                                  previous_sha256=previous_sha256,status_sha256=status_sha256,
                                  new_sha256=new_sha256)


def handoff_locked(state,previous_config,new_config,*,previous_sha256,status_sha256,new_sha256):
    """Caller must own worker lease and either daemon lease or daemon worker lane."""
    previous,_=predecessor(previous_config,state,config_sha256=previous_sha256,
                           status_sha256=status_sha256)
    current=load(new_config,state)
    require(current['config_sha256']==manager.pending.pin(new_sha256),
            'Successor configuration digest differs')
    validate_successor(previous,current)
    archive=completed_path(state,previous)
    next_archive=completed_path(state,current)
    require(not next_archive.exists() and not next_archive.is_symlink()
            and not next_archive.is_junction(),'Successor already has completed history')
    active=manager.canonical(state/FILENAME)
    if archive.exists() or archive.is_symlink() or archive.is_junction():
        require(cv.file_sha(manager.canonical(archive))==status_sha256,
                'Archived predecessor differs')
    else:
        # Same-filesystem no-clobber link; replacing active below leaves
        # the exact previous bytes in the archive. A crash before the
        # replacement is retryable with the same exact predecessor.
        os.link(active,archive)
    require(cv.file_sha(manager.canonical(archive))==status_sha256
            and read_status(archive,previous)['status']=='complete',
            'Archived predecessor evidence differs')
    require(unchanged(previous_config,previous) and unchanged(new_config,current)
            and cv.file_sha(active)==status_sha256,'Schedule inputs changed during handoff')
    waiting={'schema':STATUS,'config_sha256':current['config_sha256'],
             'inventory_sha256':current['inventory_sha256'],'status':'waiting',
             'completed':{},'next_due_epoch':0,'training_authorized':False}
    write_jsonl(active,[waiting],overwrite=True)
    return {'previous_config_sha256':previous_sha256,'previous_status_sha256':status_sha256,
            'config_sha256':new_sha256,'status':'waiting','scheduled_sources':len(current['sources']),
            'daemon_started':False,'training_authorized':False}


SUCCESSOR_SCHEMA='gobshite.licensed-acquisition-successor.v1'
MAX_SUCCESSION=32


def successor_path(state,cfg):
    pin=manager.pending.pin(cfg['config_sha256'])
    return Path(state)/f'licensed-acquisition-successor-{pin}.json'


def read_successor(state,cfg):
    path=successor_path(state,cfg)
    require(not path.is_symlink() and not path.is_junction(),'Invalid successor request path')
    if not path.exists():
        return None
    doc=cv.read_json(manager.canonical(path),64*1024)
    require(isinstance(doc,dict) and set(doc)=={
        'schema','previous_sha256','previous_status_sha256','successor','successor_sha256',
        'training_authorized'} and doc['schema']==SUCCESSOR_SCHEMA
        and doc['previous_sha256']==cfg['config_sha256'] and doc['training_authorized'] is False,
        'Invalid successor request')
    manager.pending.pin(doc['previous_status_sha256'])
    pin=manager.pending.pin(doc['successor_sha256'])
    target=manager.canonical(doc['successor'])
    current=load(target,state)
    require(current['config_sha256']==pin,'Successor configuration digest differs')
    validate_successor(cfg,current)
    return doc,target,current


def queue_successor(state,previous_config,new_config,*,previous_sha256,status_sha256,new_sha256):
    """Publish a no-clobber local authorization request; never mutate active state."""
    state=manager.canonical(state,directory=True)
    require(state.name=='.gobshite','Require daemon private state directory')
    previous,_=predecessor(previous_config,state,config_sha256=previous_sha256,
                           status_sha256=status_sha256)
    target=manager.canonical(new_config)
    current=load(target,state)
    require(current['config_sha256']==manager.pending.pin(new_sha256),
            'Successor configuration digest differs')
    validate_successor(previous,current)
    archive=completed_path(state,current)
    require(not archive.exists() and not archive.is_symlink() and not archive.is_junction(),
            'Successor already has completed history')
    require(unchanged(previous_config,previous) and unchanged(target,current)
            and cv.file_sha(state/FILENAME)==status_sha256,'Schedule inputs changed before queueing')
    request={'schema':SUCCESSOR_SCHEMA,'previous_sha256':previous_sha256,
             'previous_status_sha256':status_sha256,'successor':str(target),
             'successor_sha256':new_sha256,'training_authorized':False}
    write_jsonl(successor_path(state,previous),[request])
    return {'status':'queued','previous_config_sha256':previous_sha256,
            'successor_sha256':new_sha256,'training_authorized':False}


def resolve_active(state,config,*,expected=None):
    """Follow only completed, pinned queued links back to the active status."""
    active=Path(state)/FILENAME
    require(not active.is_symlink() and not active.is_junction(),'Invalid schedule status path')
    doc=cv.read_json(active,64*1024) if active.exists() else None
    if doc is not None:
        require(isinstance(doc,dict) and doc.get('schema')==STATUS,
                'Invalid active acquisition status')
    seen=set()
    cfg=load(config,state)
    require(expected is None or cfg['config_sha256']==expected,
            'Active successor configuration digest differs')
    for _ in range(MAX_SUCCESSION+1):
        pin=cfg['config_sha256']
        require(pin not in seen,'Cyclic acquisition successor history')
        seen.add(pin)
        if doc is None or doc.get('config_sha256')==pin:
            return str(config),cfg
        link=read_successor(state,cfg)
        require(link is not None,'No authorized link to active acquisition configuration')
        request,target,current=link
        archive=manager.canonical(completed_path(state,cfg))
        require(cv.file_sha(archive)==request['previous_status_sha256']
                and read_status(archive,cfg)['status']=='complete',
                'Archived predecessor evidence differs')
        config,cfg=target,current
    raise ValueError('Acquisition successor history exceeds bound')


def enough_space(entry):
    status=manager.local_status(entry)
    if status['status']=='receipt-present':
        return True # explicit verification reuses the existing assets
    require(status['status'] in ('not-provisioned','partial-acquisition'),
            'Inspect uncertain source before acquisition')
    # Existing verified or partial bytes reduce only the archive allowance.
    existing=status.get('downloaded_bytes',0)+status.get('partial_bytes',0)
    root=entry['directory']
    if entry['kind']=='librivox-reader-source':
        from . import librivox_reader_acquisition as reader
        from . import librivox_acquisition as lv
        needed=lv.RESERVE+status['planned_bytes']+reader.MAX_PLAN
    elif entry['kind']=='librivox-source':
        from . import librivox_acquisition as lv
        needed=lv.RESERVE+lv.MAX_TOTAL+2*lv.MAX_METADATA
    elif entry['kind']=='slr83-source':
        from . import slr83_acquisition as slr
        name=entry.get('archive',slr.ARCHIVE)
        needed=12*2**30+slr.limits(name)[name]+32*1024**2
    else:
        needed=VCTK_FREE-min(existing,12*2**30)
    return shutil.disk_usage(root if root.exists() else root.parent).free>=needed


def run_child(config,state,digest,ident,destination):
    from .daemon import Lease
    state=manager.canonical(state,directory=True)
    dest=Path(destination)
    require(dest.name=='result.json' and not dest.exists() and not dest.is_symlink()
            and not dest.is_junction() and dest.parent.parent==state
            and dest.parent.name.startswith('.licensed-acquisition-')
            and manager.canonical(dest.parent,directory=True)==dest.parent,
            'Invalid private acquisition result location')
    lock=manager.canonical(state/LOCK,missing=True)
    with Lease(lock):
        cfg=load(config,state)
        require(cfg['config_sha256']==digest,'Acquisition schedule changed before execution')
        archived=completed_path(state,cfg)
        require(not archived.exists() and not archived.is_symlink() and not archived.is_junction(),
                'Completed acquisition configuration cannot run again')
        reservation=read_status(state/FILENAME,cfg)
        require(reservation['status']=='running' and reservation['active_source']==ident,
                'Missing acquisition reservation')
        entry=cfg['entries'][ident]
        require(enough_space(entry),'Insufficient disk reserve')
        def progress(message):
            require(unchanged(config,cfg),'Acquisition authorization changed')
            print(message,file=sys.stderr,flush=True)
        result=manager.acquire(entry,acknowledge=True,progress=progress)
        require(unchanged(config,cfg),'Acquisition authorization changed')
        result_pin(entry,result)
        write_jsonl(dest,[result])


class AcquisitionSchedule:
    def __init__(self,state,*,config,discovery_config=None):
        self.state=Path(state).resolve()
        self.config=str(config)
        self.path=self.state/FILENAME
        self.next_check=0.
        self.expected_config_sha256=None
        self.discovery=None
        if discovery_config is not None:
            from .librivox_discovery_schedule import DiscoverySchedule
            self.discovery=DiscoverySchedule(self.state,config=discovery_config)

    def save(self,report):
        require(not self.path.is_symlink() and not self.path.is_junction(),
                'Invalid acquisition status path')
        if self.path.exists():
            require(cv.read_json(self.path,64*1024).get('schema')==STATUS,
                    'Refusing unrelated acquisition state overwrite')
        write_jsonl(self.path,[report],overwrite=self.path.exists())

    def tick(self,*,stopping=lambda:False):
        if stopping() or time.monotonic()<self.next_check:
            return False
        self.next_check=time.monotonic()+60
        try:
            resolved,cfg=resolve_active(self.state,self.config,expected=self.expected_config_sha256)
            if resolved!=self.config:
                self.config=resolved
                self.expected_config_sha256=cfg['config_sha256']
                self.next_check=0.
                return True
            old=read_status(self.path,cfg)
            if old['status']=='complete':
                link=read_successor(self.state,cfg)
                if link is not None and not stopping():
                    from .daemon import Lease
                    request,target,current=link
                    with Lease(manager.canonical(self.state/LOCK,missing=True)):
                        handoff_locked(self.state,self.config,target,
                            previous_sha256=request['previous_sha256'],
                            status_sha256=request['previous_status_sha256'],
                            new_sha256=request['successor_sha256'])
                    self.config=str(target)
                    self.expected_config_sha256=current['config_sha256']
                    self.next_check=0.
                    print('gobshite: licensed acquisition successor accepted',file=sys.stderr,flush=True)
                    return True
                if self.discovery is not None and link is None:
                    return self.discovery.tick(self.config,cfg,stopping=stopping)
            archived=completed_path(self.state,cfg)
            require(not archived.exists() and not archived.is_symlink() and not archived.is_junction(),
                    'Completed acquisition configuration cannot run again')
            if old['status']!='waiting' or old['next_due_epoch']>time.time() or stopping():
                return False
            ident=cfg['sources'][len(old['completed'])]
            if not enough_space(cfg['entries'][ident]):
                return False
            report={**old,'status':'running','active_source':ident,'started_epoch':time.time()}
            self.save(report)
        except Exception as exc:
            print(f'gobshite: licensed acquisition deferred ({type(exc).__name__})',
                  file=sys.stderr,flush=True)
            return False
        start=time.monotonic()
        try:
            if stopping():
                raise InterruptedError('Daemon stopping')
            print(f'gobshite: scheduled licensed acquisition: {ident}',file=sys.stderr,flush=True)
            result=self.execute(cfg,ident,stopping)
            require(unchanged(self.config,cfg),'Acquisition authorization changed')
            pin=result_pin(cfg['entries'][ident],result)
            completed={**old['completed'],ident:pin}
            report.update(status='complete' if len(completed)==len(cfg['sources']) else 'waiting',
                          completed=completed,next_due_epoch=time.time()+cfg['interval_seconds'])
            report.pop('active_source',None)
        except Exception as exc:
            report.update(status='blocked',reason=type(exc).__name__)
        report.update(finished_epoch=time.time(),elapsed_seconds=round(time.monotonic()-start,2))
        try:
            self.save(report)
        except Exception:
            print('gobshite: acquisition status write failed; reservation retained',
                  file=sys.stderr,flush=True)
        print(f'gobshite: licensed acquisition {report["status"]}',file=sys.stderr,flush=True)
        return True

    def execute(self,cfg,ident,stopping):
        env=dict(os.environ)
        env.pop('GOBSHITE_API_TOKEN',None)
        env.update(PYTHONSAFEPATH='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
        env['PYTHONPATH']=os.pathsep.join([str(Path(__file__).resolve().parents[1]),
            *[str(Path(p).resolve()) for p in env.get('PYTHONPATH','').split(os.pathsep) if p]])
        with tempfile.TemporaryDirectory(prefix='.licensed-acquisition-',dir=self.state) as tmp:
            dest=Path(tmp)/'result.json'
            child=subprocess.Popen([sys.executable,'-P','-u','-m','gobshite.licensed_acquisition_schedule',
                self.config,str(self.state),cfg['config_sha256'],ident,str(dest)],
                env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL)
            start=time.monotonic()
            try:
                while True:
                    if stopping():
                        raise InterruptedError('Daemon stopping')
                    require(unchanged(self.config,cfg),'Acquisition authorization changed')
                    left=cfg['timeout_seconds']-(time.monotonic()-start)
                    if left<=0:
                        raise TimeoutError('Acquisition deadline exceeded')
                    try:
                        code=child.wait(timeout=min(10,left))
                        break
                    except subprocess.TimeoutExpired:
                        print(f'gobshite: acquisition elapsed {time.monotonic()-start:.0f}s',
                              file=sys.stderr,flush=True)
                require(code==0,'Acquisition child failed')
                return cv.read_json(dest,4096)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()


if __name__=='__main__':
    if len(sys.argv)!=6:
        raise SystemExit(2)
    try:
        run_child(*sys.argv[1:])
    except Exception as exc:
        print(f'gobshite: acquisition child failed ({type(exc).__name__})',file=sys.stderr,flush=True)
        raise SystemExit(1)
