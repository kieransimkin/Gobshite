"""Host-opt-in radio ASR batches on the ordinary, single daemon worker.

The host config pins permissioned plan bytes and model identity. No public API
operation, no implicit downloads, no automatic retry after uncertain execution.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from .dataset import write_jsonl
from .geezer_media import file_hash
from .radio_acoustic import read_json
from .radio_transcription import transcribe

ENV = 'GOBSHITE_RADIO_ASR_SCHEDULE'
INVENTORY = 'gobshite.radio-asr-schedule.v1'
STATUS = 'gobshite.radio-asr-schedule-status.v1'
FILENAME = 'radio-asr-schedule.json'
HEX = re.compile(r'[0-9a-f]{64}')
COUNTS = ('existing', 'transcribed', 'failed', 'remaining')


def local(value, *, directory=False):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError('Use explicit absolute local scheduler paths')
    p = Path(value)
    if p.is_symlink() or p.is_junction() or not (p.is_dir() if directory else p.is_file()):
        raise ValueError('Use existing regular scheduler paths, not links')
    return p.resolve(strict=True)


def overlap(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def load(config, state):
    config = local(str(config))
    state = local(str(state), directory=True)
    before = file_hash(config)
    obj = read_json(config, limit=64*1024)
    fields = {'schema', 'root', 'plan', 'receipts', 'plan_sha256', 'model_fingerprint',
              'interval_seconds', 'batch_limit', 'timeout_seconds', 'min_free_bytes'}
    if set(obj) not in (fields, fields|{'authorization'}) or obj['schema'] != INVENTORY:
        raise ValueError('Invalid radio ASR schedule inventory')
    for k, lo, hi in (('interval_seconds', 900, 86400), ('batch_limit', 1, 5),
                      ('timeout_seconds', 60, 3600), ('min_free_bytes', 256*1024**2, 1024**4)):
        if type(obj[k]) is not int or not lo <= obj[k] <= hi:
            raise ValueError('Invalid radio ASR resource or cadence limit')
    for k in ('plan_sha256', 'model_fingerprint'):
        if not isinstance(obj[k], str) or not HEX.fullmatch(obj[k]):
            raise ValueError('Expected pinned plan and model digests')
    root = local(obj['root'], directory=True)
    plan = local(obj['plan'])
    receipts = local(obj['receipts'], directory=True)
    if file_hash(plan) != obj['plan_sha256']:
        raise ValueError('Scheduled plan changed')
    p = read_json(plan, limit=4*1024*1024)
    if not isinstance(p.get('model'), dict) or p.get('device') not in ('cpu','cuda'):
        raise ValueError('Invalid scheduled ASR model or device')
    model = local(p['model'].get('path'), directory=True)
    protected = (config, root, plan, receipts, model)
    if any(overlap(state, other) for other in protected) or any(
            overlap(receipts, other) for other in (config, root, plan, model)):
        raise ValueError('Keep daemon state and ASR receipt output separate from inputs')
    if 'authorization' in obj:
        from .radio_asr_queue import validate_authorization
        validate_authorization(obj['authorization'], root, plan, obj['plan_sha256'],
                               protected_writers=(state, receipts, config))
    if file_hash(config) != before or file_hash(plan) != obj['plan_sha256']:
        raise ValueError('Schedule inputs changed while reading')
    return {**obj, 'root':root, 'plan':plan, 'receipts':receipts,
            'device':p['device'], 'config_sha256':before}


def counts_only(result, limit):
    if result.get('training_cases_created') != 0 or not isinstance(result.get('counts'), dict):
        raise ValueError('Invalid scheduled transcription result')
    raw = result['counts']
    if set(raw) - set(COUNTS):
        raise ValueError('Unexpected transcription count')
    counts = {k:raw.get(k,0) for k in COUNTS}
    if (any(type(v) is not int or v < 0 for v in counts.values())
            or counts['failed']+counts['transcribed'] > limit or not 1 <= sum(counts.values()) <= 500):
        raise ValueError('Invalid scheduled transcription counts')
    return counts


def resources(directory, pid=None, *, device="cpu"):
    """Actual disk space and optional CPU/RAM/NVIDIA telemetry."""
    result = {'disk_free_bytes':shutil.disk_usage(directory).free,
              'host_cpu_percent':None, 'host_available_ram_bytes':None,
              'worker_rss_bytes':None, 'worker_cpu_seconds':None, 'nvidia_gpus':None}
    try:
        import psutil
        result['host_cpu_percent'] = psutil.cpu_percent(interval=None)
        result['host_available_ram_bytes'] = psutil.virtual_memory().available
        if pid is not None:
            proc = psutil.Process(pid)
            result['worker_rss_bytes'] = proc.memory_info().rss
            cpu = proc.cpu_times()
            result['worker_cpu_seconds'] = round(cpu.user+cpu.system,2)
    except (ImportError, OSError):
        pass
    except Exception:
        # Optional telemetry cannot change job success (process may have exited).
        pass
    if device == 'cuda' and shutil.which('nvidia-smi'):
        try:
            probe = subprocess.run(['nvidia-smi','--query-gpu=index,memory.used,memory.total,utilization.gpu',
                                    '--format=csv,noheader,nounits'],capture_output=True,text=True,
                                   timeout=3,check=True)
            rows = []
            for line in probe.stdout.splitlines():
                index, used, total, utilization = map(int,line.split(','))
                if not (0 <= index < 128 and 0 <= used <= total and 0 <= utilization <= 100):
                    raise ValueError('Invalid GPU telemetry')
                rows.append({'index':index,'used_mib':used,'total_mib':total,'utilization_percent':utilization})
            if len(rows)<=128:
                result['nvidia_gpus']=rows
        except (OSError,ValueError,subprocess.SubprocessError):
            pass
    return result


def run_child(config, state, digest, result_path):
    """Private subprocess entry; worker lease is held for all model work."""
    from .daemon import Lease
    state = local(str(state), directory=True)
    result_path = Path(result_path)
    # Parent creates a private, owned per-batch directory. Never write elsewhere.
    if (not result_path.is_absolute() or result_path.exists() or result_path.is_symlink()
            or result_path.name != 'result.json' or result_path.parent.parent != state
            or not result_path.parent.name.startswith('.radio-asr-batch-')
            or local(str(result_path.parent),directory=True) != result_path.parent):
        raise ValueError('Invalid private scheduler result location')
    with Lease(state/'worker.lock'):
        cfg = load(config,state)
        if cfg['config_sha256'] != digest:
            raise ValueError('Schedule changed before execution')
        if shutil.disk_usage(cfg['receipts']).free < cfg['min_free_bytes']:
            raise RuntimeError('Insufficient free disk space')
        from importlib.metadata import version
        release = version('danceflow-stemlab')
        if not re.fullmatch(r'1\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)',release) or tuple(map(int,release.split('.'))) < (1,18,2):
            raise RuntimeError('Require released StemLab 1.18.2 or newer within major version 1')
        result = transcribe(cfg['root'],cfg['plan'],cfg['receipts'],limit=cfg['batch_limit'],
                            expected_plan_hash=cfg['plan_sha256'],
                            expected_model_fingerprint=cfg['model_fingerprint'],
                            min_free_bytes=cfg['min_free_bytes'])
        write_jsonl(result_path,[{'counts':counts_only(result,cfg['batch_limit'])}])


class RadioASRSchedule:
    """Run at most one small batch at idle-worker boundaries; persist before launch."""
    def __init__(self, state, *, config, plan_id=None):
        self.state = Path(state).resolve()
        self.config = config
        if plan_id is not None and not HEX.fullmatch(plan_id):
            raise ValueError('Invalid queue plan identity')
        self.path = self.state/(FILENAME if plan_id is None else f"radio-asr-{plan_id}.json")
        self.next_check = 0.

    def save(self, report):
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Scheduler status must not be a link')
        exists = self.path.exists()
        if exists and (not self.path.is_file() or read_json(self.path,limit=64*1024).get('schema') != STATUS):
            raise ValueError('Refusing to replace unrelated scheduler state')
        write_jsonl(self.path,[report],overwrite=exists)

    def prior(self, cfg, now):
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Invalid scheduler status location')
        if not self.path.exists():
            return None
        old = read_json(self.path,limit=64*1024)
        if (old.get('schema') != STATUS or old.get('config_sha256') != cfg['config_sha256']
                or old.get('status') not in ('running','waiting','complete','blocked')):
            raise ValueError('Schedule/state changed; inspect and archive status while daemon is stopped')
        if old['status'] in ('running','blocked','complete'):
            # A crash, failure or completion is never automatically replayed.
            return old['status']
        due = old.get('next_due_epoch')
        if type(due) not in (int,float) or not 0 <= due < 10**11:
            raise ValueError('Invalid persisted scheduler deadline')
        return 'waiting' if due > now else None

    def tick(self, release_model):
        """Called only by the ordinary job worker, never concurrently with jobs."""
        if time.monotonic() < self.next_check:
            return False
        self.next_check = time.monotonic()+60
        try:
            cfg = load(self.config,self.state)
            prior = self.prior(cfg,time.time())
            if prior is not None:
                if prior in ('running','blocked'):
                    print(f'gobshite: radio ASR schedule {prior}; operator recovery required',file=sys.stderr,flush=True)
                return False
            # Check space before unloading a useful resident model or reserving work.
            metrics = resources(cfg['receipts'],device=cfg['device'])
            if metrics['disk_free_bytes'] < cfg['min_free_bytes']:
                print('gobshite: radio ASR deferred: insufficient disk space',file=sys.stderr,flush=True)
                return False
            report = {'schema':STATUS,'config_sha256':cfg['config_sha256'],
                      'plan_sha256':cfg['plan_sha256'],'model_fingerprint':cfg['model_fingerprint'],
                      'status':'running','device':cfg['device'],'started_epoch':time.time(),
                      'resources':metrics,'training_authorized':False}
            self.save(report)  # reserve before unloading/launching
        except Exception as exc:
            print(f'gobshite: radio ASR schedule blocked ({type(exc).__name__})',file=sys.stderr,flush=True)
            return False
        start = time.monotonic()
        try:
            print(f"gobshite: scheduled radio ASR: up to {cfg['batch_limit']} clips on {cfg['device']}; unloading resident model",file=sys.stderr,flush=True)
            release_model()
            counts = self.execute(cfg,report,start)
            report['counts'] = counts
            report['status'] = ('blocked' if counts['failed'] else
                                'waiting' if counts['remaining'] else 'complete')
            if counts['failed']:
                report['reason'] = 'clip-failed'
            elif counts['remaining']:
                report['next_due_epoch'] = time.time()+cfg['interval_seconds']
        except Exception as exc:
            report['status']='blocked'
            report['reason']=type(exc).__name__
        report['finished_epoch']=time.time()
        report['elapsed_seconds']=round(time.monotonic()-start,2)
        try:
            self.save(report)
        except Exception as exc:
            # Running reservation survives and will stop the next poll.
            print(f'gobshite: radio ASR status write failed ({type(exc).__name__})',file=sys.stderr,flush=True)
        print(f"gobshite: scheduled radio ASR {report['status']} ({report['elapsed_seconds']:.1f}s elapsed)",file=sys.stderr,flush=True)
        return True

    def execute(self,cfg,report,start):
        env = dict(os.environ)
        env.pop('GOBSHITE_API_TOKEN',None)
        env['PYTHONPATH'] = os.pathsep.join([str(Path(__file__).resolve().parents[1]),
            *[str(Path(p).resolve()) for p in env.get('PYTHONPATH','').split(os.pathsep) if p]])
        env['PYTHONSAFEPATH']='1'
        env['HF_HUB_OFFLINE']='1'
        env['TRANSFORMERS_OFFLINE']='1'
        with tempfile.TemporaryDirectory(prefix='.radio-asr-batch-',dir=self.state) as tmp:
            dest = Path(tmp)/'result.json'
            argv = [sys.executable,'-P','-u','-m','gobshite.radio_asr_schedule',str(self.config),
                    str(self.state),cfg['config_sha256'],str(dest)]
            # Native ASR output may contain private speech; retain only counts.
            child = subprocess.Popen(argv,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            deadline = time.monotonic()+cfg['timeout_seconds']
            try:
                while True:
                    left=deadline-time.monotonic()
                    if left <= 0:
                        raise TimeoutError('Scheduled ASR batch exceeded deadline')
                    try:
                        code=child.wait(timeout=min(10,left))
                        break
                    except subprocess.TimeoutExpired:
                        report['resources']=resources(cfg['receipts'],child.pid,device=cfg['device'])
                        report['elapsed_seconds']=round(time.monotonic()-start,2)
                        self.save(report)
                        print(f"gobshite: scheduled radio ASR running ({report['elapsed_seconds']:.1f}s elapsed; free disk {report['resources']['disk_free_bytes']} bytes)",file=sys.stderr,flush=True)
                if code != 0:
                    raise RuntimeError('Scheduled ASR subprocess failed')
                obj=read_json(local(str(dest)),limit=4096)
                if set(obj) != {'counts'}:
                    raise ValueError('Invalid scheduler child result')
                return counts_only({'counts':obj['counts'],'training_cases_created':0},cfg['batch_limit'])
            finally:
                if child.poll() is None:
                    # Only the Popen-owned process, never a guessed or persisted PID.
                    child.kill()
                    child.wait()


if __name__ == '__main__':
    if len(sys.argv) != 5:
        raise SystemExit(2)
    try:
        run_child(*sys.argv[1:])
    except Exception:
        raise SystemExit(1)
