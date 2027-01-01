"""Persistent local API and single-worker job service, using only the stdlib."""
from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import gc
import hashlib
import hmac
import ipaddress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import socketserver
import sqlite3
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from . import __version__
from .daemon_ops import (CLI_OPERATIONS, NATIVE_OPERATIONS, OPERATIONS, check_teacher_paths,
                         cli_args, describe, native_params, policy, workspace_path)
from .workbench import ModelSettings, Session, queue_for_review

MAX_BODY = 2 * 1024 * 1024
MAX_UPLOAD = 16 * 1024 * 1024
MAX_RESULT = 4 * 1024 * 1024
MAX_LOG_CHUNK = 256 * 1024
MAX_QUEUED = 1000
TERMINAL = {'succeeded', 'completed_with_issues', 'failed', 'cancelled', 'interrupted'}
RESOURCE_OPERATIONS = {'rewrite-cli', 'generate', 'batch-run', 'train', 'train-dpo', 'benchmark-run',
                       'qualify', 'export-adapter', 'rewrite-batch', 'seed-train', 'seed-reload'}


def now():
    return datetime.now(timezone.utc).isoformat()


def default_workspace():
    if os.environ.get('GOBSHITE_WORKSPACE'):
        return Path(os.environ['GOBSHITE_WORKSPACE'])
    if os.name == 'nt':
        return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'Gobshite' / 'workspace'
    return Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'gobshite' / 'workspace'


def valid_token(token):
    if not isinstance(token, str) or not 32 <= len(token) <= 256 or not token.isascii() or any(not 33 <= ord(c) <= 126 for c in token):
        raise ValueError('Set GOBSHITE_API_TOKEN to a random ASCII secret of at least 32 characters')
    return token


def valid_port(port):
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError('Invalid port')
    return port


PRIVATE_V4 = tuple(ipaddress.IPv4Network(s) for s in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))


def lan_config(address=None, subnet=None):
    """Explicit RFC1918 interface and peer subnet; no wildcard or DNS."""
    if address is None:
        if subnet is not None:
            raise ValueError('LAN subnet requires a LAN address')
        return None, None
    if not isinstance(address, str) or (subnet is not None and not isinstance(subnet,str)):
        raise ValueError('Expected literal private IPv4 interface address')
    ip = ipaddress.IPv4Address(address)
    net = ipaddress.IPv4Network(subnet if subnet is not None else f'{ip}/24', strict=subnet is not None)
    if not any(net.subnet_of(private) for private in PRIVATE_V4) or ip not in net or ip in (net.network_address, net.broadcast_address):
        raise ValueError('LAN interface must be a usable address inside an RFC1918 subnet')
    return str(ip), str(net)


def workspace_identity(root):
    # The same directory may have different path spellings (notably /var vs
    # /private/var and decomposed Unicode on macOS). Use filesystem identity.
    root = Path(root).resolve()
    stat = root.stat()
    identity = f'{stat.st_dev}:{stat.st_ino}' if stat.st_ino else os.path.normcase(str(root))
    return hashlib.sha256(identity.encode('utf-8')).hexdigest()


def initialise_workspace(root):
    root = Path(root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    state = root / '.gobshite'
    if state.is_symlink() or state.is_junction():
        raise ValueError('Private service state must not be a link')
    state.mkdir(exist_ok=True, mode=0o700)
    return root, state


class Lease:
    """An OS-held advisory lock, not a stale PID file. Never delete lock files."""
    def __init__(self, path):
        self.stream = Path(path).open('a+b')
        try:
            self.stream.seek(0, 2)
            if self.stream.tell() == 0:
                self.stream.write(b'\0'); self.stream.flush()
            self.stream.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            raise RuntimeError('Workspace already has an active daemon or surviving worker') from None

    def close(self):
        if not self.stream.closed:
            # OS releases the lock on close, including after abrupt termination.
            self.stream.close()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def dump(path, value):
    # Private job directory; no user-facing file is overwritten here.
    temp = path.with_suffix('.tmp')
    with temp.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False)
        stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
    os.replace(temp, path)


class Conflict(RuntimeError):
    pass


class JobService:
    def __init__(self, workspace, settings, *, session=None, allow_hosted=False, allow_download=False, progress=None):
        progress = progress or (lambda _: None)
        progress("Opening workspace and acquiring daemon lease")
        self.root, self.state = initialise_workspace(workspace)
        self.lease = Lease(self.state / 'daemon.lock')
        try:
            # A subprocess may have survived an abrupt parent termination. Do not
            # start another resource-intensive job while it holds its own lease.
            with Lease(self.state / 'worker.lock'):
                pass
            progress("Initializing contributor registry and intake")
            from .geezers import Registry
            self.geezers = Registry(self.state / 'geezers.sqlite')
            from .geezer_intake import Intake
            self.intake = Intake(self.geezers, self.root)
            from .geezer_media import MediaStore
            self.media = MediaStore(self.intake)
            from .geezer_pairs import PairProposals
            self.pair_proposals = PairProposals(self.geezers)
            self.db_path = self.state / 'jobs.sqlite'
            self.job_root = self.state / 'jobs'; self.job_root.mkdir(exist_ok=True, mode=0o700)
            self.settings = settings
            self.session = session or Session()
            self.allow_hosted, self.allow_download = allow_hosted, allow_download
            self.lan_address = self.lan_subnet = None
            self.gate = threading.RLock()
            self.changed = threading.Condition(self.gate)
            self.stopping = False
            self.worker = None
            self.acquisition_worker = None
            self.acquisition_stop = threading.Event()
            progress("Opening persistent job database")
            with closing(self.connect()) as db, db:
                db.execute('''CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, operation TEXT NOT NULL, parameters TEXT NOT NULL,
                    request_hash TEXT NOT NULL, idem TEXT UNIQUE, status TEXT NOT NULL,
                    created TEXT NOT NULL, started TEXT, finished TEXT, exit_code INTEGER,
                    error TEXT, result_kind TEXT
                )''')
                db.execute("UPDATE jobs SET status='interrupted',finished=?,error='daemon interrupted; never automatically replayed' WHERE status='running'", (now(),))
            progress("Initializing collection and review workers")
            from .audio_clips import ClipLibrary
            self.clips = ClipLibrary(self.geezers, self.root)
            from .regional_pipeline import RegionalPipeline
            self.regional = RegionalPipeline(self)
            from .radio_review_queue import RadioReviewQueue, ENV
            self.radio_reviews = RadioReviewQueue(self.state, config=os.environ.get(ENV) or None)
            from .radio_discovery import RadioDiscovery, ENV as DISCOVERY_ENV
            self.radio_discovery = RadioDiscovery(self.state, config=os.environ.get(DISCOVERY_ENV) or None)
            self.radio_asr = None
            asr_config = os.environ.get('GOBSHITE_RADIO_ASR_SCHEDULE')
            queue_config = os.environ.get('GOBSHITE_RADIO_ASR_QUEUE')
            pipeline_config = os.environ.get('GOBSHITE_RADIO_PIPELINE')
            if asr_config and queue_config:
                raise ValueError('Choose either the single-plan radio ASR schedule or multi-plan queue')
            if pipeline_config and not queue_config:
                raise ValueError('Automatic radio pipeline requires the multi-plan ASR queue')
            if queue_config:
                from .radio_asr_queue import RadioASRQueue
                self.radio_asr = RadioASRQueue(self.state, config=queue_config)
                if pipeline_config:
                    from .radio_pipeline import RadioPipeline
                    self.radio_asr = RadioPipeline(self.state, config=pipeline_config,
                                                   asr=self.radio_asr)
            elif asr_config:
                from .radio_asr_schedule import RadioASRSchedule
                self.radio_asr = RadioASRSchedule(self.state, config=asr_config)
            self.synthesis_schedule = None
            synthesis_config = os.environ.get('GOBSHITE_SYNTHESIS_SCHEDULE')
            collection_config = os.environ.get('GOBSHITE_SYNTHESIS_COLLECTION_PLAN')
            if synthesis_config and collection_config:
                raise ValueError('Choose either a single-source synthesis schedule or a collection plan')
            if collection_config:
                from .synthesis_collection_plan import CollectionPlan
                self.synthesis_schedule = CollectionPlan(self.state, config=collection_config)
            elif synthesis_config:
                from .synthesis_schedule import SynthesisSchedule
                self.synthesis_schedule = SynthesisSchedule(self.state, config=synthesis_config)
            self.licensed_speech_schedule = None
            licensed_config = os.environ.get('GOBSHITE_LICENSED_SPEECH_SCHEDULE')
            licensed_queue = os.environ.get('GOBSHITE_LICENSED_SPEECH_QUEUE')
            if licensed_config and licensed_queue:
                raise ValueError('Choose either the single licensed speech schedule or the multi-source queue')
            if licensed_queue:
                from .licensed_speech_queue import LicensedSpeechQueue
                self.licensed_speech_schedule = LicensedSpeechQueue(self.state, config=licensed_queue)
            elif licensed_config:
                from .licensed_speech_schedule import LicensedSpeechSchedule
                self.licensed_speech_schedule = LicensedSpeechSchedule(self.state, config=licensed_config)
            self.youtube_collection = None
            youtube_config = os.environ.get('GOBSHITE_YOUTUBE_COLLECTION')
            if youtube_config:
                from .youtube_collection import YouTubeCollection
                self.youtube_collection = YouTubeCollection(self.state, config=youtube_config)
            self.licensed_acquisition_schedule = None
            acquisition_config = os.environ.get('GOBSHITE_LICENSED_ACQUISITION_SCHEDULE')
            if acquisition_config:
                from .licensed_acquisition_schedule import AcquisitionSchedule
                self.licensed_acquisition_schedule = AcquisitionSchedule(self.state, config=acquisition_config,
                    discovery_config=os.environ.get('GOBSHITE_LIBRIVOX_DISCOVERY_SCHEDULE'))
            progress("Initializing training controller")
            from .training_control import TrainingController
            self.training = TrainingController(self)
        except BaseException:
            self.lease.close()
            raise

    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA synchronous=FULL')
        return db

    def start(self):
        self.worker = threading.Thread(target=self._loop, name='gobshite-job-worker', daemon=False)
        self.worker.start()
        self.intake.start()
        self.regional.start()
        self.radio_reviews.start()
        self.radio_discovery.start()
        self.training.start()
        if self.licensed_acquisition_schedule is not None:
            self.acquisition_worker = threading.Thread(target=self._acquisition_loop,
                name='gobshite-acquisition-worker', daemon=False)
            self.acquisition_worker.start()

    def _acquisition_loop(self):
        # This lane performs only authorized publisher provisioning, not model work.
        while not self.acquisition_stop.is_set():
            self.licensed_acquisition_schedule.tick(stopping=self.acquisition_stop.is_set)
            self.acquisition_stop.wait(1)

    def stop(self):
        self.acquisition_stop.set()
        self.training.stop()
        self.regional.stop()
        self.radio_reviews.stop()
        self.radio_discovery.stop()
        self.intake.stop()
        with self.changed:
            self.stopping = True
            self.changed.notify_all()

    def close(self):
        self.stop()
        if self.acquisition_worker:
            self.acquisition_worker.join()  # cancel/reap acquisition child before releasing daemon lease
        if self.worker:
            self.worker.join()  # drain only the current job; queued jobs persist
        self.training.close()
        self.regional.close()
        self.radio_reviews.close()
        self.radio_discovery.close()
        self.intake.close()
        self.session.unload()
        self.lease.close()

    @staticmethod
    def _public(row):
        return {key: row[key] for key in ('id', 'operation', 'status', 'created', 'started', 'finished', 'exit_code', 'error', 'result_kind')}

    def get(self, job_id):
        if not isinstance(job_id, str) or not re.fullmatch('[0-9a-f]{32}', job_id):
            raise FileNotFoundError('Unknown job')
        with closing(self.connect()) as db:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None:
            raise FileNotFoundError('Unknown job')
        return self._public(row)

    def jobs(self, after=0, limit=100):
        if not 0 <= after <= 2**63-1 or not 1 <= limit <= 100:
            raise ValueError('Invalid pagination')
        with closing(self.connect()) as db:
            rows = db.execute('SELECT rowid,* FROM jobs WHERE rowid>? ORDER BY rowid LIMIT ?', (after, limit+1)).fetchall()
        return {'jobs': [self._public(row) for row in rows[:limit]],
                'next_after': rows[limit-1]['rowid'] if len(rows) > limit else None}

    def health(self):
        with closing(self.connect()) as db:
            counts = dict(db.execute('SELECT status,count(*) FROM jobs GROUP BY status').fetchall())
        alive = self.worker is not None and self.worker.is_alive()
        from .media_tools import availability
        return {'status': 'stopping' if self.stopping else 'ready' if alive else 'degraded', 'version': __version__, 'api_version': 1,
                'worker_alive': alive,
                'acquisition_worker_enabled': self.licensed_acquisition_schedule is not None,
                'acquisition_worker_alive': self.acquisition_worker is not None and self.acquisition_worker.is_alive(),
                'workspace_id': workspace_identity(self.root), 'local_only': self.lan_address is None,
                'lan_address': self.lan_address, 'lan_subnet': self.lan_subnet,
                'model_loaded': self.session.backend is not None, 'jobs': counts,
                'default_model': asdict(self.settings),
                'allow_hosted': self.allow_hosted, 'allow_download': self.allow_download,
                'media_tools': availability()}

    def enqueue(self, operation, parameters, idem=None):
        if not isinstance(operation, str) or operation not in OPERATIONS or not isinstance(parameters, dict):
            raise ValueError('Unknown operation or invalid parameters')
        if idem is not None and (not isinstance(idem, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', idem)):
            raise ValueError('Invalid idempotency key')
        raw = json.dumps([operation, parameters], sort_keys=True, ensure_ascii=False, allow_nan=False)
        fingerprint = hashlib.sha256(raw.encode('utf-8')).hexdigest()
        with self.changed, closing(self.connect()) as db, db:
            if idem is not None:
                old = db.execute('SELECT * FROM jobs WHERE idem=?', (idem,)).fetchone()
                if old:
                    if old['request_hash'] != fingerprint:
                        raise Conflict('Idempotency key used with a different request')
                    return self._public(old)
            if self.stopping:
                raise Conflict('Daemon is shutting down')
            if self.worker is not None and not self.worker.is_alive():
                raise Conflict('Job worker is not running; inspect and restart daemon')
            if operation in NATIVE_OPERATIONS:
                normalized = native_params(self.root, operation, parameters, self.settings, allow_download=self.allow_download)
            else:
                cli_args(self.root, operation, parameters, allow_hosted=self.allow_hosted, allow_download=self.allow_download)
                normalized = parameters
            if db.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0] >= MAX_QUEUED:
                raise Conflict('Job queue is full')
            job_id = uuid4().hex
            db.execute('INSERT INTO jobs(id,operation,parameters,request_hash,idem,status,created) VALUES (?,?,?,?,?,?,?)',
                       (job_id, operation, json.dumps(normalized, ensure_ascii=False), fingerprint, idem, 'queued', now()))
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            self.changed.notify_all()
            return self._public(row)

    def cancel(self, job_id):
        with self.changed, closing(self.connect()) as db, db:
            job = self.get(job_id)
            if job['status'] == 'cancelled':
                return job
            if job['status'] != 'queued':
                raise Conflict('Only queued jobs can be cancelled; running work is not force-killed')
            db.execute("UPDATE jobs SET status='cancelled',finished=? WHERE id=?", (now(), job_id))
            job['status'] = 'cancelled'
            job['finished'] = db.execute('SELECT finished FROM jobs WHERE id=?', (job_id,)).fetchone()[0]
            self.changed.notify_all()
            return job

    def wait(self, job_id, seconds):
        deadline = time.monotonic() + seconds
        with self.changed:
            while True:
                job = self.get(job_id)
                remaining = deadline - time.monotonic()
                if job['status'] in TERMINAL or remaining <= 0 or self.stopping:
                    return job
                self.changed.wait(min(remaining, 1))

    def _claim(self):
        with self.changed, closing(self.connect()) as db, db:
            if self.stopping:
                return None
            row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
            if row is not None:
                db.execute("UPDATE jobs SET status='running',started=? WHERE id=?", (now(), row['id']))
            return row

    def _loop(self):
        while True:
            with self.changed:
                row = self._claim()
                if row is None and self.stopping:
                    return
            if row is None:
                # Local-only scheduled batches share this exact worker with
                # training, model loading and every ordinary queued job.
                if not self.stopping and self.radio_asr is not None and self.radio_asr.tick(self._release_model):
                    continue
                if (not self.stopping and self.synthesis_schedule is not None
                        and self.synthesis_schedule.tick(self._release_model,
                                                         stopping=lambda: self.stopping)):
                    continue
                if (not self.stopping and self.licensed_speech_schedule is not None
                        and self.licensed_speech_schedule.tick(self._release_model,
                                                               stopping=lambda: self.stopping)):
                    continue
                if (not self.stopping and self.youtube_collection is not None
                        and self.youtube_collection.tick(self._release_model,
                                                         stopping=lambda: self.stopping)):
                    continue
                with self.changed:
                    if not self.stopping:
                        self.changed.wait(1)
                continue
            status, code, error, kind = 'failed', None, None, None
            try:
                directory = self.job_root / row['id']
                directory.mkdir(mode=0o700)
                params = json.loads(row['parameters'])
                op = row['operation']
                if op in ('benchmark-run', 'model-load'):
                    self.training.qualification.verify_job(row['id'], op, params)
                if op in NATIVE_OPERATIONS:
                    result = self._native(op, params)
                    dump(directory / 'result.json', result)
                    status, code, kind = 'succeeded', 0, 'json'
                else:
                    code = self._subprocess(op, params, directory)
                    kind = 'stdout'
                    status = {0: 'succeeded', 2: 'completed_with_issues'}.get(code, 'failed')
                    if code not in (0, 2):
                        error = 'Operation exited unsuccessfully; inspect local job logs and artifacts'
            except Exception as exc:
                # Do not echo raw inputs, exception messages or provider secrets.
                error = f'Operation failed ({type(exc).__name__}); inspect local runtime'
            with self.changed, closing(self.connect()) as db, db:
                db.execute('UPDATE jobs SET status=?,finished=?,exit_code=?,error=?,result_kind=? WHERE id=?',
                           (status, now(), code, error, kind, row['id']))
                self.changed.notify_all()

    def _native(self, operation, params):
        if operation == 'audio-clip-capture':
            return self.clips.capture(params)
        if operation == 'audio-clip-analyse':
            self._release_model()
            return self.clips.analyse(params)
        if operation == 'regional-ingest':
            return self.regional.process(params)
        if operation == 'geezer-acquire-media':
            return self.media.acquire(params)
        if operation == 'geezer-transcribe-turns':
            self._release_model()
            return self.media.transcribe_turns(params,clip_library=self.clips)
        if operation == 'geezer-transcribe':
            from .geezer_transcribe import transcribe
            self._release_model()
            return transcribe(self.intake, params, **({'clip_library':self.clips} if 'clip_grant_id' in params else {}))
        if operation == 'geezer-propose-pairs':
            settings=ModelSettings(**params['model'])
            policy(asdict(settings),allow_hosted=False,allow_download=False)
            return self.pair_proposals.batch(params['samples'],params['model'],lambda messages:self.session.generate_messages(settings,messages))
        if operation == 'model-unload':
            self._release_model()
            return {'model_loaded': False}
        if operation == 'queue-for-review':
            job = self.get(params['job_id'])
            if job['operation'] != 'rewrite' or job['status'] != 'succeeded':
                raise Conflict('Review requires a completed rewrite job')
            result = self.result(job['id'])['value']
            return queue_for_review(workspace_path(self.root, params['journal']), result)
        settings = ModelSettings(**params['model'])
        policy(asdict(settings), allow_hosted=False, allow_download=self.allow_download)
        if operation == 'model-load':
            self.session.load(settings)
            with self.changed:
                self.settings = settings
            return {'model_loaded': True, 'model': asdict(settings)}
        return self.session.run(settings, {k: v for k, v in params.items() if k != 'model'})

    def _release_model(self):
        self.session.unload()
        gc.collect()
        # Do not import torch just for an unload. If previously loaded, release
        # cached CUDA allocator blocks before starting a training subprocess.
        torch = sys.modules.get('torch')
        if torch is not None and torch.cuda.is_initialized():
            torch.cuda.empty_cache()

    def _subprocess(self, operation, params, directory):
        argv = cli_args(self.root, operation, params, allow_hosted=self.allow_hosted, allow_download=self.allow_download)
        check_teacher_paths(self.root, operation, params, allow_hosted=self.allow_hosted)
        if operation in ('train', 'train-dpo'):
            self.training.verify_job(params, directory.name, operation)
        if operation in RESOURCE_OPERATIONS:
            self._release_model()
        env = dict(os.environ)
        env.pop('GOBSHITE_API_TOKEN', None)
        # Resolve editable source location before changing cwd to the workspace.
        env['PYTHONPATH'] = os.pathsep.join([str(Path(__file__).resolve().parents[1]), *[str(Path(p).resolve()) for p in env.get('PYTHONPATH', '').split(os.pathsep) if p]])
        env['PYTHONIOENCODING'] = 'utf-8'
        env['PYTHONSAFEPATH'] = '1'
        with (directory / 'stdout.log').open('xb') as stdout, (directory / 'stderr.log').open('xb') as stderr:
            # No shell; worker lease outlives daemon if the parent is killed.
            child = subprocess.Popen([sys.executable, '-P', '-u', '-m', 'gobshite.daemon_worker', str(self.state / 'worker.lock'), *argv],
                                     cwd=self.root, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr)
            return child.wait()

    def result(self, job_id):
        job = self.get(job_id)
        if job['status'] not in TERMINAL or job['result_kind'] is None:
            raise Conflict('Job has no published result')
        path = self.job_root / job_id / ('result.json' if job['result_kind'] == 'json' else 'stdout.log')
        if path.stat().st_size > MAX_RESULT:
            raise OverflowError('Result exceeds inline limit; use paginated logs or workspace artifacts')
        text = path.read_text(encoding='utf-8', errors='replace')
        try:
            return {'format': 'json', 'value': json.loads(text)}
        except ValueError:
            try:
                rows = [json.loads(line) for line in text.splitlines() if line.strip()]
                if rows:
                    return {'format': 'jsonl', 'value': rows}
            except ValueError:
                pass
            return {'format': 'text', 'value': text}

    def logs(self, job_id, stream='stdout', offset=0, limit=MAX_LOG_CHUNK):
        self.get(job_id)
        if stream not in ('stdout', 'stderr', 'result') or not 0 <= offset <= 2**63-1 or not 1 <= limit <= MAX_LOG_CHUNK:
            raise ValueError('Invalid log range')
        # Raw stderr can include paths or diagnostics; keep access to authenticated
        # local operators. Hosted provider exceptions are redacted by the CLI.
        path = self.job_root / job_id / ('result.json' if stream == 'result' else stream + '.log')
        if not path.is_file():
            return {'text': '', 'next_offset': offset, 'eof': True}
        with path.open('rb') as f:
            f.seek(offset); data = f.read(limit)
            end = f.tell()
            eof = not f.read(1)
        # Avoid cutting UTF-8 characters at a page boundary. Offsets are bytes.
        if not eof:
            try:
                data.decode('utf-8')
            except UnicodeDecodeError as exc:
                if exc.reason == 'unexpected end of data' and exc.end == len(data) and exc.start > 0:
                    end -= len(data)-exc.start; data = data[:exc.start]
        return {'text': data.decode('utf-8', errors='replace'), 'next_offset': end, 'eof': eof}

    @contextmanager
    def idle_files(self):
        # Prevent API file writes/reads racing active CLI jobs. The root is
        # operator-owned; external edits are not a security boundary.
        with self.gate, closing(self.connect()) as db:
            if self.stopping or db.execute("SELECT 1 FROM jobs WHERE status IN ('queued','running') LIMIT 1").fetchone():
                raise Conflict('Workspace file operations require an idle job queue')
            yield


class ServiceServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address, handler, *, peer_subnet='127.0.0.1/32', slots=None):
        self.slots = slots or threading.BoundedSemaphore(32)
        self.peer_subnet = ipaddress.IPv4Network(peer_subnet)
        self.secondary = None
        self.primary = self
        super().__init__(address, handler)

    def server_bind(self):
        # HTTPServer.server_bind calls socket.getfqdn(), which can block in
        # reverse DNS. Our listeners already use validated literal IPv4 addresses.
        if os.name == 'nt':
            # Do not allow Windows SO_REUSEADDR to steal another live listener.
            self.allow_reuse_address = False
            self.allow_reuse_port = False
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def verify_request(self, request, client_address):
        return ipaddress.IPv4Address(client_address[0]) in self.peer_subnet

    def serve_forever(self, poll_interval=.5):
        if self.secondary is None:
            return super().serve_forever(poll_interval)
        # Both listeners share a single service, worker, queue and slot budget.
        thread = threading.Thread(target=self.secondary.serve_forever, name='gobshite-lan-http')
        thread.start()
        try:
            super().serve_forever(poll_interval)
        finally:
            self.secondary.shutdown()
            thread.join()

    def server_close(self):
        if self.secondary is not None:
            self.secondary.server_close()
        super().server_close()

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            try:
                request.sendall(b'HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release(); raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, *_args):
        pass  # Never log request bodies, auth headers or tracebacks from HTTP.


def make_server(workspace, settings=None, *, token, port=8765, session=None, allow_hosted=False, allow_download=False,
                lan_address=None, lan_subnet=None, progress=None):
    progress = progress or (lambda _: None)
    expected = ('Bearer ' + valid_token(token)).encode('ascii')
    valid_port(port)
    lan_address, lan_subnet = lan_config(lan_address, lan_subnet)
    service = JobService(workspace, settings or ModelSettings(), session=session,
                         allow_hosted=allow_hosted, allow_download=allow_download, progress=progress)
    service.lan_address, service.lan_subnet = lan_address, lan_subnet

    class Handler(BaseHTTPRequestHandler):
        server_version = 'GobshiteDaemon/1'
        sys_version = ''

        def setup(self):
            super().setup(); self.connection.settimeout(15)

        def log_message(self, *_args):
            pass

        def headers_for(self, status, length, mime):
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(length))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Connection', 'close')
            self.end_headers(); self.close_connection = True

        def reply(self, status, value):
            data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')
            self.headers_for(status, len(data), 'application/json; charset=utf-8')
            self.wfile.write(data)

        def authenticate(self):
            if self.headers.get_all('Host') != [f'{self.server.server_address[0]}:{self.server.server_port}'] or self.headers.get('Origin') is not None:
                self.reply(403, {'error': 'literal listener Host and native clients only'}); return False
            auth = self.headers.get_all('Authorization') or []
            if len(auth) != 1 or not hmac.compare_digest(auth[0].encode('utf-8'), expected):
                self.reply(401, {'error': 'unauthorised'}); return False
            return True

        def body(self, mime, maximum):
            if self.headers.get('Transfer-Encoding') is not None or len(self.headers.get_all('Content-Type') or []) != 1 or self.headers.get_content_type() != mime:
                raise UnsupportedMedia('Expected ' + mime + ' with Content-Length')
            lengths = self.headers.get_all('Content-Length') or []
            if len(lengths) != 1 or not re.fullmatch(r'[0-9]{1,9}', lengths[0]):
                raise ValueError('Invalid Content-Length')
            length = int(lengths[0])
            if length > maximum:
                raise OverflowError('Request exceeds allowed size')
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError('Incomplete body')
            return data

        def json_body(self):
            def reject_constant(_):
                raise ValueError('Non-finite JSON number')
            def unique(pairs):
                obj = dict(pairs)
                if len(obj) != len(pairs):
                    raise ValueError('Duplicate JSON keys')
                return obj
            data = json.loads(self.body('application/json', MAX_BODY).decode('utf-8'), parse_constant=reject_constant, object_pairs_hook=unique)
            if not isinstance(data, dict):
                raise ValueError('Expected JSON object')
            return data

        def do_GET(self): self.dispatch('GET')
        def do_POST(self): self.dispatch('POST')
        def do_PUT(self): self.dispatch('PUT')
        def do_DELETE(self): self.dispatch('DELETE')

        def dispatch(self, method):
            if not self.authenticate():
                return
            try:
                url = urlsplit(self.path)
                if url.scheme or url.netloc or url.fragment:
                    raise ValueError('Invalid request target')
                query = parse_qs(url.query, keep_blank_values=True, strict_parsing=True, max_num_fields=8)
                if any(len(v) != 1 for v in query.values()):
                    raise ValueError('Repeated query parameter')
                q = {k: v[0] for k, v in query.items()}
                if method == 'GET' and url.path in ('/health', '/v1/health') and not q:
                    return self.reply(200, service.health())
                if url.path == '/v1/geezers' or url.path.startswith('/v1/geezers/'):
                    from .geezer_api import dispatch as dispatch_geezers
                    status, value = dispatch_geezers(service, method, url.path, q, self.json_body)
                    if isinstance(value, bytes):
                        self.headers_for(status, len(value), 'audio/wav')
                        self.wfile.write(value)
                        return
                    return self.reply(status, value)
                if url.path == '/v1/training' and method == 'GET' and not q:
                    return self.reply(200, service.training.status())
                if url.path == '/v1/training/qualification/approve' and method == 'POST' and not q:
                    body = self.json_body()
                    if set(body) != {'id', 'reviewer', 'note'}:
                        raise ValueError('Explicit qualification review required')
                    return self.reply(200, service.training.qualification.approve(body['id'], body['reviewer'], body['note']))
                if url.path == '/v1/training/settings' and not q:
                    if method == 'GET':
                        return self.reply(200, service.training.settings())
                    if method == 'POST':
                        return self.reply(200, service.training.configure(self.json_body()))
                if method == 'GET' and url.path.startswith('/v1/catalog/') and not q:
                    from .style import AUTHENTICITY, DIALECTS, ERAS, REGISTERS, TECHNIQUES, Style
                    from .regions import coverage
                    from .models import MODELS
                    from .lexicon import load_pack
                    catalog = {'styles': lambda: {'eras': ERAS, 'dialects': DIALECTS, 'registers': REGISTERS,
                                                   'authenticity': AUTHENTICITY, 'controls': TECHNIQUES, 'defaults': Style().to_dict()},
                               'dialects': coverage, 'models': lambda: MODELS,
                               'lexicon-sources': lambda: load_pack()['sources'], 'geezers': service.geezers.list}
                    entry = catalog.get(url.path.rsplit('/', 1)[-1])
                    if entry is not None:
                        return self.reply(200, entry())
                if method == 'GET' and url.path == '/v1/operations' and not q:
                    return self.reply(200, {'api_version': 1, 'operations': describe(), 'resources': {'geezers': '/v1/geezers/schema', 'training': '/v1/training'}})
                if method == 'GET' and url.path == '/v1/jobs' and set(q) <= {'after', 'limit'}:
                    return self.reply(200, service.jobs(int(q.get('after', 0)), int(q.get('limit', 100))))
                if method == 'POST' and url.path == '/v1/jobs' and not q:
                    body = self.json_body()
                    if set(body) - {'operation', 'parameters', 'idempotency_key'}:
                        raise ValueError('Unknown job request field')
                    job = service.enqueue(body.get('operation'), body.get('parameters', {}), body.get('idempotency_key'))
                    return self.reply(202, job)
                if method == 'POST' and url.path == '/v1/rewrite' and not q:
                    body = self.json_body()
                    idem = body.pop('idempotency_key', None)
                    # Legacy synchronous endpoint, bounded wait; long requests
                    # return 202 with a job ID instead of blocking the service.
                    job = service.enqueue('rewrite', body, idem)
                    job = service.wait(job['id'], 30)
                    if job['status'] == 'succeeded':
                        return self.reply(200, service.result(job['id'])['value'])
                    return self.reply(500 if job['status'] in TERMINAL else 202, job)
                match = re.fullmatch(r'/v1/jobs/([0-9a-f]{32})(?:/(result|logs))?', url.path)
                if match:
                    job_id, sub = match.groups()
                    if method == 'GET' and sub is None and not q:
                        return self.reply(200, service.get(job_id))
                    if method == 'DELETE' and sub is None and not q:
                        return self.reply(200, service.cancel(job_id))
                    if method == 'GET' and sub == 'result' and not q:
                        return self.reply(200, service.result(job_id))
                    if method == 'GET' and sub == 'logs' and set(q) <= {'stream', 'offset', 'limit'}:
                        return self.reply(200, service.logs(job_id, q.get('stream', 'stdout'), int(q.get('offset', 0)), int(q.get('limit', MAX_LOG_CHUNK))))
                if url.path == '/v1/files' and method in ('GET', 'PUT') and set(q) <= {'path'}:
                    return self.files(method, q.get('path'))
                if method == 'POST' and url.path == '/v1/shutdown' and not q:
                    if self.json_body():
                        raise ValueError('Shutdown takes an empty JSON object')
                    service.stop()
                    try:
                        self.reply(202, {'status': 'stopping', 'current_job': 'allowed to finish', 'queued_jobs': 'retained'})
                    finally:
                        threading.Thread(target=drain_then_shutdown, args=(self.server.primary,), daemon=True).start()
                    return
                self.reply(404, {'error': 'not found'})
            except UnsupportedMedia as exc:
                self.reply(415, {'error': str(exc)})
            except OverflowError as exc:
                self.reply(413, {'error': str(exc)})
            except PermissionError:
                self.reply(403, {'error': 'operation not authorised by daemon policy or filesystem'})
            except FileNotFoundError:
                self.reply(404, {'error': 'not found'})
            except (Conflict, FileExistsError) as exc:
                self.reply(409, {'error': str(exc) if isinstance(exc, Conflict) else 'file already exists'})
            except (ValueError, TypeError, UnicodeError, RecursionError, TimeoutError, KeyError):
                self.reply(400, {'error': 'invalid request or operation parameters'})
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:
                self.reply(500, {'error': 'local service operation failed'})

        def files(self, method, name):
            if method == 'PUT':
                path = workspace_path(service.root, name)
                data = self.body('application/octet-stream', MAX_UPLOAD)
                with service.idle_files():
                    path = workspace_path(service.root, name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    # Atomic no-clobber upload; no partial public file on failure.
                    temp = path.parent / ('.upload-' + uuid4().hex)
                    try:
                        with temp.open('xb') as stream:
                            stream.write(data); stream.flush(); os.fsync(stream.fileno())
                        os.link(temp, path)
                    finally:
                        temp.unlink(missing_ok=True)
                return self.reply(201, {'path': name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
            with service.idle_files():
                path = service.root if name is None else workspace_path(service.root, name)
                if path.is_dir():
                    entries = []
                    for item in sorted(path.iterdir(), key=lambda p: p.name.casefold()):
                        if item.name.casefold() == '.gobshite' or item.is_symlink() or item.is_junction():
                            continue
                        entries.append({'name': item.name, 'type': 'directory' if item.is_dir() else 'file', 'bytes': item.stat().st_size if item.is_file() else None})
                        if len(entries) > 10000:
                            raise OverflowError('Directory exceeds listing limit')
                    return self.reply(200, {'path': name or '', 'entries': entries})
                if not path.is_file():
                    raise FileNotFoundError()
                with path.open('rb') as stream:
                    self.headers_for(200, os.fstat(stream.fileno()).st_size, 'application/octet-stream')
                    shutil.copyfileobj(stream, self.wfile, length=256*1024)

    class UnsupportedMedia(ValueError):
        pass

    server = None
    try:
        progress("Binding literal IPv4 listener")
        server = ServiceServer(('127.0.0.1', port), Handler)
        server.service = service
        if lan_address is not None:
            server.secondary = ServiceServer((lan_address, server.server_port), Handler,
                                             peer_subnet=lan_subnet, slots=server.slots)
            server.secondary.service = service
            server.secondary.primary = server
        progress("Starting daemon workers")
        service.start()
    except BaseException:
        if server is not None:
            server.server_close()
        service.close()
        raise
    return server


def drain_then_shutdown(server):
    # Keep the health/status endpoints reachable until active work finishes.
    server.service.stop()
    if server.service.worker:
        server.service.worker.join()
    server.shutdown()


def serve(settings, *, workspace=None, port=8765, session=None, allow_hosted=False, allow_download=False,
          lan_address=None, lan_subnet=None):
    started = time.monotonic()
    def progress(phase):
        print(f'gobshite: {phase} ({time.monotonic()-started:.1f}s elapsed)', file=sys.stderr, flush=True)
    progress("Starting daemon initialization")
    server = make_server(workspace or default_workspace(), settings, token=os.environ.get('GOBSHITE_API_TOKEN', ''),
                         port=port, session=session, allow_hosted=allow_hosted, allow_download=allow_download,
                         lan_address=lan_address, lan_subnet=lan_subnet, progress=progress)
    old_handler = None
    if threading.current_thread() is threading.main_thread():
        def terminate(_signum, _frame):
            server.service.stop()
            threading.Thread(target=drain_then_shutdown, args=(server,), daemon=True).start()
        old_handler = signal.signal(signal.SIGTERM, terminate)
    try:
        print(f'Gobshite daemon listening at http://127.0.0.1:{server.server_port}', flush=True)
        if server.secondary is not None:
            print(f'Private LAN listener http://{server.secondary.server_address[0]}:{server.server_port} (peers {server.service.lan_subnet}; unencrypted HTTP)', flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.service.close()
        if old_handler is not None:
            signal.signal(signal.SIGTERM, old_handler)
