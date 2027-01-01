"""Bounded recurring LibriVox metadata discovery on the acquisition worker lane.

The configuration authorizes metadata requests only. No original audio download,
inventory registration, successor authorization or training occurs here.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
import subprocess
import sys
import time

from . import licensed_acquisition as manager
from . import licensed_acquisition_schedule as acquisition
from . import licensed_speech_pending as cv
from . import librivox_reader_discovery as discovery
from . import librivox_reader_priority as priority
from .dataset import write_jsonl

ENV='GOBSHITE_LIBRIVOX_DISCOVERY_SCHEDULE'
SCHEMA='gobshite.librivox-discovery-schedule.v1'
STATUS='gobshite.librivox-discovery-status.v1'
FILENAME='librivox-discovery-schedule.json'
MAX_RUNS=16
require=manager.require


def load(config,state):
    config=manager.canonical(config)
    state=manager.canonical(state,directory=True)
    pin=cv.file_sha(config)
    obj=cv.read_json(config,64*1024)
    require(isinstance(obj,dict) and set(obj)=={
        'schema','output_root','acknowledge_metadata_requests','start_offset','page_limit',
        'scan_pages','plan_pages','candidate_count','max_runs','interval_seconds','timeout_seconds'}
        and obj['schema']==SCHEMA and obj['acknowledge_metadata_requests'] is True,
        'Require explicit metadata collection configuration')
    for key,lo,hi in (('start_offset',0,discovery.MAX_OFFSET),('page_limit',1,discovery.MAX_PAGE),
                      ('scan_pages',1,discovery.MAX_SCAN_PAGES),
                      ('plan_pages',1,manager.MAX_READER_PLAN_PAGES),('candidate_count',1,10),
                      ('max_runs',1,MAX_RUNS),('interval_seconds',900,86400),
                      ('timeout_seconds',60,7200)):
        require(type(obj[key]) is int and lo<=obj[key]<=hi,'Invalid discovery schedule limits')
    root=manager.canonical(obj['output_root'],directory=True)
    require(not manager.overlap(root,state.parent) and not manager.overlap(config,state.parent)
            and not manager.overlap(root,config),'Separate discovery output, configuration and workspace')
    require(cv.file_sha(config)==pin,'Discovery configuration changed')
    return {**obj,'output_root':root,'config_sha256':pin}


def run_path(cfg,number):
    return cfg['output_root']/f"discovery-{cfg['config_sha256'][:16]}-{number:03d}"


def initial(cfg):
    return {'schema':STATUS,'config_sha256':cfg['config_sha256'],'attempts':0,
            'next_offset':cfg['start_offset'],'next_due_epoch':0,'status':'waiting',
            'acquisition_config_sha256':None,'acquisition_status_sha256':None,
            'batch_sha256':None,'demonstration_proposals_sha256':None,
            'backlog':None,'completed_batches':[],'training_authorized':False}


def read_status(state,cfg):
    path=Path(state)/FILENAME
    require(not path.is_symlink() and not path.is_junction(),'Invalid discovery status path')
    if not path.exists():
        return initial(cfg)
    obj=cv.read_json(path,64*1024)
    if isinstance(obj,dict):
        obj={'backlog':None,'completed_batches':[],'demonstration_proposals_sha256':None,**obj}
    require(isinstance(obj,dict) and set(obj)==set(initial(cfg))
            and obj['schema']==STATUS and obj['config_sha256']==cfg['config_sha256']
            and obj['training_authorized'] is False
            and type(obj['attempts']) is int and 0<=obj['attempts']<=cfg['max_runs']
            and (obj['next_offset'] is None or type(obj['next_offset']) is int
                 and 0<=obj['next_offset']<=discovery.MAX_OFFSET)
            and type(obj['next_due_epoch']) in (int,float)
            and math.isfinite(obj['next_due_epoch']) and 0<=obj['next_due_epoch']<10**11
            and obj['status'] in ('waiting','running','blocked','awaiting-review','exhausted'),
            'Invalid or changed discovery state')
    if obj['attempts']:
        manager.pending.pin(obj['acquisition_config_sha256'])
        manager.pending.pin(obj['acquisition_status_sha256'])
    if obj['status']=='awaiting-review':
        manager.pending.pin(obj['batch_sha256'])
    if obj['demonstration_proposals_sha256'] is not None:
        manager.pending.pin(obj['demonstration_proposals_sha256'])
        require(obj['status'] not in ('running','blocked') and obj['attempts']>0
                and obj['completed_batches'] and
                obj['completed_batches'][-1].get('demonstration_proposals_sha256')==obj['demonstration_proposals_sha256'],
                'Invalid committed demonstration proposal binding')
    validate_retained_state(cfg,obj)
    return obj


def verify_batch(root,*,batch_sha256):
    plans=manager.canonical(root/'plans',directory=True)
    raw=priority.bounded_bytes(plans,'batch.json',priority.MAX_MANIFEST)
    require(cv.sha(raw)==manager.pending.pin(batch_sha256),'Discovery batch digest differs')
    doc=cv.read_json(plans/'batch.json',priority.MAX_MANIFEST)
    require(isinstance(doc,dict) and doc.get('schema')==manager.READER_PLAN_BATCH
            and doc.get('audio_downloaded') is False and doc.get('training_authorized') is False
            and isinstance(doc.get('proposed_sources'),list)
            and len(doc['proposed_sources'])<=manager.MAX_READER_PLAN_PAGES,
            'Invalid discovery batch')
    return doc


from .librivox_discovery_history import (validate_retained_state, completed_yield_sources,
    retained_scan, remaining_pages, verify_demo_proposals, require_reviewed_sources, historical_revisit)


def run_once(config,state,acquisition_config,number):
    """Child entry point: perform only the reserved metadata attempt."""
    from .daemon import Lease
    state=manager.canonical(state,directory=True)
    acquisition_config=manager.canonical(acquisition_config)
    with Lease(manager.canonical(state/acquisition.LOCK,missing=True)):
        cfg=load(config,state)
        reservation=read_status(state,cfg)
        require(reservation['status']=='running' and reservation['attempts']==number,
                'Missing discovery reservation')
        current,_=acquisition.predecessor(acquisition_config,state,
                config_sha256=reservation['acquisition_config_sha256'],
                status_sha256=reservation['acquisition_status_sha256'])
        require(acquisition.read_successor(state,current) is None,'Successor already queued')
        root=manager.output_path(run_path(cfg,number),current['inventory'],current['entries'])
        require(not manager.overlap(root,acquisition_config),'Separate discovery from acquisition configuration')
        def progress(message):
            require(cv.file_sha(Path(config))==cfg['config_sha256']
                    and acquisition.unchanged(acquisition_config,current)
                    and cv.file_sha(state/acquisition.FILENAME)==reservation['acquisition_status_sha256']
                    and read_status(state,cfg)==reservation,'Discovery authorization changed')
            print(message,file=sys.stderr,flush=True)
        progress('Starting bounded metadata discovery')
        history=completed_yield_sources(cfg,reservation)
        root.mkdir(mode=0o700)
        from . import librivox_scheduled_acoustic_feedback as acoustic
        acoustic_path,acoustic_pin=acoustic.snapshot(state,root/'acoustic-history.json')
        from . import librivox_review_feedback as human
        selected_model=None
        if acoustic_path is not None:
            from . import librivox_acoustic_history as acoustic_history
            selected_model,_=acoustic_history.load(acoustic_path,acoustic_pin)
        review_selection={}
        review_path,review_pin=human.snapshot(root/'review-history.json',fingerprint=selected_model,
                                              workspace=state.parent,selection_report=review_selection)
        selection_pin=None
        if review_selection:
            write_jsonl(root/'review-selection.json',[review_selection])
            selection_pin=cv.file_sha(root/'review-selection.json')
        origin,scan_root=retained_scan(cfg,reservation)
        backlog=reservation['backlog']
        if backlog:
            scan_pin=backlog['scan_sha256']
            require(cv.sha(priority.bounded_bytes(scan_root,'scan.json',priority.MAX_MANIFEST))==scan_pin,
                    'Retained scan digest differs')
            scan=cv.read_json(scan_root/'scan.json',priority.MAX_MANIFEST)
        else:
            scan=discovery.scan(scan_root,offset=reservation['next_offset'],
                                limit=cfg['page_limit'],pages=cfg['scan_pages'],progress=progress)
            scan_pin=cv.file_sha(scan_root/'scan.json')
        from . import librivox_narrator_exploration as exploration
        novel=exploration.explore(scan_root,scan_sha256=scan_pin)
        write_jsonl(root/'novel-narrators.json',[novel])
        novel_pin=cv.file_sha(root/'novel-narrators.json')
        from . import librivox_narrator_attribution as attribution
        from . import licensed_speech_priority as coverage
        gaps,gap_pin,gap_status=coverage.coverage_feedback(state.parent)
        attributed=attribution.report(novel,gaps=gaps,coverage_sha256=gap_pin,coverage_status=gap_status)
        write_jsonl(root/'narrator-attribution.json',[attributed])
        attribution_pin=cv.file_sha(root/'narrator-attribution.json')
        from . import librivox_community_research as community
        research=community.report(scan_root,scan_sha256=scan_pin,gaps=gaps)
        write_jsonl(root/'community-narrator-research.json',[research])
        community_pin=cv.file_sha(root/'community-narrator-research.json')
        from . import librivox_demonstration_targets as targets
        target_report=targets.report(scan_root,scan_sha256=scan_pin,attributed=attributed,
                                     entries=current['entries'],inventory_sha256=current['inventory_sha256'])
        write_jsonl(root/'demonstration-targets.json',[target_report])
        target_pin=cv.file_sha(root/'demonstration-targets.json')
        batch=manager.plan_reader_pages(current['inventory'],scan_root,root/'plans',
                       inventory_sha256=current['inventory_sha256'],scan_sha256=scan_pin,
                       count=cfg['candidate_count'],max_pages=cfg['plan_pages'],
                       workspace=state.parent,progress=progress,
                       page_digests=backlog['remaining'] if backlog else None,
                       combined=backlog.get('combined',False) if backlog else True,
                       additional_yield_sources=history,
                       acoustic_history_path=acoustic_path,acoustic_history_sha256=acoustic_pin,
                       review_history_path=review_path,review_history_sha256=review_pin)
        retained=verify_batch(root,batch_sha256=batch['batch_sha256'])
        require(retained['scan_sha256']==scan_pin and retained['inventory_sha256']==current['inventory_sha256'],
                'Discovery batch binding differs')
        remaining=remaining_pages(cfg,reservation,current,scan_root,scan_pin,root,retained)
        from . import librivox_demonstration_proposals as demo_plans
        legacy_plans=[manager.reader_plan({'directory':root/'plans'/row['id'],
                      'plan_sha256':row['plan_sha256']}) for row in retained['plans']]
        progress('Preparing bounded local demonstration proposals')
        demo_report=demo_plans.reconcile(root/'demonstration-plans',scan_root,target_report,current['entries'],
                             legacy_plans,count=cfg['candidate_count'],new_scan=origin==number,publish=True)
        demo_proposal_pin=cv.file_sha(root/'demonstration-plans'/'proposals.json')
        require(completed_yield_sources(cfg,reservation)==history,'Planning history changed')
        if acoustic_path is not None:
            require(cv.file_sha(acoustic_path)==acoustic_pin,'Acoustic snapshot changed')
        if review_path is not None:
            require(cv.file_sha(review_path)==review_pin,'Review snapshot changed')
        progress('Publishing metadata-only discovery result')
        result={'scan_sha256':scan_pin,'scan_attempt':origin,'remaining':remaining,'batch_sha256':batch['batch_sha256'],
                'next_offset':reservation['next_offset'] if backlog and backlog.get('historical_revisit')
                              else scan['next_offset'],
                'proposed_sources':batch['proposed_sources'],
                'acoustic_history_sha256':acoustic_pin,'review_history_sha256':review_pin,
                'review_selection_sha256':selection_pin,
                'novel_narrators_sha256':novel_pin,
                'narrator_attribution_sha256':attribution_pin,
                'community_narrator_research_sha256':community_pin,
                'demonstration_targets_sha256':target_pin,
                'demonstration_proposals_sha256':demo_proposal_pin,
                'local_proposed_sources':len(demo_report['proposals']),
                'training_authorized':False}
        write_jsonl(root/'result.json',[result])
        return result


class DiscoverySchedule:
    def __init__(self,state,*,config):
        self.state=Path(state)
        self.config=str(config)
        self.path=self.state/FILENAME

    def save(self,cfg,obj):
        read_status(self.state,cfg)
        write_jsonl(self.path,[obj],overwrite=self.path.exists())

    def tick(self,acquisition_config,current,*,stopping=lambda:False):
        if stopping():
            return False
        try:
            cfg=load(self.config,self.state)
            old=read_status(self.state,cfg)
            if old['status'] in ('running','blocked'):
                return False
            active=acquisition.read_status(self.state/acquisition.FILENAME,current)
            if active['status']!='complete' or acquisition.read_successor(self.state,current) is not None:
                return False
            released=old['status']=='awaiting-review'
            if released:
                if old['acquisition_config_sha256']==current['config_sha256']:
                    return False
                review_root=run_path(cfg,old['attempts'])
                batch=verify_batch(review_root,batch_sha256=old['batch_sha256'])
                require_reviewed_sources(review_root,batch,old['demonstration_proposals_sha256'],
                                         current['entries'],active['completed'])
                old={**old,'status':'waiting'}
            if old['attempts']>=cfg['max_runs']:
                if old['status']!='exhausted':
                    self.save(cfg,{**old,'status':'exhausted'})
                return False
            due=old['next_due_epoch']<=time.time()
            if not due and not released:
                return False
            revisit_error=None
            if old['backlog'] is None:
                try:
                    revisit=historical_revisit(cfg,old,current['entries'])
                except Exception as exc:
                    # Preserve the existing failed-attempt ledger semantics.
                    # Never start a fresh network scan over uncertain history.
                    revisit_error=exc
                else:
                    if revisit is not None:
                        old={**old,'backlog':revisit,'status':'waiting'}
            if old['next_offset'] is None and not old['backlog'] and revisit_error is None:
                self.save(cfg,{**old,'status':'exhausted',
                               'next_due_epoch':time.time()+cfg['interval_seconds'] if due else old['next_due_epoch']})
                return False
            if not due:
                # Review completion is a state transition, not a metadata request.
                # Persist it even during the interval; any selected backlog remains
                # subject to the original due time. Errors are retried at the due tick.
                self.save(cfg,old)
                return False
            require(cfg['plan_pages']<=manager.MAX_SOURCES-len(current['entries']),
                    'Insufficient inventory capacity for discovery batch')
            number=old['attempts']+1
            manager.output_path(run_path(cfg,number),current['inventory'],current['entries'])
            pin=cv.file_sha(self.state/acquisition.FILENAME)
            acquisition.predecessor(acquisition_config,self.state,
                                    config_sha256=current['config_sha256'],status_sha256=pin)
            reservation={**old,'attempts':number,'status':'running','batch_sha256':None,
                         'demonstration_proposals_sha256':None,
                         'acquisition_config_sha256':current['config_sha256'],
                         'acquisition_status_sha256':pin}
            self.save(cfg,reservation)
        except Exception as exc:
            print(f'gobshite: metadata discovery deferred ({type(exc).__name__})',file=sys.stderr,flush=True)
            return False
        report={**reservation,'status':'blocked'}
        try:
            if revisit_error is not None:
                raise revisit_error
            result=self.execute(cfg,acquisition_config,number,stopping)
            root=run_path(cfg,number)
            require(result==cv.read_json(manager.canonical(root/'result.json'),4096)
                    and result['training_authorized'] is False,'Discovery result differs')
            batch=verify_batch(root,batch_sha256=result['batch_sha256'])
            origin,scan_root=retained_scan(cfg,reservation)
            scan=priority.bounded_bytes(scan_root,'scan.json',priority.MAX_MANIFEST)
            require(result['scan_attempt']==origin and cv.sha(scan)==result['scan_sha256']==batch['scan_sha256']
                    and batch['inventory_sha256']==current['inventory_sha256']
                    and len(batch['proposed_sources'])==result['proposed_sources']
                    and (reservation['next_offset'] if reservation['backlog'] and
                         reservation['backlog'].get('historical_revisit') else
                         cv.read_json(scan_root/'scan.json',priority.MAX_MANIFEST)['next_offset'])==result['next_offset'],
                    'Discovery result binding differs')
            require(cv.file_sha(Path(self.config))==cfg['config_sha256']
                    and acquisition.unchanged(acquisition_config,current)
                    and cv.file_sha(self.state/acquisition.FILENAME)==pin
                    and read_status(self.state,cfg)==reservation,'Discovery authorization changed')
            from . import librivox_acoustic_history as acoustic
            acoustic_pin=result['acoustic_history_sha256']
            acoustic_path=root/'acoustic-history.json'
            if acoustic_pin is not None:
                acoustic.load(acoustic_path,acoustic_pin)
            else:
                require(not acoustic_path.exists() and not acoustic_path.is_symlink()
                        and not acoustic_path.is_junction(),'Unexpected acoustic snapshot')
            ranking=cv.read_json(root/'plans'/'ranking.json',priority.MAX_MANIFEST)
            require(ranking['acoustic_history_sha256']==acoustic_pin,'Acoustic ranking binding differs')
            from . import librivox_review_feedback as human
            review_pin=result['review_history_sha256']
            review_path=root/'review-history.json'
            if review_pin is not None:
                human.read(review_path,review_pin)
            else:
                require(not review_path.exists() and not review_path.is_symlink()
                        and not review_path.is_junction(),'Unexpected review snapshot')
            require(ranking['review_history_sha256']==review_pin,'Review ranking binding differs')
            from . import librivox_narrator_exploration as exploration
            novel=human.pinned_json(root/'novel-narrators.json',result['novel_narrators_sha256'])
            require(novel==exploration.explore(scan_root,scan_sha256=result['scan_sha256']),
                    'Novel narrator exploration differs')
            from . import librivox_narrator_attribution as attribution
            attributed=human.pinned_json(root/'narrator-attribution.json',result['narrator_attribution_sha256'])
            require(attributed==attribution.report(novel,gaps=attributed['regional_gaps'],
                        coverage_sha256=attributed['coverage_sha256'],
                        coverage_status=attributed['coverage_status']),
                    'Narrator attribution report differs')
            from . import librivox_community_research as community
            research=human.pinned_json(root/'community-narrator-research.json',
                                       result['community_narrator_research_sha256'])
            require(research==community.report(scan_root,scan_sha256=result['scan_sha256'],
                         gaps=research['regional_gaps']), 'Community narrator research report differs')
            from . import librivox_demonstration_targets as targets
            target_report=human.pinned_json(root/'demonstration-targets.json',result['demonstration_targets_sha256'])
            require(target_report==targets.report(scan_root,scan_sha256=result['scan_sha256'],
                    attributed=attributed,entries=current['entries'],inventory_sha256=current['inventory_sha256']),
                    'Demonstration target report differs')
            from . import librivox_demonstration_proposals as demo_plans
            proposals=verify_demo_proposals(root,batch,result['demonstration_proposals_sha256'])
            require(type(result['local_proposed_sources']) is int and
                    result['local_proposed_sources']==len(proposals['proposals']),
                    'Demonstration proposal count differs')
            legacy_plans=[manager.reader_plan({'directory':root/'plans'/row['id'],
                          'plan_sha256':row['plan_sha256']}) for row in batch['plans']]
            require(proposals==demo_plans.reconcile(root/'demonstration-plans',scan_root,target_report,
                    current['entries'],legacy_plans,count=cfg['candidate_count'],new_scan=origin==number),
                    'Demonstration proposal report differs')
            selection_pin=result.get('review_selection_sha256')
            selection_path=root/'review-selection.json'
            if selection_pin is not None:
                from . import librivox_review_sampling as sampling
                selection=human.pinned_json(selection_path,selection_pin)
                require(review_pin is not None and selection['schema']==sampling.SCHEMA
                        and selection['selected_manifest_sha256']==review_pin
                        and selection['training_authorized'] is False
                        and selection['selected_cohorts']==len(human.read(review_path,review_pin)[0]['cohorts']),
                        'Review sampling evidence differs')
            else:
                require(not selection_path.exists() and not selection_path.is_symlink()
                        and not selection_path.is_junction(),'Unexpected review sampling evidence')
            remaining=remaining_pages(cfg,reservation,current,scan_root,result['scan_sha256'],root,batch)
            require(result['remaining']==remaining,'Discovery backlog differs')
            next_offset=result['next_offset']
            if reservation['backlog']:
                require(next_offset==reservation['next_offset']
                        and result['scan_sha256']==reservation['backlog']['scan_sha256'],
                        'Retained scan continuation differs')
            else:
                require(next_offset is None or type(next_offset) is int
                        and reservation['next_offset']<next_offset<=discovery.MAX_OFFSET,
                        'Invalid discovery continuation')
            backlog=({'scan_attempt':origin,'scan_sha256':result['scan_sha256'],'remaining':remaining,
                      'combined':reservation['backlog'].get('combined',False) if reservation['backlog'] else True}
                     if remaining else None)
            if backlog and reservation['backlog'] and reservation['backlog'].get('historical_revisit'):
                backlog['historical_revisit']=True
            status=('awaiting-review' if result['proposed_sources'] or result['local_proposed_sources'] else
                    'exhausted' if (next_offset is None and not backlog) or number==cfg['max_runs'] else 'waiting')
            ledger=reservation['completed_batches']+[{'attempt':number,'batch_sha256':result['batch_sha256'],
                    'demonstration_proposals_sha256':result['demonstration_proposals_sha256']}]
            completed_yield_sources(cfg,{**reservation,'completed_batches':ledger})
            report={**reservation,'status':status,'next_offset':next_offset,'backlog':backlog,
                    'completed_batches':ledger,'batch_sha256':result['batch_sha256'],
                    'demonstration_proposals_sha256':result['demonstration_proposals_sha256'],
                    'next_due_epoch':time.time()+cfg['interval_seconds']}
        except Exception as exc:
            print(f'gobshite: metadata discovery blocked ({type(exc).__name__})',file=sys.stderr,flush=True)
        try:
            self.save(cfg,report)
        except Exception:
            print('gobshite: discovery status write failed; reservation retained',file=sys.stderr,flush=True)
        return True

    def execute(self,cfg,acquisition_config,number,stopping):
        env=dict(os.environ)
        env.pop('GOBSHITE_API_TOKEN',None)
        env.update(PYTHONSAFEPATH='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
        env['PYTHONPATH']=os.pathsep.join([str(Path(__file__).resolve().parents[1]),
            *[str(Path(p).resolve()) for p in env.get('PYTHONPATH','').split(os.pathsep) if p]])
        child=subprocess.Popen([sys.executable,'-P','-u','-m','gobshite.librivox_discovery_schedule',
              self.config,str(self.state),str(acquisition_config),str(number)],
              env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL)
        started=time.monotonic()
        try:
            while True:
                if stopping():
                    raise InterruptedError('Daemon stopping')
                require(cv.file_sha(Path(self.config))==cfg['config_sha256'],'Discovery configuration changed')
                remaining=cfg['timeout_seconds']-(time.monotonic()-started)
                if remaining<=0:
                    raise TimeoutError('Discovery deadline exceeded')
                try:
                    code=child.wait(timeout=min(10,remaining))
                    break
                except subprocess.TimeoutExpired:
                    pass
            require(code==0,'Discovery child failed')
            return cv.read_json(run_path(cfg,number)/'result.json',4096)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


if __name__=='__main__':
    if len(sys.argv)!=5:
        raise SystemExit(2)
    try:
        run_once(*sys.argv[1:4],int(sys.argv[4]))
    except Exception as exc:
        print(f'gobshite: discovery child failed ({type(exc).__name__})',file=sys.stderr,flush=True)
        raise SystemExit(1)
