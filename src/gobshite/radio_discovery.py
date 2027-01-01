"""Host-approved, metadata-only Radio Browser station watch; never opens audio URLs."""
from __future__ import annotations

from pathlib import Path
import sys
import threading
import time
from datetime import datetime, timezone

from .dataset import write_jsonl
from .radio_browser import catalogue_name, discover
from .radio_capture import stations
from .regional_pipeline import bounded_json, poll_delay

ENV = 'GOBSHITE_RADIO_DISCOVERY'
SCHEMA = 'gobshite.radio-discovery.v1'
STATUS = 'gobshite.radio-discovery-status.v1'
FILENAME = 'radio-discovery-status.json'
MIN_INTERVAL = 3600
REQUEST_SPACING = 60


def utc(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat()


def inventory(path):
    path = Path(path)
    if not path.is_absolute() or not path.is_file() or path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
        raise ValueError('Radio discovery requires an absolute regular inventory file')
    data = bounded_json(path, 64 * 1024)
    if (not isinstance(data, dict) or set(data) != {'schema', 'interval_seconds', 'source_ids'}
            or data['schema'] != SCHEMA or type(data['interval_seconds']) is not int
            or not MIN_INTERVAL <= data['interval_seconds'] <= 86400
            or not isinstance(data['source_ids'], list) or not 1 <= len(data['source_ids']) <= 100):
        raise ValueError('Invalid radio metadata discovery inventory')
    known = {row['id']: row for row in stations(confirmed_studios=True)}
    ids = data['source_ids']
    if any(not isinstance(s, str) or s not in known for s in ids) or len(set(ids)) != len(ids):
        raise ValueError('Choose distinct confirmed-studio catalogue source IDs')
    return data['interval_seconds'], {s: known[s] for s in ids}


class RadioDiscovery:
    """Single daemon-owned metadata worker; persistent per-source retry schedule."""
    def __init__(self, state, *, config=None, finder=discover, clock=time.time):
        self.path = Path(state) / FILENAME
        self.config = config
        self.finder = finder
        self.clock = clock
        self.stop_event = threading.Event()
        self.thread = None
        self.lock = threading.RLock()

    def start(self):
        if self.config and self.thread is None:
            self.thread = threading.Thread(target=self._loop, name='gobshite-radio-discovery', daemon=False)
            self.thread.start()

    def stop(self):
        self.stop_event.set()

    def close(self):
        self.stop()
        if self.thread is not None:
            self.thread.join()

    def _load(self):
        if self.path.is_symlink() or getattr(self.path, 'is_junction', lambda: False)():
            raise ValueError('Radio discovery status cannot be a link')
        if not self.path.exists():
            return {'schema': STATUS, 'rows': {}, 'next_request': 0}
        data = bounded_json(self.path, 1024 * 1024)
        if (not isinstance(data, dict) or set(data) != {'schema', 'rows', 'next_request'}
                or data['schema'] != STATUS or not isinstance(data['rows'], dict)
                or type(data['next_request']) not in (int, float)):
            raise ValueError('Invalid radio discovery status; refusing overwrite')
        return data

    def _save(self, data):
        write_jsonl(self.path, [data], overwrite=self.path.exists())

    def status(self):
        with self.lock:
            if not self.config:
                return {'enabled': False, 'scope': 'metadata-only', 'station_count': 0,
                        'rows': [], 'recording_authorized': False, 'training_authorized': False}
            _, sources = inventory(self.config)
            state = self._load()
            rows = [{'source_id': source, **state['rows'].get(source, {'result': 'pending'})}
                    for source in sources]
            return {'enabled': True, 'scope': 'metadata-only', 'station_count': len(rows),
                    'rows': rows, 'recording_authorized': False, 'training_authorized': False}

    def scan_once(self):
        if not self.config:
            return False
        with self.lock:
            interval, sources = inventory(self.config)
            state = self._load()
            now = self.clock()
            if now < state['next_request']:
                return False
            due = sorted((state['rows'].get(s, {}).get('next_due', 0), s) for s in sources)
            if not due or due[0][0] > now:
                return False
            source = due[0][1]
            previous = state['rows'].get(source, {})
            # Persist reservation before network I/O, preventing immediate replay after abrupt interruption.
            failures = previous.get('failures', 0)
            state['rows'][source] = {**previous, 'result': 'in-progress', 'last_attempt_utc': utc(now),
                                     'next_due': now + poll_delay(interval, failures + 1)}
            state['next_request'] = now + REQUEST_SPACING
            self._save(state)
        try:
            result = self.finder(name=catalogue_name(sources[source]), confirmed_studios=True, limit=30)
            matches = [row for row in result['stations'] if source in row['catalogue_matches']]
            # Store directory metadata only, not stream URLs, and never fetch publisher/player/media links.
            leads = [{k: row[k] for k in ('station_uuid', 'name', 'homepage', 'codec', 'directory_lastcheckok')}
                     for row in matches]
            outcome = {'result': 'matched' if leads else 'no-match', 'failures': 0, 'leads': leads}
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            outcome = {'result': 'error', 'failures': min(failures + 1, 8),
                       'error_class': type(exc).__name__, 'leads': previous.get('leads', [])}
        with self.lock:
            state = self._load()
            done = self.clock()
            state['rows'][source] = {**outcome, 'last_attempt_utc': utc(now),
                                     'last_finished_utc': utc(done),
                                     'next_due': done + poll_delay(interval, outcome['failures']),
                                     'last_success_utc': utc(done) if outcome['result'] != 'error' else previous.get('last_success_utc')}
            state['next_request'] = done + REQUEST_SPACING
            self._save(state)
        return True

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                self.scan_once()
            except Exception as exc:
                print(f'gobshite: radio discovery blocked ({type(exc).__name__})', file=sys.stderr, flush=True)
            self.stop_event.wait(REQUEST_SPACING)
