"""Host-opt-in, local, read-only radio review discovery for the collection daemon."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import sys
import threading
import time

from .dataset import write_jsonl
from .radio_acoustic import read_json
from .radio_transcript_review import review_status

INVENTORY = 'gobshite.radio-review-queue-inventory.v1'
STATUS = 'gobshite.radio-review-queue-status.v1'
ENV = 'GOBSHITE_RADIO_REVIEW_QUEUE'
FILENAME = 'radio-review-queue.json'
MIN_INTERVAL = 900
MAX_PLANS = 8


def utc(stamp=None):
    return datetime.fromtimestamp(time.time() if stamp is None else stamp, timezone.utc).isoformat()


def local_path(value):
    if not isinstance(value, str) or not value or not Path(value).is_absolute():
        raise ValueError('Radio review queue requires explicit absolute local paths')
    path = Path(value)
    if path.is_symlink() or path.is_junction():
        raise ValueError('Radio review queue paths cannot be links')
    return path.resolve(strict=True)


def inventory(path, status_path):
    path = local_path(str(path))
    if not path.is_file():
        raise ValueError('Expected a local queue inventory file')
    data = read_json(path, limit=256*1024)
    if (set(data) != {'schema','interval_seconds','plans'} or data['schema'] != INVENTORY
            or type(data['interval_seconds']) is not int
            or not MIN_INTERVAL <= data['interval_seconds'] <= 86400
            or not isinstance(data['plans'],list) or not 1 <= len(data['plans']) <= MAX_PLANS):
        raise ValueError('Invalid radio review queue inventory or poll interval')
    plans, ids, plan_paths = [], set(), set()
    protected = [path]
    for row in data['plans']:
        if (not isinstance(row,dict) or set(row) != {'id','root','plan','receipts','heldout','review'}
                or not isinstance(row['id'],str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',row['id'])
                or row['id'] in ids or not isinstance(row['heldout'],list)
                or not 1 <= len(row['heldout']) <= 100):
            raise ValueError('Invalid or duplicate radio review queue plan')
        root, plan, receipts = (local_path(row[k]) for k in ('root','plan','receipts'))
        heldout = [local_path(p) for p in row['heldout']]
        previous = None if row['review'] is None else local_path(row['review'])
        if not root.is_dir() or not receipts.is_dir() or not plan.is_file() or plan in plan_paths:
            raise ValueError('Expected distinct plan files and existing capture/receipt directories')
        # Protect the model snapshot too: the status writer must not modify any
        # of the source trees whose fingerprints the review code verifies.
        config = read_json(plan, limit=4*1024*1024)
        model = local_path(config.get('model',{}).get('path'))
        protected.extend([root, plan, receipts, model, *heldout])
        if previous is not None:
            protected.append(previous)
        plans.append({'id':row['id'], 'root':root, 'plan':plan, 'receipts':receipts,
                      'heldout':heldout, 'previous':previous})
        ids.add(row['id']); plan_paths.add(plan)
    status_path = Path(status_path).resolve()
    if any(status_path.is_relative_to(p) or p.is_relative_to(status_path) for p in protected):
        raise ValueError('Keep queue status outside all protected review inputs')
    return data['interval_seconds'], plans


class Interrupted(RuntimeError):
    pass


class RadioReviewQueue:
    """One dedicated worker, no model inference, no manifest or registry writes.

    Status contains counts and bounded error class names, never source text.
    The daemon workspace lease owns the single writer; updates are atomic.
    """
    def __init__(self, state, *, config=None, scanner=review_status):
        self.path = Path(state) / FILENAME
        self.config = config
        self.scanner = scanner
        self.stop_event = threading.Event()
        self.thread = None
        self.interval = MIN_INTERVAL

    def start(self):
        if self.config is not None and self.thread is None:
            self.thread = threading.Thread(target=self._loop, name='gobshite-radio-review-queue', daemon=False)
            self.thread.start()

    def stop(self):
        self.stop_event.set()

    def close(self):
        self.stop()
        if self.thread is not None:
            self.thread.join()

    def _save(self, report):
        # Do not clobber a symlink or a file not owned by this status protocol.
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Queue status cannot be a link')
        exists = self.path.exists()
        if exists and (not self.path.is_file() or read_json(self.path,limit=512*1024).get('schema') != STATUS):
            raise ValueError('Refusing to overwrite unrelated queue status file')
        write_jsonl(self.path,[report],overwrite=exists)

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                self.scan_once()
            except Exception as exc:
                # Invalid configuration, unwritable state, or I/O must not
                # interrupt the ordinary collection daemon or expose inputs.
                print(f'gobshite: radio review queue blocked ({type(exc).__name__})',file=sys.stderr,flush=True)
            self.stop_event.wait(self.interval)

    def scan_once(self):
        if self.config is None:
            return None
        # Validate paths before any status write. A malformed inventory is
        # reported in the daemon log, leaving the previous status untouched.
        self.interval, plans = inventory(self.config,self.path)
        start = time.monotonic()
        report = {'schema':STATUS,'status':'scanning','started_utc':utc(),
                  'active':None,'plans':[],'training_authorized':False}
        lock = threading.Lock()
        heartbeat_stop = threading.Event()
        last_save = 0.0

        def publish():
            nonlocal last_save
            report['updated_utc'] = utc()
            report['elapsed_seconds'] = round(time.monotonic()-start,2)
            self._save(report)
            last_save = time.monotonic()

        def heartbeat():
            while not heartbeat_stop.wait(10):
                try:
                    with lock:
                        publish()
                        active = report['active']
                        if active is not None:
                            print(f"gobshite: radio review queue: {active['phase']} ({report['elapsed_seconds']:.1f}s elapsed)",
                                  file=sys.stderr,flush=True)
                except Exception as exc:
                    print(f'gobshite: radio review status write failed ({type(exc).__name__})',file=sys.stderr,flush=True)
                    return

        def progress(phase):
            if self.stop_event.is_set():
                raise Interrupted('Radio review discovery stopped')
            with lock:
                report['active']['phase'] = phase
                if time.monotonic()-last_save >= 10:
                    publish()

        publish()
        worker = threading.Thread(target=heartbeat,name='gobshite-radio-review-heartbeat',daemon=True)
        worker.start()
        try:
            for item in plans:
                if self.stop_event.is_set():
                    raise Interrupted('Radio review discovery stopped')
                ident = item['id']
                with lock:
                    report['active'] = {'id':ident,'phase':'Validating radio review inputs'}
                    publish()
                print('gobshite: radio review queue: validating pinned plan and hashing evidence',file=sys.stderr,flush=True)
                try:
                    result = self.scanner(item['root'],item['plan'],item['receipts'],
                                          heldout=item['heldout'],previous=item['previous'],progress=progress)
                    if self.stop_event.is_set():
                        raise Interrupted('Radio review discovery stopped')
                    # Only the explicitly defined count/status schema is copied.
                    keys = ('planned','completed','pending','approved','rejected','new','preserved','missing')
                    counts = {k:result[k] for k in keys}
                    if any(type(v) is not int or v<0 for v in counts.values()):
                        raise ValueError('Invalid review count')
                    action = result['next_action']
                    if action not in ('init-review-manifest','refresh-review-manifest','review-pending-transcripts',
                                      'import-approved-transcripts','collect-remaining-transcripts','no-pending-review'):
                        raise ValueError('Invalid review action')
                    outcome = {'id':ident,'status':'scanned','counts':counts,'next_action':action}
                except Interrupted:
                    raise
                except Exception as exc:
                    outcome = {'id':ident,'status':'blocked','reason':type(exc).__name__}
                with lock:
                    report['plans'].append(outcome)
                    report['active'] = None
                    publish()
            report['status'] = 'complete' if all(p['status']=='scanned' for p in report['plans']) else 'blocked'
        except Interrupted:
            report['status'] = 'interrupted'
        finally:
            heartbeat_stop.set()
            worker.join()
        report['active'] = None
        report['finished_utc'] = utc()
        report['next_poll_utc'] = None if self.stop_event.is_set() else utc(time.time()+self.interval)
        publish()
        return report
