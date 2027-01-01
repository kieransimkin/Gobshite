"""Host-local scheduled YouTube acquisition and origin analysis.

One bounded operation on the existing idle daemon worker. Explicit video
plans remain mandatory. A durable reservation prevents uncertain replay.
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

from . import youtube_audio as audio
from . import youtube_stemlab as bridge

ENV='GOBSHITE_YOUTUBE_COLLECTION'
SCHEMA='gobshite.youtube-collection.v1'
STATUS='gobshite.youtube-collection-status.v1'
MAX_VIDEOS=128
ANALYSIS_RESERVE=bridge.MAX_OUTPUT_BYTES+1024**2
SCRATCH_RESERVE=128*1024**2


def canonical(value, *, directory=False):
    p=Path(value)
    if (not p.is_absolute() or p.resolve()!=p or p.is_symlink() or p.is_junction()
            or not (p.is_dir() if directory else p.is_file())):
        raise ValueError('Require canonical existing private path')
    return p


def overlap(a,b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def load(path, state):
    path=canonical(path)
    doc=audio.load_json(path,256*1024)
    if (not isinstance(doc,dict) or not {'schema','scratch','max_storage_bytes','min_free_bytes','interval_seconds','videos'}<=set(doc)<={
            'schema','scratch','max_storage_bytes','min_free_bytes','interval_seconds','videos','full_analysis'}
            or doc['schema']!=SCHEMA
            or type(doc['max_storage_bytes']) is not int or not 2*1024**3<=doc['max_storage_bytes']<=128*1024**3
            or type(doc['min_free_bytes']) is not int or not 256*1024**2<=doc['min_free_bytes']<=64*1024**3
            or type(doc['interval_seconds']) is not int or not 60<=doc['interval_seconds']<=86400
            or not isinstance(doc['videos'],list) or not 1<=len(doc['videos'])<=MAX_VIDEOS):
        raise ValueError('Invalid bounded YouTube collection inventory')
    scratch=canonical(doc['scratch'],directory=True)
    workspace=state.parent
    if overlap(scratch,workspace) or overlap(path,workspace) or overlap(path,scratch):
        raise ValueError('Protect collection configuration and scratch from workspace access')
    if 'full_analysis' in doc:
        spec=doc['full_analysis']
        if (not isinstance(spec,dict) or set(spec)!={'config','config_sha256'}
                or not isinstance(spec['config_sha256'],str) or not audio.HEX.fullmatch(spec['config_sha256'])):
            raise ValueError('Require pinned full candidate analysis configuration')
        full=canonical(spec['config'])
        if overlap(full,workspace) or overlap(full,scratch):
            raise ValueError('Protect full-analysis configuration from writers')
    seen=set()
    rows=[]
    for r in doc['videos']:
        if (not isinstance(r,dict) or set(r)!={'video_id','plan','plan_sha256','config','config_sha256'}
                or not isinstance(r['video_id'],str) or not audio.VIDEO.fullmatch(r['video_id'])
                or r['video_id'] in seen):
            raise ValueError('Require distinct exact video identities')
        seen.add(r['video_id'])
        for key in ('plan','config'):
            p=canonical(r[key])
            if overlap(p,workspace) or overlap(p,scratch) or not audio.HEX.fullmatch(r[key+'_sha256']):
                raise ValueError('Require private pinned video and analysis inputs')
        rows.append(r)
    return doc,rows,scratch


def save(path,obj):
    """Atomic private status update, fsync file before publishing."""
    fd,name=tempfile.mkstemp(prefix='.status-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            json.dump(obj,stream,sort_keys=True,allow_nan=False)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name,path)
    finally:
        Path(name).unlink(missing_ok=True)


def used_bytes(root):
    """Count all regular files, including incomplete work and prior inventories."""
    total=0
    count=0
    stack=[root]
    while stack:
        directory=stack.pop()
        for p in directory.iterdir():
            count+=1
            if count>100000 or p.is_symlink() or p.is_junction():
                raise ValueError('Unexpected or unbounded collection storage')
            if p.is_dir():
                stack.append(p)
            elif p.is_file():
                total+=p.stat().st_size
            else:
                raise ValueError('Unexpected collection storage entry')
    return total


def prior(directory,row):
    path=directory/'status.json'
    expected={'schema':STATUS,'video_id':row['video_id'],
              'plan_sha256':row['plan_sha256'],'config_sha256':row['config_sha256'],
              'training_authorized':False}
    if not path.exists():
        if any(directory.iterdir()):
            raise ValueError('Unbound collection artifacts; inspect before resuming')
        return {**expected,'state':'ready','next_block':0,'receipt_sha256':None,'batches':[]}
    old=audio.load_json(path)
    if any(old.get(k)!=v for k,v in expected.items()):
        raise ValueError('Collection binding changed; inspect existing evidence')
    if (old.get('state') not in ('ready','running','blocked','acquired','complete')
            or type(old.get('next_block')) is not int or old['next_block']<0
            or not isinstance(old.get('batches'),list) or len(old['batches'])>180):
        raise ValueError('Invalid collection progress')
    return old


def verify_progress(directory,status,*,verify_asset=None):
    """Check committed progress; default callers always hash every block.

    Only the advisory efficiency audit supplies a bounded cached verifier.
    """
    if verify_asset is None:
        verify_asset=lambda path,pin: audio.file_sha(path)==pin
    expected=0
    if status['receipt_sha256'] is None:
        if (status['state']!='ready' or status['batches'] or status['next_block']!=0
                or (directory/'acquisition').exists()):
            raise ValueError('Unbound acquisition artifacts')
        return
    receipt=audio.load_json(directory/'acquisition/receipt.json')
    if audio.digest(receipt)!=status['receipt_sha256']:
        raise ValueError('Acquisition receipt changed')
    rate,frames=receipt['sample_rate'],receipt['frames']
    if (type(rate) is not int or not 24000<=rate<=96000 or type(frames) is not int
            or not 0<frames<=3600*rate or receipt.get('schema')!=audio.RECEIPT
            or receipt.get('training_authorized') is not False
            or receipt['video']['id']!=status['video_id']
            or receipt['plan_sha256']!=status['plan_sha256']
            or not audio.CHANNEL.fullmatch(receipt['video']['channel_id'])):
        raise ValueError('Invalid acquisition exposure binding')
    step=rate*bridge.CORE_SECONDS
    total=(frames+step-1)//step
    for batch in status['batches']:
        target=directory/f'analysis-{expected:06d}'
        manifest=audio.load_json(target/'manifest.json')
        if (batch.get('first_block')!=expected or audio.digest(manifest)!=batch.get('manifest_sha256')
                or manifest.get('schema')!=bridge.SCHEMA or manifest.get('first_block')!=expected
                or manifest.get('receipt_sha256')!=status['receipt_sha256']
                or manifest.get('plan_sha256')!=status['plan_sha256']
                or manifest.get('config_sha256')!=status['config_sha256']
                or manifest.get('total_blocks')!=total or manifest.get('training_authorized') is not False
                or len(manifest.get('blocks',[]))!=1):
            raise ValueError('Committed analysis manifest changed')
        row=manifest['blocks'][0]
        name=f"block-{expected*receipt['sample_rate']*bridge.CORE_SECONDS}.json"
        if (row.get('file')!=name or row.get('core_frames')!=
                [expected*step,min(frames,(expected+1)*step)]):
            raise ValueError('Unexpected analysis block identity or core clock')
        p=target/name
        if (p.is_symlink() or p.resolve()!=p or not p.is_file()
                or p.stat().st_size>bridge.MAX_OUTPUT_BYTES or not verify_asset(p,row['sha256'])
                or {x.name for x in target.iterdir()}!={name,'manifest.json'}):
            raise ValueError('Committed analysis asset changed')
        expected+=1
        if manifest.get('next_block')!=(expected if expected<total else None):
            raise ValueError('Committed analysis progress differs')
    if expected!=status['next_block'] or expected>total:
        raise ValueError('Invalid persisted analysis cursor')
    if status['state']=='complete' and expected!=total:
        raise ValueError('Incomplete completed inventory')
    if {x.name for x in directory.iterdir()}!={'status.json','acquisition',*
            (f'analysis-{i:06d}' for i in range(expected))}:
        raise ValueError('Uncommitted collection artifacts; inspect before resuming')
    return {'video_id':status['video_id'],'channel_id':receipt['video']['channel_id'],
            'receipt_sha256':status['receipt_sha256'],'rate':rate,
            'analysed_frames':min(frames,expected*step)}


class YouTubeCollection:
    def __init__(self,state,*,config):
        self.state=Path(state).resolve()
        self.root=self.state/'youtube-collection'
        self.config=Path(config)
        self.next_check=0.
        self.cursor=0
        from .youtube_review_queue import ReviewQueue
        self.review=ReviewQueue()
        self.review_turn=True

    def tick(self,release_model,*,stopping=lambda:False,acquire=audio.acquire,analyse=bridge.analyse):
        if stopping() or time.monotonic()<self.next_check:
            return False
        self.next_check=time.monotonic()+60
        try:
            doc,rows,scratch=load(self.config,self.state)
            self.next_check=time.monotonic()+doc['interval_seconds']
            if self.root.is_symlink() or self.root.is_junction():
                raise ValueError('Invalid collection root')
            self.root.mkdir(mode=0o700,exist_ok=True)
            used=used_bytes(self.root)
        except Exception as exc:
            print(f'gobshite: YouTube collection deferred ({type(exc).__name__})',file=sys.stderr,flush=True)
            return False
        if self.review_turn and doc.get('full_analysis'):
            self.review_turn=False
            try:
                if self.review.tick(self.root,doc,rows,scratch,used,release_model,stopping):
                    return True
            except Exception as exc:
                print(f'gobshite: YouTube review deferred ({type(exc).__name__})',file=sys.stderr,flush=True)
        else:
            self.review_turn=True
        for i in range(len(rows)):
            if stopping():
                return False
            index=(self.cursor+i)%len(rows)
            row=rows[index]
            directory=self.root/row['video_id']
            try:
                plan_path,config_path=Path(row['plan']),Path(row['config'])
                p=audio.plan(plan_path,row['plan_sha256'])
                if p['video_id']!=row['video_id']:
                    raise ValueError('Video inventory differs from plan')
                bridge.config(config_path,row['config_sha256'])
                if directory.is_symlink() or directory.is_junction():
                    raise ValueError('Invalid video storage')
                directory.mkdir(mode=0o700,exist_ok=True)
                status=prior(directory,row)
                if status['state'] in ('running','blocked'):
                    continue # uncertain work requires explicit operator investigation
                verify_progress(directory,status)
                if status['state']=='complete':
                    continue
                acquiring=status['receipt_sha256'] is None
                from .youtube_presentation_clock import MAX_LOG
                reserve=(p['max_encoded_bytes']+audio.MAX_WAV+audio.MAX_JSON+MAX_LOG+1024**2
                         if acquiring else ANALYSIS_RESERVE)
                if (used+reserve>doc['max_storage_bytes']
                        or shutil.disk_usage(self.root).free<doc['min_free_bytes']+reserve
                        or (not acquiring and shutil.disk_usage(scratch).free<
                            doc['min_free_bytes']+SCRATCH_RESERVE+reserve)):
                    continue
                if stopping():
                    return False
                save(directory/'status.json',{**status,'state':'running','operation':'acquire' if acquiring else 'analyse'})
            except Exception as exc:
                print(f'gobshite: YouTube video deferred ({type(exc).__name__})',file=sys.stderr,flush=True)
                continue
            self.cursor=(index+1)%len(rows)
            try:
                if stopping():
                    raise InterruptedError('Daemon stopping')
                release_model()
                if acquiring:
                    result=acquire(plan_path,directory/'acquisition',plan_pin=row['plan_sha256'],stopping=stopping)
                    status.update(state='acquired',receipt_sha256=audio.digest(result))
                else:
                    first=status['next_block']
                    result=analyse(directory/'acquisition',directory/f'analysis-{first:06d}',
                                   receipt_pin=status['receipt_sha256'],plan_path=plan_path,
                                   plan_pin=row['plan_sha256'],config_path=config_path,
                                   config_pin=row['config_sha256'],scratch=scratch,first=first,limit=1,
                                   stopping=stopping)
                    status['batches'].append({'first_block':first,'manifest_sha256':audio.digest(result)})
                    status.update(state='complete' if result['next_block'] is None else 'acquired',
                                  next_block=first+1)
                verify_progress(directory,status)
                if used_bytes(self.root)>doc['max_storage_bytes']:
                    raise ValueError('Collection exceeded storage budget')
                save(directory/'status.json',status)
            except Exception as exc:
                # Keep the reservation and any completed or partial evidence;
                # never automatically delete or replay an uncertain operation.
                try:
                    old=audio.load_json(directory/'status.json')
                    save(directory/'status.json',{**old,'state':'blocked','reason':type(exc).__name__})
                except Exception:
                    pass
                print(f'gobshite: YouTube collection blocked ({type(exc).__name__})',file=sys.stderr,flush=True)
            return True
        return False
