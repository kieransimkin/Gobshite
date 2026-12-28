"""Host-opt-in automatic plan staging and counts-only review discovery.

Runs at idle job-worker boundaries alongside the existing multi-plan queue.
No human review writes, permission creation, imports or training admission.
"""
from __future__ import annotations

from pathlib import Path
import sys
import time

from . import radio_asr_queue as queue
from . import radio_asr_schedule as ras
from . import radio_plan_builder as builder
from .dataset import write_jsonl
from .geezer_media import file_hash
from .radio_acoustic import read_json
from .radio_transcript_review import cli_progress, review_status

ENV='GOBSHITE_RADIO_PIPELINE'
SCHEMA='gobshite.radio-pipeline.v1'
STATUS='gobshite.radio-pipeline-status.v1'
INDEX='gobshite.radio-pipeline-review-index.v1'
FILENAME='radio-pipeline.json'


def settings(path, state, queue_config):
    p=ras.local(str(path))
    obj,h=builder.bound_json(p,256*1024)
    if set(obj)!={'schema','interval_seconds','plan_limit','review_limit','prior_plans','review_index'} or obj['schema']!=SCHEMA:
        raise ValueError('Invalid radio pipeline inventory')
    for k,lo,hi in (('interval_seconds',900,86400),('plan_limit',1,100),('review_limit',1,8)):
        if type(obj[k]) is not int or not lo<=obj[k]<=hi:
            raise ValueError('Invalid pipeline cadence or batch limit')
    if not isinstance(obj['prior_plans'],list) or len(obj['prior_plans'])>100:
        raise ValueError('Invalid explicit prior plan history')
    cfg,root,spool,receipts,inv,heldout=queue.inventory(queue_config,state)
    prior=[ras.local(raw) for raw in obj['prior_plans']]
    index=ras.local(obj['review_index']) if obj['review_index'] is not None else None
    _,model,_,_,bindings=builder.permissions(inv)
    protected=[p,*prior,*heldout,model,root,ras.local(str(queue_config)),*(q for q,_ in bindings)]
    if index is not None:
        protected.append(index)
    if any(ras.overlap(dest,x) for dest in (state,spool,receipts) for x in protected):
        raise ValueError('Keep pipeline writers separate from protected inputs')
    reviews={}
    if index is not None:
        data,_=builder.bound_json(index,512*1024)
        if (set(data)!={'schema','reviews'} or data['schema']!=INDEX
                or not isinstance(data['reviews'],dict) or len(data['reviews'])>builder.MAX_HISTORY):
            raise ValueError('Invalid private review index')
        for ident,raw in data['reviews'].items():
            builder.digest(ident)
            review=ras.local(raw)
            if any(ras.overlap(dest,review) for dest in (state,spool,receipts,root,model)):
                raise ValueError('Keep human reviews outside input and writer trees')
            reviews[ident]=review
    if file_hash(p)!=h:
        raise ValueError('Pipeline inventory changed during validation')
    return obj,h,cfg,root,spool,receipts,inv,heldout,prior,reviews


class RadioPipeline:
    def __init__(self,state,*,config,asr):
        self.state=Path(state).resolve()
        self.config=config
        self.asr=asr
        self.path=self.state/FILENAME
        self.next_check=0.
        self.ready=False

    def save(self,report):
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Pipeline status cannot be a link')
        exists=self.path.exists()
        if exists and (not self.path.is_file() or read_json(self.path,limit=2*1024*1024).get('schema')!=STATUS):
            raise ValueError('Refusing to replace unrelated pipeline status')
        write_jsonl(self.path,[report],overwrite=exists)

    def prior(self,h):
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Invalid pipeline state location')
        if not self.path.exists():
            return {},0
        old=read_json(self.path,limit=2*1024*1024)
        if old.get('schema')!=STATUS or old.get('config_sha256')!=h:
            raise ValueError('Pipeline inventory changed; inspect/archive old status while stopped')
        due=old.get('next_due_epoch',0)
        if type(due) not in (int,float) or not 0<=due<10**11:
            raise ValueError('Invalid pipeline deadline')
        return old,due

    def discover(self, cfg, root, spool, receipts, inv, heldout, reviews, limit, old, progress):
        # Round-robin by immutable plan digest. Only scan a bounded subset each
        # cycle; keep previous counts and their timestamps, not transcript data.
        plans=[]
        for i,p in enumerate(spool.iterdir(),1):
            if i>builder.MAX_ENTRIES:
                raise ValueError('Pipeline spool exceeds entry limit')
            match=builder.PLAN_NAME.fullmatch(p.name)
            if match:
                p=ras.local(str(p)); _,h=builder.known_audio(p)
                if h!=match.group(1):
                    raise ValueError('Pipeline plan changed')
                plans.append((h,p))
                if len(plans)>builder.MAX_HISTORY:
                    raise ValueError('Pipeline history exceeds limit')
            elif p.name.startswith('plan-'):
                raise ValueError('Unrecognized pipeline plan filename')
        plans.sort()
        cursor=old.get('review_cursor') or ''
        if cursor:
            builder.digest(cursor)
        order=[x for x in plans if x[0]>cursor]+[x for x in plans if x[0]<=cursor]
        prior=old.get('reviews',{})
        if not isinstance(prior,dict):
            raise ValueError('Invalid persisted review counts')
        # Copy only the safe, known output schema from earlier scan results.
        allowed=('planned','completed','pending','approved','rejected','new','preserved','missing')
        actions={'init-review-manifest','refresh-review-manifest','review-pending-transcripts',
                 'import-approved-transcripts','collect-remaining-transcripts','no-pending-review'}
        results={}
        for h,_ in plans:
            row=prior.get(h)
            if isinstance(row,dict) and type(row.get('scanned_epoch')) in (int,float):
                if row.get('status')=='scanned' and row.get('next_action') in actions and isinstance(row.get('counts'),dict):
                    counts={k:row['counts'].get(k) for k in allowed}
                    if all(type(v) is int and 0<=v<=500 for v in counts.values()):
                        results[h]={'status':'scanned','scanned_epoch':row['scanned_epoch'],'counts':counts,'next_action':row['next_action']}
                elif row.get('status')=='blocked':
                    results[h]={'status':'blocked','scanned_epoch':row['scanned_epoch']}
        for h,p in order[:limit]:
            progress('Checking current authorization and review-ready receipts')
            try:
                queue.validate_authorization({'permissions':str(inv),'heldout':[str(x) for x in heldout]},root,p,h)
                result=review_status(root,p,receipts,heldout=heldout,previous=reviews.get(h),progress=progress)
                counts={k:result[k] for k in allowed}
                if any(type(v) is not int or not 0<=v<=500 for v in counts.values()) or result['next_action'] not in actions:
                    raise ValueError('Invalid review status result')
                results[h]={'status':'scanned','scanned_epoch':time.time(),'counts':counts,'next_action':result['next_action']}
            except Exception as exc:
                results[h]={'status':'blocked','scanned_epoch':time.time(),'reason':type(exc).__name__}
            cursor=h
        return results,cursor,len(plans)

    def tick(self,release_model):
        # Do not let periodic planning monopolize the shared worker: one pass
        # per interval. Ordinary queued work retains precedence in JobService.
        if time.monotonic()>=self.next_check:
            self.next_check=time.monotonic()+60
            try:
                obj,h,cfg,root,spool,receipts,inv,heldout,prior,reviews=settings(self.config,self.state,self.asr.config)
                old,due=self.prior(h)
                if time.time()>=due:
                    report={'schema':STATUS,'config_sha256':h,'status':'scanning',
                            'started_epoch':time.time(),'next_due_epoch':time.time()+obj['interval_seconds'],
                            'training_authorized':False}
                    self.save(report)
                    with cli_progress() as progress:
                        try:
                            result=builder.build(root,inv,spool,heldout=heldout,prior=prior,limit=obj['plan_limit'],
                                                 progress=progress,expected_model_fingerprint=cfg['model_fingerprint'])
                            report['planner']={'status':result['status'],'planned':result['planned'],
                                               'counts':result['counts']}
                        except Exception as exc:
                            report['planner']={'status':'blocked','reason':type(exc).__name__}
                        try:
                            rows,cursor,total=self.discover(cfg,root,spool,receipts,inv,heldout,reviews,obj['review_limit'],old,progress)
                            report.update(reviews=rows,review_cursor=cursor,total_plans=total)
                        except Exception as exc:
                            report.update(reviews={},review_cursor=None,review_error=type(exc).__name__)
                    report['status']='complete' if report['planner']['status']!='blocked' and 'review_error' not in report else 'blocked'
                    report['finished_epoch']=time.time()
                    self.save(report)
                self.ready=True
            except Exception as exc:
                print(f'gobshite: radio pipeline blocked ({type(exc).__name__})',file=sys.stderr,flush=True)
                # An invalid automation configuration must not silently enable
                # processing through an unreviewed alternative queue policy.
                self.ready=False
                return False
        return self.asr.tick(release_model) if self.ready else False
