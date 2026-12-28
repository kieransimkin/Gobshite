"""Host-only multi-plan ASR queue. Reuse the single worker and its child lease."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import sys
import time

from . import radio_asr_schedule as ras
from . import radio_plan_builder as builder
from .dataset import write_jsonl
from .geezer_media import file_hash
from .radio_acoustic import read_json
from .radio_transcription import load_plan

ENV = 'GOBSHITE_RADIO_ASR_QUEUE'
SCHEMA = 'gobshite.radio-asr-queue.v1'
STATUS = 'gobshite.radio-asr-queue-status.v1'
FILENAME = 'radio-asr-queue.json'


def validate_authorization(auth, root, plan, plan_hash, *, protected_writers=()):
    """Check today's exact grant and held-out set, not just historical plan text."""
    if not isinstance(auth, dict) or set(auth) != {'permissions','heldout'}:
        raise ValueError('Invalid queue authorization')
    inv = ras.local(auth['permissions'])
    if not isinstance(auth['heldout'], list) or not 1 <= len(auth['heldout']) <= 100:
        raise ValueError('Explicit held-out plans required')
    policy, model, exact, scopes, bindings = builder.permissions(inv)
    excluded = set()
    for raw in auth['heldout']:
        path = ras.local(raw)
        audio, h = builder.known_audio(path)
        excluded.update(audio)
        bindings.append((path,h))
    if any(ras.overlap(dest,p) for dest in protected_writers for p,_ in bindings):
        raise ValueError('Keep queue output separate from permission inputs')
    cfg, rows = load_plan(plan, root)
    if any(cfg[k] != policy[k] for k in ('model','device','vad_mode')):
        raise PermissionError('Current policy does not authorize this model configuration')
    for row, recorded in rows:
        if row['audio_sha256'] in excluded:
            raise PermissionError('Queued audio overlaps current held-out set')
        proof = builder.permission_for(root,row,exact,scopes)
        match = re.fullmatch(r'Permission inventory SHA-256 [0-9a-f]{64}; (.+)',recorded,re.S)
        if proof is None or match is None or match.group(1) != proof:
            raise PermissionError('Queued clip permission removed or changed')
    if file_hash(plan) != plan_hash or any(file_hash(p) != h for p,h in bindings):
        raise ValueError('Queue authorization changed during validation')
    return model


def inventory(config,state):
    path = ras.local(str(config))
    before = file_hash(path)
    obj = read_json(path,limit=256*1024)
    fields = {'schema','root','spool','receipts','permissions','heldout','model_fingerprint',
              'interval_seconds','batch_limit','timeout_seconds','min_free_bytes'}
    if set(obj) != fields or obj['schema'] != SCHEMA:
        raise ValueError('Invalid radio ASR queue inventory')
    for k,lo,hi in (('interval_seconds',900,86400),('batch_limit',1,5),
                    ('timeout_seconds',60,3600),('min_free_bytes',256*1024**2,1024**4)):
        if type(obj[k]) is not int or not lo <= obj[k] <= hi:
            raise ValueError('Invalid queue resource or cadence limit')
    builder.digest(obj['model_fingerprint'])
    root,spool,receipts = (ras.local(obj[k],directory=True) for k in ('root','spool','receipts'))
    inv = ras.local(obj['permissions'])
    if not isinstance(obj['heldout'],list) or not 1 <= len(obj['heldout']) <= 100:
        raise ValueError('Explicit held-out plans required')
    heldout = [ras.local(p) for p in obj['heldout']]
    _,model,_,_,bindings = builder.permissions(inv)
    protected = [path,root,model,*heldout,*(p for p,_ in bindings)]
    for dest in (state,spool,receipts):
        if any(ras.overlap(dest,p) for p in protected):
            raise ValueError('Keep queue state, spool and receipts separate from inputs')
    if any(ras.overlap(a,b) for a,b in ((state,spool),(state,receipts),(spool,receipts))):
        raise ValueError('Keep queue state, spool and receipts separate')
    if file_hash(path) != before:
        raise ValueError('Queue inventory changed while reading')
    return obj,root,spool,receipts,inv,heldout


class RadioASRQueue:
    """Discover immutable staged plans; per-plan durable reservations and status."""
    def __init__(self,state,*,config):
        self.state = Path(state).resolve()
        self.config = config
        self.path = self.state/FILENAME
        self.next_check = 0.

    def save(self,report):
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Queue status cannot be a link')
        exists = self.path.exists()
        if exists and (not self.path.is_file() or read_json(self.path,limit=2*1024*1024).get('schema') != STATUS):
            raise ValueError('Refusing to overwrite unrelated queue status')
        write_jsonl(self.path,[report],overwrite=exists)

    def scan(self):
        obj,root,spool,receipts,inv,heldout = inventory(self.config,self.state)
        plans = []
        seen_audio = set()
        for index,p in enumerate(spool.iterdir(),1):
            if index > builder.MAX_ENTRIES:
                raise ValueError('Queue spool exceeds entry limit')
            if not p.name.startswith('plan-'):
                continue
            match = builder.PLAN_NAME.fullmatch(p.name)
            if not match:
                raise ValueError('Unrecognized queued plan filename')
            p = ras.local(str(p))
            audio,h = builder.known_audio(p)
            if h != match.group(1) or seen_audio.intersection(audio):
                raise ValueError('Changed or overlapping queued plan')
            seen_audio.update(audio)
            # Derived config files are private, deterministic, and never edited.
            cfg = {k:obj[k] for k in ('model_fingerprint','interval_seconds','batch_limit','timeout_seconds','min_free_bytes')}
            cfg.update(schema=ras.INVENTORY,root=str(root),plan=str(p),receipts=str(receipts),plan_sha256=h,
                       authorization={'permissions':str(inv),'heldout':[str(x) for x in heldout]})
            config = spool/f'schedule-{h}.json'
            if config.is_symlink() or config.is_junction():
                raise ValueError('Derived schedule cannot be a link')
            if config.exists():
                if read_json(ras.local(str(config)),limit=64*1024) != cfg:
                    raise ValueError('Derived schedule differs; inspect queue configuration')
            else:
                write_jsonl(config,[cfg])
            job = ras.RadioASRSchedule(self.state,config=config,plan_id=h)
            plans.append((h,job,len(audio)))
            if len(plans)>builder.MAX_HISTORY:
                raise ValueError('Queue exceeds plan history limit')
        return sorted(plans,key=lambda p:p[0])

    @staticmethod
    def state_of(job):
        if job.path.is_symlink() or job.path.is_junction():
            raise ValueError('Invalid per-plan state path')
        if not job.path.exists():
            return 'pending',0
        old = read_json(job.path,limit=64*1024)
        if old.get('schema') != ras.STATUS or old.get('config_sha256') != file_hash(job.config):
            raise ValueError('Per-plan state no longer matches configuration')
        status = old.get('status')
        if status not in ('running','blocked','waiting','complete'):
            raise ValueError('Invalid per-plan state')
        due = old.get('next_due_epoch',0) if status == 'waiting' else 0
        if type(due) not in (int,float) or not 0 <= due < 10**11:
            raise ValueError('Invalid per-plan deadline')
        return status,due

    def tick(self,release_model):
        if time.monotonic() < self.next_check:
            return False
        self.next_check = time.monotonic()+60
        report = {'schema':STATUS,'updated_epoch':time.time(),'plans':[],
                  'active_plan':None,'training_authorized':False}
        try:
            from .radio_transcript_review import cli_progress
            with cli_progress() as progress:
                progress('Scanning radio ASR plan spool and durable states')
                plans = self.scan()
            candidates = []
            for h,job,count in plans:
                status,due = self.state_of(job)
                report['plans'].append({'plan_sha256':h,'status':status,'clips':count})
                if status == 'pending' or status == 'waiting' and due <= time.time():
                    candidates.append((due,h,job))
            report['counts'] = dict(Counter(p['status'] for p in report['plans']))
            self.save(report)
            if not candidates:
                return False
            # Oldest due batch first, deterministic tie break; one per idle tick.
            _,h,job = min(candidates,key=lambda p:(p[0],p[1]))
            report['active_plan'] = h
            self.save(report)
            print('gobshite: validating scheduled radio plan permissions and held-out audio',file=sys.stderr,flush=True)
            # Validate before attempting the existing scheduler, so a revoked plan
            # cannot repeatedly block other plans without a durable state record.
            try:
                with cli_progress() as progress:
                    progress('Checking current permission, source and held-out bindings')
                    ras.load(job.config,self.state)
            except Exception as exc:
                job.save({'schema':ras.STATUS,'config_sha256':file_hash(job.config),'plan_sha256':h,
                          'status':'blocked','reason':type(exc).__name__,'training_authorized':False})
                ran = False
            else:
                ran = job.tick(release_model)
            status,_ = self.state_of(job)
            for row in report['plans']:
                if row['plan_sha256']==h:
                    row['status']=status
            report['counts'] = dict(Counter(p['status'] for p in report['plans']))
            report['active_plan'] = None
            report['updated_epoch'] = time.time()
            self.save(report)
            return ran
        except Exception as exc:
            print(f'gobshite: radio ASR queue blocked ({type(exc).__name__})',file=sys.stderr,flush=True)
            return False
