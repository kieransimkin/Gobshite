"""Permission-bound local Common Voice pending preparation on the daemon worker."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from . import licensed_speech_pending as cv
from .dataset import write_jsonl
from .youtube_audio import file_sha

ENV='GOBSHITE_LICENSED_SPEECH_SCHEDULE'
SCHEMA='gobshite.licensed-speech-schedule.v1'
STATUS='gobshite.licensed-speech-schedule-status.v1'
FILENAME='licensed-speech-schedule.json'
MAX_BATCHES=32
MAX_BATCH=8
RESERVE=12*2**30
BATCH_BYTES=32*1024**2


def require(ok,message):
    if not ok:
        raise ValueError(message)


def local(value,*,directory=False):
    require(isinstance(value,str),'Require explicit local path')
    path=Path(value)
    require(path.is_absolute() and path.resolve()==path and not path.is_symlink()
            and not path.is_junction() and (path.is_dir() if directory else path.is_file()),
            'Require canonical existing local path')
    return path


def overlaps(a,b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def load(config,state):
    config=local(str(config))
    state=local(str(state),directory=True)
    pin=file_sha(config)
    obj=cv.read_json(config,64*1024)
    fields={'schema','source_root','output_root','speech_config','speech_config_sha256',
            'readme_sha256','metadata_sha256','model_fingerprint','acknowledge_source_terms',
            'interval_seconds','batch_limit','max_batches','timeout_seconds'}
    require(isinstance(obj,dict) and set(obj) in (fields,fields|{'prior_inventory'}) and obj['schema']==SCHEMA
            and obj['acknowledge_source_terms'] is True,'Require explicit local source authorization')
    for key,lo,hi in (('interval_seconds',900,86400),('batch_limit',1,MAX_BATCH),
                      ('max_batches',1,MAX_BATCHES),('timeout_seconds',60,1800)):
        require(type(obj[key]) is int and lo<=obj[key]<=hi,'Invalid licensed intake resource limit')
    for key in ('speech_config_sha256','readme_sha256','metadata_sha256','model_fingerprint'):
        require(isinstance(obj[key],str) and cv.HEX.fullmatch(obj[key]),'Expected exact evidence digests')
    root=local(obj['source_root'],directory=True)
    output=local(obj['output_root'],directory=True)
    speech=local(obj['speech_config'])
    require(file_sha(speech)==obj['speech_config_sha256'],'Speech config changed')
    speech_doc=cv.read_json(speech,64*1024)
    model=local(speech_doc['path'],directory=True)
    require(not any(overlaps(writer,p) for writer in (state,output)
                    for p in (root,config,speech,model)) and not overlaps(state,output),
            'Separate scheduler writers from source and model inputs')
    for filename,key in (('README.md','readme_sha256'),('ss-corpus-en.tsv','metadata_sha256')):
        p=local(str(root/filename))
        require(p.stat().st_size<=cv.MAX_METADATA and file_sha(p)==obj[key],
                'Publisher metadata changed')
    if 'prior_inventory' in obj:
        from .licensed_speech_exclusions import load as prior_load
        prior_load(obj['prior_inventory'],writers=(state,output))
    require(file_sha(config)==pin,'Schedule changed while loading')
    return {**obj,'source_root':root,'output_root':output,'speech_config':speech,'config_sha256':pin}


def history(cfg,completed,batch_pins,*,pcm_hashes=None):
    """Audit every previous scheduled batch before reserving another."""
    root=cfg['output_root']
    require(type(completed) is int and 0<=completed<=cfg['max_batches'],'Invalid completed count')
    require(isinstance(batch_pins,list) and len(batch_pins)==completed,
            'Incomplete completed batch pins')
    expected={f'batch-{i:04d}' for i in range(1,completed+1)}
    require({p.name for p in root.iterdir()}==expected,'Unexpected or incomplete output inventory')
    sources,groups=set(),set()
    for i in range(1,completed+1):
        batch=local(str(root/f'batch-{i:04d}'),directory=True)
        require({p.name for p in batch.iterdir()}=={'plan.json','cohort'},'Unexpected batch artifacts')
        manifest=cv.read_json(local(str(batch/'plan.json')))
        cohort=local(str(batch/'cohort'),directory=True)
        require(file_sha(batch/'plan.json')==file_sha(cohort/'input-manifest.json'),
                'Reserved batch manifest differs')
        receipt=cv.audit(cfg['source_root'],cohort,fingerprint=cfg['model_fingerprint'])
        require(receipt['source_count']==cfg['batch_limit'],'Previous batch count differs')
        require(batch_pins[i-1]=={'plan_sha256':file_sha(batch/'plan.json'),
                'results_sha256':receipt['results_sha256']},'Completed batch evidence changed')
        if pcm_hashes is not None:
            batch_pcm=audited_pcm(cohort,receipt)
            require(not pcm_hashes & batch_pcm,'Repeated decoded PCM in scheduled history')
            pcm_hashes.update(batch_pcm)
        for row in manifest['source_rows']:
            source,group=row['source_sha256'],row['speaker_group_sha256']
            require(source not in sources and group not in groups,'Repeated scheduled source or group')
            sources.add(source)
            groups.add(group)
    return sources,groups


def audited_pcm(cohort,receipt):
    import hashlib
    path=cohort/'results.jsonl'
    require(path.is_file() and not path.is_symlink() and path.resolve()==path,
            'Require audited journal')
    with path.open('rb') as stream:
        raw=stream.read(cv.MAX_METADATA+1)
    require(len(raw)<=cv.MAX_METADATA and hashlib.sha256(raw).hexdigest()==receipt['results_sha256'],
            'Audited journal changed')
    records=[json.loads(line) for line in raw.splitlines()]
    pins={r['pcm_sha256'] for r in records}
    require(len(records)==len(pins)==receipt['source_count'] and
            all(isinstance(p,str) and cv.HEX.fullmatch(p) for p in pins),
            'Invalid audited PCM inventory')
    return pins


def run_batch(cfg,completed,state,batch_pins,*,collection=None):
    pcms=set()
    sources,groups=history(cfg,completed,batch_pins,pcm_hashes=pcms)
    prior=cfg.get('prior_inventory')
    if prior is not None:
        from .licensed_speech_exclusions import exclusions
        prior_sources,prior_groups,prior_pcm,_=exclusions(prior,writers=(state,cfg['output_root']))
        require(not (sources & prior_sources or groups & prior_groups or pcms & prior_pcm),
                'Existing scheduled batch overlaps declared prior inventory')
        sources.update(prior_sources)
        groups.update(prior_groups)
        pcms.update(prior_pcm)
    if collection is not None:
        collection.require_room()
        indexed_sources,indexed_groups,indexed_pcm=collection.exclusions()
        sources.update(indexed_sources)
        groups.update(indexed_groups)
        pcms.update(indexed_pcm)
    require(completed<cfg['max_batches'],'Scheduled batch limit reached')
    require(shutil.disk_usage(cfg['output_root']).free>=RESERVE+BATCH_BYTES,
            'Insufficient disk reserve')
    manifest=cv.plan(cfg['source_root'],cfg['batch_limit'],exclude=sources,
                     exclude_groups=groups,workspace=state.parent)
    require(manifest['readme_sha256']==cfg['readme_sha256'] and
            manifest['metadata_sha256']==cfg['metadata_sha256'],'Publisher metadata changed')
    if prior is not None:
        manifest['selection']+=f'; scheduled prior inventory {prior["sha256"]}'
    if collection is not None:
        manifest['selection']+=f'; collection index {cv.row_hash(collection.doc)}'
    batch=cfg['output_root']/f'batch-{completed+1:04d}'
    batch.mkdir(mode=0o700)
    write_jsonl(batch/'plan.json',[manifest])
    result=cv.prepare(cfg['source_root'],batch/'plan.json',batch/'cohort',
                      fingerprint=cfg['model_fingerprint'],config=cfg['speech_config'],
                      acknowledge=True)
    require(result['source_count']==cfg['batch_limit'] and result['training_eligible'] is False
            and result['formal_qualification'] is False,'Invalid pending batch result')
    collision=bool(pcms & audited_pcm(batch/'cohort',result))
    if collection is not None:
        from .licensed_collection_index import common_voice_plan
        collection.register(common_voice_plan(cfg['source_root'],batch/'cohort',
                                               cfg['model_fingerprint'],result))
    require(not collision,'Exact decoded PCM collision; retain batch for operator inspection')
    return {**{k:result[k] for k in ('source_count','pending_review','held_acoustic',
                                  'pending_seconds','held_seconds','results_sha256')},
            'plan_sha256':file_sha(batch/'plan.json')}


def run_child(config,state,pin,completed,destination):
    from .daemon import Lease
    state=local(str(state),directory=True)
    dest=Path(destination)
    require(dest.name=='result.json' and not dest.exists() and not dest.is_symlink()
            and dest.parent.parent==state and dest.parent.name.startswith('.licensed-speech-')
            and local(str(dest.parent),directory=True)==dest.parent,'Invalid private result location')
    with Lease(state/'worker.lock'):
        cfg=load(config,state)
        require(cfg['config_sha256']==pin,'Schedule changed before execution')
        reservation=cv.read_json(state/FILENAME,64*1024)
        require(reservation['schema']==STATUS and reservation['status']=='running'
                and reservation['config_sha256']==pin
                and reservation['completed_batches']==int(completed)
                and reservation['training_authorized'] is False,'Missing batch reservation')
        from .licensed_collection_index import locked, common_voice_plan
        with locked(state) as collection:
            # Adopt completed pre-index batches only after their original audit.
            history(cfg,int(completed),reservation['batch_pins'])
            for i,entry in enumerate(reservation['batch_pins'],1):
                cohort=cfg['output_root']/f'batch-{i:04d}'/'cohort'
                collection.register(common_voice_plan(cfg['source_root'],cohort,
                    cfg['model_fingerprint'],entry))
            result=run_batch(cfg,int(completed),state,reservation['batch_pins'],collection=collection)
        require(load(config,state)['config_sha256']==pin,'Schedule changed during execution')
        write_jsonl(dest,[result])


def validate_counts(result,limit):
    fields={'source_count','pending_review','held_acoustic','pending_seconds',
            'held_seconds','results_sha256','plan_sha256'}
    require(isinstance(result,dict) and set(result)==fields,'Invalid scheduled result fields')
    require(all(type(result[k]) is int and 0<=result[k]<=limit
                for k in ('source_count','pending_review','held_acoustic')) and
            result['source_count']==limit and result['pending_review']+result['held_acoustic']==limit,
            'Incomplete scheduled counts')
    for count,seconds in (('pending_review','pending_seconds'),('held_acoustic','held_seconds')):
        value=result[seconds]
        require(type(value) in (int,float) and math.isfinite(value)
                and 5.8*result[count]-1e-6<=value<=10.2*result[count]+1e-6,
                'Invalid scheduled duration')
    require(all(isinstance(result[k],str) and cv.HEX.fullmatch(result[k])
                for k in ('results_sha256','plan_sha256')),'Invalid scheduled result pins')
    return result


class LicensedSpeechSchedule:
    def __init__(self,state,*,config):
        self.state=Path(state).resolve()
        self.config=str(config)
        self.path=self.state/FILENAME
        self.next_check=0.

    def save(self,report):
        require(not self.path.is_symlink() and not self.path.is_junction(),
                'Invalid schedule status path')
        if self.path.exists():
            require(cv.read_json(self.path,64*1024).get('schema')==STATUS,
                    'Refusing unrelated status overwrite')
        write_jsonl(self.path,[report],overwrite=self.path.exists())

    def prior(self,cfg,now):
        require(not self.path.is_symlink() and not self.path.is_junction(),
                'Invalid schedule status path')
        if not self.path.exists():
            return 0,True,[]
        old=cv.read_json(self.path,64*1024)
        require(old['schema']==STATUS and old['config_sha256']==cfg['config_sha256']
                and old['training_authorized'] is False
                and old['status'] in ('running','blocked','waiting','complete'),
                'Inspect changed or uncertain schedule while stopped')
        n=old['completed_batches']
        require(type(n) is int and 0<=n<=cfg['max_batches'],'Invalid completed batches')
        pins=old['batch_pins']
        require(isinstance(pins,list) and len(pins)==n and all(
            isinstance(p,dict) and set(p)=={'plan_sha256','results_sha256'} and
            all(isinstance(v,str) and cv.HEX.fullmatch(v) for v in p.values()) for p in pins),
            'Invalid completed batch evidence pins')
        if old['status']!='waiting' or n>=cfg['max_batches']:
            return n,False,pins
        due=old['next_due_epoch']
        require(type(due) in (int,float) and math.isfinite(due) and 0<=due<10**11,
                'Invalid schedule deadline')
        return n,due<=now,pins

    def tick(self,release_model,*,stopping=lambda:False):
        if stopping() or time.monotonic()<self.next_check:
            return False
        self.next_check=time.monotonic()+60
        try:
            cfg=load(self.config,self.state)
            completed,due,batch_pins=self.prior(cfg,time.time())
            if not due or stopping():
                return False
            if shutil.disk_usage(cfg['output_root']).free<RESERVE+BATCH_BYTES:
                return False
            report=dict(schema=STATUS,config_sha256=cfg['config_sha256'],status='running',
                        completed_batches=completed,batch_pins=batch_pins,started_epoch=time.time(),training_authorized=False)
            self.save(report)
        except Exception as exc:
            print(f'gobshite: licensed speech schedule deferred ({type(exc).__name__})',
                  file=sys.stderr,flush=True)
            return False
        start=time.monotonic()
        try:
            print('gobshite: scheduled local licensed speech batch; unloading resident model',
                  file=sys.stderr,flush=True)
            if stopping():
                raise InterruptedError('Daemon stopping')
            release_model()
            counts=self.execute(cfg,completed,stopping)
            counts=validate_counts(counts,cfg['batch_limit'])
            pin={k:counts[k] for k in ('plan_sha256','results_sha256')}
            report.update(status='complete' if completed+1==cfg['max_batches'] else 'waiting',
                          completed_batches=completed+1,batch_pins=[*batch_pins,pin],counts=counts,
                          next_due_epoch=time.time()+cfg['interval_seconds'])
        except Exception as exc:
            report.update(status='blocked',reason=type(exc).__name__)
        report.update(finished_epoch=time.time(),elapsed_seconds=round(time.monotonic()-start,2))
        try:
            self.save(report)
        except Exception:
            print('gobshite: licensed speech status write failed; reservation retained',
                  file=sys.stderr,flush=True)
        print(f'gobshite: licensed speech schedule {report["status"]}',file=sys.stderr,flush=True)
        return True

    def execute(self,cfg,completed,stopping):
        env=dict(os.environ)
        env.pop('GOBSHITE_API_TOKEN',None)
        env.update(PYTHONSAFEPATH='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
        env['PYTHONPATH']=os.pathsep.join([str(Path(__file__).resolve().parents[1]),
            *[str(Path(p).resolve()) for p in env.get('PYTHONPATH','').split(os.pathsep) if p]])
        with tempfile.TemporaryDirectory(prefix='.licensed-speech-',dir=self.state) as tmp:
            dest=Path(tmp)/'result.json'
            child=subprocess.Popen([sys.executable,'-P','-u','-m','gobshite.licensed_speech_schedule',
                self.config,str(self.state),cfg['config_sha256'],str(completed),str(dest)],
                env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            start=time.monotonic()
            try:
                while True:
                    if stopping():
                        raise InterruptedError('Daemon stopping')
                    if file_sha(Path(self.config))!=cfg['config_sha256']:
                        raise ValueError('Schedule changed during batch')
                    left=cfg['timeout_seconds']-(time.monotonic()-start)
                    if left<=0:
                        raise TimeoutError('Licensed intake deadline exceeded')
                    try:
                        code=child.wait(timeout=min(10,left))
                        break
                    except subprocess.TimeoutExpired:
                        print(f'gobshite: licensed speech batch elapsed {time.monotonic()-start:.0f}s',
                              file=sys.stderr,flush=True)
                require(code==0,'Licensed intake child failed')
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
    except Exception:
        raise SystemExit(1)
