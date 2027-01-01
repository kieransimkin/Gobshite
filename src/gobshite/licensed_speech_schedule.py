"""Permission-bound licensed speech preparation on the daemon worker."""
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


class AwaitingAcquisition(RuntimeError):
    """A configured source has not yet published a completed acquisition."""


def adapter(cfg):
    if cfg.get('kind')=='vctk':
        from . import vctk_speech_pending as vctk
        return vctk
    if cfg.get('kind')=='slr83':
        from . import slr83_speech_pending as slr
        return slr
    if cfg.get('kind') in ('librivox','librivox-reader'):
        from . import librivox_speech_pending as lv
        return lv
    return cv


def acquisition_kind(kind):
    return {'vctk':'vctk','slr83':'slr83-source','librivox':'librivox-source','librivox-reader':'librivox-reader-source'}[kind]


def acquired_source(obj,state):
    from . import licensed_acquisition_schedule as acquisition
    from . import licensed_acquisition as manager
    config=manager.canonical(obj['acquisition_config'])
    manager.pending.pin(obj['acquisition_config_sha256'])
    acq=acquisition.load(config,state)
    require(acq['config_sha256']==obj['acquisition_config_sha256'],
            'Acquisition authorization differs')
    ident=obj['source_id']
    require(isinstance(ident,str) and ident in acq['sources']
            and acq['entries'][ident]['kind']==acquisition_kind(obj['kind']),
            'Require matching scheduled publisher source')
    status=acquisition.preparation_status(state,acq)
    if ident not in status['completed']:
        require(status['status']!='blocked','Publisher acquisition blocked; inspect its reservation')
        raise AwaitingAcquisition('Waiting for completed publisher acquisition')
    entry=acq['entries'][ident]
    root=manager.intake_root(entry)
    receipt=manager.canonical(entry['directory']/'acquisition.json')
    require(receipt.stat().st_size<=64*1024 and file_sha(receipt)==status['completed'][ident],
            'Completed acquisition receipt changed')
    binding={'acquisition_config_sha256':acq['config_sha256'],
             'inventory_sha256':acq['inventory_sha256'],
             'receipt_sha256':status['completed'][ident]}
    if obj['kind']=='slr83':
        from . import slr83_acquisition as slr
        record=slr.receipt(root)
        binding.update(archive_sha256=record['archive']['sha256'],
                       archive_index_sha256=record['archive_index_sha256'],
                       combined_index_sha256=record['combined_index_sha256'])
    elif obj['kind']=='librivox-reader':
        from . import librivox_reader_acquisition as reader
        plan=manager.reader_plan(entry)
        binding.update(reader_plan_sha256=entry['plan_sha256'],
                       catalogue_sha256=plan['catalogue_sha256'],
                       archive_metadata_sha256=plan['archive_metadata_sha256'])
    elif obj['kind']=='librivox':
        from . import librivox_acquisition as lv
        record=lv.recorded_source(root)
        discovery=manager.canonical(root/'discovery.json')
        require(discovery.stat().st_size<=lv.MAX_METADATA
                and file_sha(discovery)==record['discovery_sha256'],
                'LibriVox discovery receipt differs')
        snapshots=cv.read_json(discovery,lv.MAX_METADATA)['metadata_sha256']
        require(set(snapshots)==set(lv.WORKS),'LibriVox metadata snapshot inventory differs')
        binding.update(discovery_sha256=record['discovery_sha256'],metadata_sha256=snapshots)
    else:
        readme=manager.canonical(root/'README.txt')
        metadata=manager.canonical(root/'speaker-info.txt')
        require(readme.stat().st_size<=65536 and metadata.stat().st_size<=65536,
                'VCTK metadata outside size budget')
        binding.update(readme_sha256=file_sha(readme),metadata_sha256=file_sha(metadata))
    # Separate all scheduler writers from the whole acquisition tree, not just corpus/.
    protected=[config,acq['inventory']]
    for item in acq['entries'].values():
        protected.append(item['directory'])
        if item['kind']=='slr83':
            protected.extend((item['directory'].parent,Path(item['combined_index'])))
    return root,binding,protected,acq['inventory']


def load(config,state):
    config=local(str(config))
    state=local(str(state),directory=True)
    pin=file_sha(config)
    obj=cv.read_json(config,64*1024)
    fields={'schema','source_root','output_root','speech_config','speech_config_sha256',
            'readme_sha256','metadata_sha256','model_fingerprint','acknowledge_source_terms',
            'interval_seconds','batch_limit','max_batches','timeout_seconds'}
    vctk_fields=(fields-{'source_root','readme_sha256','metadata_sha256'})|{
        'kind','acquisition_config','acquisition_config_sha256','source_id'}
    require(isinstance(obj,dict) and obj.get('schema')==SCHEMA
            and obj.get('acknowledge_source_terms') is True,'Require explicit local source authorization')
    kind=obj.get('kind','common-voice')
    require((kind=='common-voice' and set(obj) in (fields,fields|{'prior_inventory'}))
            or (kind in ('vctk','slr83','librivox','librivox-reader') and set(obj)==vctk_fields),'Invalid licensed intake source fields')
    for key,lo,hi in (('interval_seconds',900,86400),('batch_limit',1,MAX_BATCH),
                      ('max_batches',1,MAX_BATCHES),('timeout_seconds',60,1800)):
        require(type(obj[key]) is int and lo<=obj[key]<=hi,'Invalid licensed intake resource limit')
    for key in (('speech_config_sha256','model_fingerprint') if kind in ('vctk','slr83','librivox','librivox-reader') else
                ('speech_config_sha256','readme_sha256','metadata_sha256','model_fingerprint')):
        require(isinstance(obj[key],str) and cv.HEX.fullmatch(obj[key]),'Expected exact evidence digests')
    binding=None
    protected=[]
    acquisition_inventory=None
    if kind in ('vctk','slr83','librivox','librivox-reader'):
        root,binding,protected,acquisition_inventory=acquired_source(obj,state)
        if kind=='vctk':
            obj={**obj,'readme_sha256':binding['readme_sha256'],'metadata_sha256':binding['metadata_sha256']}
    else:
        root=local(obj['source_root'],directory=True)
    output=local(obj['output_root'],directory=True)
    speech=local(obj['speech_config'])
    require(file_sha(speech)==obj['speech_config_sha256'],'Speech config changed')
    speech_doc=cv.read_json(speech,64*1024)
    model=local(speech_doc['path'],directory=True)
    require(not any(overlaps(writer,p) for writer in (state,output)
                    for p in (root,config,speech,model,*protected)) and not overlaps(state,output),
            'Separate scheduler writers from source and model inputs')
    if kind=='slr83':
        # The original publisher auditor requires direct children of the archive.
        # Only deterministic cohort destinations are writable, never the source files.
        destinations=slr_destinations(root,pin,obj['max_batches'])
        require(not any(overlaps(dest,p) for dest in destinations
                        for p in (config,speech,model,*[p for p in protected if p!=root])),
                'Separate scheduled OpenSLR cohorts from protected evidence')
    elif kind not in ('librivox','librivox-reader'):
        filenames=('README.txt','speaker-info.txt') if kind=='vctk' else ('README.md','ss-corpus-en.tsv')
        for filename,key in zip(filenames,('readme_sha256','metadata_sha256')):
            p=local(str(root/filename))
            require(p.stat().st_size<=cv.MAX_METADATA and file_sha(p)==obj[key],
                    'Publisher metadata changed')
    if 'prior_inventory' in obj:
        from .licensed_speech_exclusions import load as prior_load
        prior_load(obj['prior_inventory'],writers=(state,output))
    require(file_sha(config)==pin,'Schedule changed while loading')
    return {**obj,'source_root':root,'output_root':output,'speech_config':speech,
            'config_sha256':pin,'kind':kind,'source_binding':binding,'acquisition_inventory':acquisition_inventory}


def slr_destinations(root,pin,count):
    require(isinstance(pin,str) and cv.HEX.fullmatch(pin)
            and type(count) is int and 1<=count<=MAX_BATCHES,'Invalid OpenSLR schedule destination scope')
    return [root/f'pending-scheduled-{pin}-{i:04d}' for i in range(1,count+1)]


def cohort_path(cfg,i):
    if cfg.get('kind')=='slr83':
        return slr_destinations(cfg['source_root'],cfg['config_sha256'],cfg['max_batches'])[i-1]
    return cfg['output_root']/f'batch-{i:04d}'/'cohort'


def disk_ready(cfg):
    need=RESERVE+BATCH_BYTES
    if cfg.get('kind') in ('librivox','librivox-reader'):
        from . import librivox_acquisition as lv
        from . import librivox_speech_pending as excerpt
        # prepare() conservatively checks the full batch budget again after
        # writing some evidence. Allow room for both retained and next bytes.
        evidence_budget=8*lv.MAX_METADATA
        if cfg.get('kind')=='librivox-reader':
            from . import librivox_reader_acquisition as reader
            from . import librivox_reader_discovery as discovery
            evidence_budget=(2*reader.MAX_PLAN+discovery.MAX_BYTES+
                             reader.MAX_CHECKED_LEADS*lv.MAX_METADATA+4*lv.MAX_METADATA)
        need=RESERVE+2*(cfg['batch_limit']*(lv.MAX_FILE+
            (excerpt.PREFIX_SECONDS+excerpt.SECONDS)*excerpt.RATE*2)+evidence_budget)
    if shutil.disk_usage(cfg['output_root']).free<need:
        return False
    return cfg.get('kind')!='slr83' or shutil.disk_usage(cfg['source_root']).free>=RESERVE+64*1024**2


def check_live_pins(config,cfg):
    """Bounded evidence recheck while a child owns the batch."""
    pins=[(Path(config),cfg['config_sha256'],64*1024),
          (cfg['speech_config'],cfg['speech_config_sha256'],64*1024)]
    root=cfg['source_root']
    binding=cfg.get('source_binding')
    if binding is not None:
        pins.extend([(Path(cfg['acquisition_config']),binding['acquisition_config_sha256'],64*1024),
                     (cfg['acquisition_inventory'],binding['inventory_sha256'],64*1024),
                     ((root if cfg.get('kind') in ('slr83','librivox','librivox-reader') else root.parent)/'acquisition.json',
                      binding['receipt_sha256'],64*1024)])
        if cfg.get('kind')=='slr83':
            pins.extend([(root/'line_index.csv',binding['archive_index_sha256'],4*1024**2),
                         (root/'line_index_all.csv',binding['combined_index_sha256'],4*1024**2)])
        elif cfg.get('kind')=='librivox-reader':
            from . import librivox_reader_acquisition as reader
            from . import librivox_reader_discovery as discovery
            from . import librivox_acquisition as lv
            pins.extend([(root/'plan.json',binding['reader_plan_sha256'],reader.MAX_PLAN),
                         (root/'catalogue.json',binding['catalogue_sha256'],discovery.MAX_BYTES)])
            snapshots=binding['archive_metadata_sha256']
            require(len(snapshots)<=reader.MAX_CHECKED_LEADS,'Reader snapshot budget exceeded')
            pins.extend((root/reader.snapshot_name(item),pin,lv.MAX_METADATA)
                        for item,pin in snapshots.items())
        elif cfg.get('kind')=='librivox':
            from . import librivox_acquisition as lv
            pins.append((root/'discovery.json',binding['discovery_sha256'],lv.MAX_METADATA))
            require(set(binding['metadata_sha256'])==set(lv.WORKS),'LibriVox metadata snapshot inventory differs')
            pins.extend((lv.snapshot_path(root,item),binding['metadata_sha256'][item],lv.MAX_METADATA)
                        for item in lv.WORKS)
        else:
            pins.extend([(root/'README.txt',binding['readme_sha256'],65536),
                         (root/'speaker-info.txt',binding['metadata_sha256'],65536)])
    for path,pin,limit in pins:
        require(local(str(path)).stat().st_size<=limit and file_sha(path)==pin,
                'Schedule or source authorization changed during batch')


def history(cfg,completed,batch_pins,*,pcm_hashes=None):
    """Audit every previous scheduled batch before reserving another."""
    root=cfg['output_root']
    require(type(completed) is int and 0<=completed<=cfg['max_batches'],'Invalid completed count')
    require(isinstance(batch_pins,list) and len(batch_pins)==completed,
            'Incomplete completed batch pins')
    expected={f'batch-{i:04d}' for i in range(1,completed+1)}
    require({p.name for p in root.iterdir()}==expected,'Unexpected or incomplete output inventory')
    slr=cfg.get('kind')=='slr83'
    librivox=cfg.get('kind') in ('librivox','librivox-reader')
    if slr:
        prefix=f'pending-scheduled-{cfg["config_sha256"]}-'
        expected_cohorts={cohort_path(cfg,i).name for i in range(1,completed+1)}
        observed=set()
        for n,p in enumerate(cfg['source_root'].iterdir(),1):
            require(n<=4096,'OpenSLR acquisition directory exceeds scan budget')
            if p.name.startswith(prefix):
                observed.add(p.name)
        require(observed==expected_cohorts,'Unexpected or incomplete scheduled OpenSLR cohorts')
    sources,groups=set(),set()
    for i in range(1,completed+1):
        batch=local(str(root/f'batch-{i:04d}'),directory=True)
        require({p.name for p in batch.iterdir()}==({'plan.json'} if slr else {'plan.json','cohort'}),
                'Unexpected batch artifacts')
        manifest=cv.read_json(local(str(batch/'plan.json')))
        cohort=local(str(cohort_path(cfg,i)),directory=True)
        require(file_sha(batch/'plan.json')==file_sha(cohort/('source-plan.json' if librivox else 'input-manifest.json')),
                'Reserved batch manifest differs')
        receipt=adapter(cfg).audit(cfg['source_root'],cohort,fingerprint=cfg['model_fingerprint'])
        require(receipt['source_count']==cfg['batch_limit'],'Previous batch count differs')
        require(batch_pins[i-1]=={'plan_sha256':file_sha(batch/'plan.json'),
                'results_sha256':receipt['results_sha256']},'Completed batch evidence changed')
        if pcm_hashes is not None:
            batch_pcm=audited_pcm(cohort,receipt)
            require(not pcm_hashes & batch_pcm,'Repeated decoded PCM in scheduled history')
            pcm_hashes.update(batch_pcm)
        for row in manifest['source_rows']:
            source=row['actual_sha256' if librivox else 'source_wav_sha256' if slr else 'source_sha256']
            group=None if librivox else row['publisher_group_sha256' if cfg.get('kind')=='vctk' else 'speaker_group_sha256']
            require(source not in sources and (librivox or slr or group not in groups),
                    'Repeated scheduled source or group')
            sources.add(source)
            if group is not None:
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
        groups.update(collection.vctk_groups() if cfg.get('kind')=='vctk' else indexed_groups)
        pcms.update(indexed_pcm)
    require(completed<cfg['max_batches'],'Scheduled batch limit reached')
    require(disk_ready(cfg),'Insufficient disk reserve')
    if cfg.get('kind') in ('slr83','librivox','librivox-reader'):
        manifest=adapter(cfg).plan(cfg['source_root'],cfg['batch_limit'],exclude=sources)
    elif cfg.get('kind')=='vctk':
        manifest=adapter(cfg).plan(cfg['source_root'],cfg['batch_limit'],exclude=sources,exclude_groups=groups)
    else:
        manifest=cv.plan(cfg['source_root'],cfg['batch_limit'],exclude=sources,
                         exclude_groups=groups,workspace=state.parent)
    if cfg.get('kind')=='slr83':
        binding=cfg['source_binding']
        require(all(manifest[k]==binding[k] for k in ('archive_sha256','archive_index_sha256','combined_index_sha256'))
                and manifest['acquisition_sha256']==binding['receipt_sha256'],'OpenSLR source binding changed')
    elif cfg.get('kind')=='librivox-reader':
        binding=cfg['source_binding']
        require(manifest['acquisition_sha256']==binding['receipt_sha256']
                and manifest['reader_plan_sha256']==binding['reader_plan_sha256'],
                'LibriVox reader source binding changed')
    elif cfg.get('kind')=='librivox':
        binding=cfg['source_binding']
        require(manifest['acquisition_sha256']==binding['receipt_sha256']
                and manifest['discovery_sha256']==binding['discovery_sha256'],
                'LibriVox source binding changed')
    else:
        require(manifest['readme_sha256']==cfg['readme_sha256'] and
                manifest['metadata_sha256']==cfg['metadata_sha256'],'Publisher metadata changed')
    if prior is not None:
        manifest['selection']+=f'; scheduled prior inventory {prior["sha256"]}'
    if collection is not None and cfg.get('kind','common-voice')=='common-voice':
        manifest['selection']+=f'; collection index {cv.row_hash(collection.doc)}'
    batch=cfg['output_root']/f'batch-{completed+1:04d}'
    batch.mkdir(mode=0o700)
    write_jsonl(batch/'plan.json',[manifest])
    cohort=cohort_path(cfg,completed+1)
    result=adapter(cfg).prepare(cfg['source_root'],batch/'plan.json',cohort,
                      fingerprint=cfg['model_fingerprint'],config=cfg['speech_config'],
                      acknowledge=True)
    if cfg.get('kind') in ('vctk','slr83','librivox','librivox-reader'):
        require(file_sha(batch/'plan.json')==file_sha(cohort/('source-plan.json' if cfg.get('kind') in ('librivox','librivox-reader') else 'input-manifest.json')),
                'Prepared publisher manifest differs')
    require(result['source_count']==cfg['batch_limit'] and result['training_eligible'] is False
            and result['formal_qualification'] is False,'Invalid pending batch result')
    collision=bool(pcms & audited_pcm(cohort,result))
    if collection is not None:
        collection.register(cohort_plan(cfg,cohort,result))
    require(not collision,'Exact decoded PCM collision; retain batch for operator inspection')
    if cfg.get('kind') in ('slr83','librivox','librivox-reader'):
        result={**result,'held_seconds':sum(r['frames'] for r in result['rows'] if not r['speech_gate_pass'])/16000}
    return {**{k:result[k] for k in ('source_count','pending_review','held_acoustic',
                                  'pending_seconds','held_seconds','results_sha256')},
            'plan_sha256':file_sha(batch/'plan.json')}


def cohort_plan(cfg,cohort,receipt):
    from .licensed_collection_index import common_voice_plan
    plan=common_voice_plan(cfg['source_root'],cohort,cfg['model_fingerprint'],receipt)
    item=plan['cohorts'][0]
    item['kind']='librivox' if cfg.get('kind')=='librivox-reader' else cfg.get('kind','common-voice')
    if item['kind'] in ('slr83','librivox','librivox-reader'):
        item.pop('source_root')
        if item['kind']=='slr83':
            item['combined_index']=str(cfg['source_root']/'line_index_all.csv')
    return plan


def queue_reservation(state,config,pin,queue):
    if queue is None:
        return state/FILENAME
    from .licensed_speech_queue import authorize
    return authorize(state,*queue,config,pin)


def run_child(config,state,pin,completed,destination,*queue_args):
    from .daemon import Lease
    state=local(str(state),directory=True)
    require(len(queue_args) in (0,3),'Invalid queue child arguments')
    queue=tuple(queue_args) or None
    dest=Path(destination)
    require(dest.name=='result.json' and not dest.exists() and not dest.is_symlink()
            and dest.parent.parent==state and dest.parent.name.startswith('.licensed-speech-')
            and local(str(dest.parent),directory=True)==dest.parent,'Invalid private result location')
    with Lease(state/'worker.lock'):
        cfg=load(config,state)
        require(cfg['config_sha256']==pin,'Schedule changed before execution')
        reservation_path=queue_reservation(state,config,pin,queue)
        require(not reservation_path.is_symlink() and not reservation_path.is_junction(),
                'Invalid reservation path')
        reservation=cv.read_json(reservation_path,64*1024)
        require(reservation['schema']==STATUS and reservation['status']=='running'
                and reservation['config_sha256']==pin
                and reservation['completed_batches']==int(completed)
                and reservation['training_authorized'] is False
                and reservation.get('source_binding')==cfg.get('source_binding'),'Missing batch reservation')
        from .licensed_collection_index import locked
        with locked(state) as collection:
            # Adopt completed pre-index batches only after their original audit.
            history(cfg,int(completed),reservation['batch_pins'])
            for i,entry in enumerate(reservation['batch_pins'],1):
                cohort=cohort_path(cfg,i)
                collection.register(cohort_plan(cfg,cohort,entry))
            result=run_batch(cfg,int(completed),state,reservation['batch_pins'],collection=collection)
        latest=load(config,state)
        require(latest['config_sha256']==pin and latest['source_binding']==cfg['source_binding'],
                'Schedule or acquired source changed during execution')
        queue_reservation(state,config,pin,queue)
        write_jsonl(dest,[result])


def validate_counts(result,limit,*,kind='common-voice'):
    fields={'source_count','pending_review','held_acoustic','pending_seconds',
            'held_seconds','results_sha256','plan_sha256'}
    require(isinstance(result,dict) and set(result)==fields,'Invalid scheduled result fields')
    require(all(type(result[k]) is int and 0<=result[k]<=limit
                for k in ('source_count','pending_review','held_acoustic')) and
            result['source_count']==limit and result['pending_review']+result['held_acoustic']==limit,
            'Incomplete scheduled counts')
    lower,upper=(8,8) if kind in ('librivox','librivox-reader') else ((3-1/16000,10+1/16000) if kind in ('vctk','slr83') else (5.8,10.2))
    for count,seconds in (('pending_review','pending_seconds'),('held_acoustic','held_seconds')):
        value=result[seconds]
        require(type(value) in (int,float) and math.isfinite(value)
                and lower*result[count]-1e-6<=value<=upper*result[count]+1e-6,
                'Invalid scheduled duration')
    require(all(isinstance(result[k],str) and cv.HEX.fullmatch(result[k])
                for k in ('results_sha256','plan_sha256')),'Invalid scheduled result pins')
    return result


def committed_epoch(status):
    """Stable chronology of the last committed batch, not the current attempt.

    Older running/blocked receipts did not retain a completion timestamp.
    Their attempt start is only a conservative legacy ordering proxy.
    """
    value=status.get('last_completed_epoch')
    if value is None:
        value=status.get('finished_epoch' if status['status'] in ('waiting','complete')
                         else 'started_epoch')
    require(type(value) in (int,float) and math.isfinite(value) and 0<=value<10**11,
            'Invalid committed preparation time')
    return value


class LicensedSpeechSchedule:
    def __init__(self,state,*,config,queue=None):
        self.state=Path(state).resolve()
        self.config=str(config)
        self.queue=queue
        self.path=self.state/FILENAME
        if queue is not None:
            from .licensed_speech_queue import status_path
            require(len(queue)==3,'Invalid queue context')
            self.path=status_path(self.state,queue[1],queue[2])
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
                and old.get('source_binding')==cfg.get('source_binding')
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
            require(queue_reservation(self.state,self.config,cfg['config_sha256'],self.queue)==self.path,
                    'Queue reservation differs')
            completed,due,batch_pins=self.prior(cfg,time.time())
            if completed and cfg['kind']=='librivox-reader':
                # Recover previously committed evidence before reserving more work.
                from .librivox_scheduled_acoustic_feedback import record_schedule
                record_schedule(self.state,self.config,cfg['config_sha256'],self.queue)
            if not due or stopping():
                return False
            if not disk_ready(cfg):
                return False
            report=dict(schema=STATUS,config_sha256=cfg['config_sha256'],status='running',
                        completed_batches=completed,batch_pins=batch_pins,started_epoch=time.time(),training_authorized=False)
            if cfg.get('source_binding') is not None:
                report['source_binding']=cfg['source_binding']
            if completed:
                report['last_completed_epoch']=committed_epoch(cv.read_json(self.path,64*1024))
            self.save(report)
        except AwaitingAcquisition:
            return False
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
            counts=validate_counts(counts,cfg['batch_limit'],kind=cfg.get('kind','common-voice'))
            latest=load(self.config,self.state)
            require(latest['config_sha256']==cfg['config_sha256'] and latest['source_binding']==cfg['source_binding'],
                    'Schedule or acquired source changed before completion')
            queue_reservation(self.state,self.config,cfg['config_sha256'],self.queue)
            pin={k:counts[k] for k in ('plan_sha256','results_sha256')}
            report.update(status='complete' if completed+1==cfg['max_batches'] else 'waiting',
                          completed_batches=completed+1,batch_pins=[*batch_pins,pin],counts=counts,
                          next_due_epoch=time.time()+cfg['interval_seconds'],
                          last_completed_epoch=time.time())
        except Exception as exc:
            report.update(status='blocked',reason=type(exc).__name__)
        report.update(finished_epoch=time.time(),elapsed_seconds=round(time.monotonic()-start,2))
        try:
            self.save(report)
        except Exception:
            print('gobshite: licensed speech status write failed; reservation retained',
                  file=sys.stderr,flush=True)
        else:
            if cfg['kind']=='librivox-reader' and report['completed_batches']>0:
                try:
                    from .librivox_scheduled_acoustic_feedback import record_schedule
                    record_schedule(self.state,self.config,cfg['config_sha256'],self.queue)
                except Exception as exc:
                    print(f'gobshite: committed reader archive deferred ({type(exc).__name__})',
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
                self.config,str(self.state),cfg['config_sha256'],str(completed),str(dest),*(self.queue or ())],
                env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            start=time.monotonic()
            try:
                while True:
                    if stopping():
                        raise InterruptedError('Daemon stopping')
                    check_live_pins(self.config,cfg)
                    if self.queue is not None:
                        from .licensed_speech_queue import pinned
                        pinned(self.queue[0],self.queue[1])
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
    if len(sys.argv) not in (6,9):
        raise SystemExit(2)
    try:
        run_child(*sys.argv[1:])
    except Exception:
        raise SystemExit(1)
