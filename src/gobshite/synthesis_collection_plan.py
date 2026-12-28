"""Host-local, region-balanced scheduling of explicitly permissioned sources."""
from __future__ import annotations

from collections import defaultdict
import math
from pathlib import Path
import re
import sys
import time

from . import synthesis_qualification as q
from . import synthesis_schedule as schedule
from .synthesis_pending import Pending, limits

ENV = 'GOBSHITE_SYNTHESIS_COLLECTION_PLAN'
SCHEMA = 'gobshite.synthesis-collection-plan.v1'
STATUS = 'gobshite.synthesis-collection-plan-status.v1'
FILENAME = 'synthesis-collection-plan.json'
REGION = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')
MIN_PCM = 3*24000*2  # smallest eligible native mono discovery region


def overlaps(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def input_path(raw):
    """Protect a named input even when its grant has been removed."""
    if not isinstance(raw, str) or not Path(raw).is_absolute():
        raise ValueError('Expected absolute collection input path')
    p = Path(raw)
    if p.resolve() != p or p.is_symlink() or p.is_junction():
        raise ValueError('Collection inputs must use canonical paths')
    return p


def inventory(path, state):
    path = schedule.local(str(path))
    state = schedule.local(str(state), directory=True)
    plan = schedule.read_permission(path)
    if (not isinstance(plan, dict) or set(plan) != {'schema','interval_seconds','sources'}
            or plan['schema'] != SCHEMA or type(plan['interval_seconds']) is not int
            or not 60 <= plan['interval_seconds'] <= 3600
            or not isinstance(plan['sources'], list) or not 1 <= len(plan['sources']) <= 32):
        raise ValueError('Invalid bounded collection plan')
    protected = [path]
    writers = [state.parent]
    directories = set()
    configs = set()
    grants = set()
    rows = []
    for entry in plan['sources']:
        if (not isinstance(entry, dict) or set(entry) != {'region','config','config_sha256'}
                or not isinstance(entry['region'], str) or not REGION.fullmatch(entry['region'])):
            raise ValueError('Require explicit source target region and pinned schedule')
        pin = q.sha(entry['config_sha256'])
        config = schedule.local(entry['config'])
        if config in configs:
            raise ValueError('Duplicate source configuration')
        configs.add(config)
        raw = schedule.read_permission(config)
        if (not isinstance(raw, dict) or raw.get('schema') != schedule.SCHEMA
                or q.digest(raw) != pin or 'retention' not in raw):
            raise PermissionError('Source config changed or lacks explicit retention')
        grant_pin = q.sha(raw['permission_sha256'])
        if grant_pin in grants:
            raise ValueError('Duplicate source collection grant')
        grants.add(grant_pin)
        directory = limits(raw['retention'])
        scratch = schedule.local(raw['scratch_root'], directory=True)
        if directory in directories:
            raise ValueError('Use separate grant-bound discovery directories')
        directories.add(directory)
        writers.extend((directory, scratch))
        event_path = schedule.local(raw['event_config'])
        event = schedule.read_permission(event_path)
        if q.digest(event) != raw['event_config_sha256']:
            raise PermissionError('Pinned event configuration changed')
        protected.extend((config, input_path(raw['permission']), event_path, input_path(event['path'])))
        if 'analysis' in raw:
            a = raw['analysis']
            protected.extend(input_path(p) for p in (a['asr']['model'], a['diarizer']['segmentation'],
                a['diarizer']['embedding'], a['quality']['model_path'], a['phones']['path'], a['lexicon']))
        slot = q.digest({'config': str(config)})
        rows.append({'region': entry['region'], 'config': config, 'pin': pin, 'slot': slot})
    # Shared *identical* scratch roots are safe: only one child uses a unique
    # temporary directory at a time. No overlap with any queue or input.
    if any(overlaps(w, p) for w in writers for p in protected):
        raise ValueError('Keep all collection writers separate from protected inputs')
    for i, left in enumerate(writers):
        for right in writers[i+1:]:
            if overlaps(left, right) and (left != right or left in directories or left == state.parent):
                raise ValueError('Overlapping collection writer directories')
    return q.digest(plan), plan['interval_seconds'], rows


def capacity(cfg):
    """Avoid capturing more audio into a full queue without analysis backlog."""
    path = Path(cfg['retention']['directory']) / 'discovery.sqlite'
    if not path.exists():
        return True
    queue = Pending(cfg['retention'], permission_provider=lambda: schedule._grant(cfg),
                    permission_sha256=cfg['permission_sha256'])
    queue.active()
    queue.purge_expired()
    with queue.tx() as db:
        count, used = db.execute('SELECT count(*), COALESCE(sum(length(pcm)+length(CAST(body AS BLOB))),0) FROM clips').fetchone()
        used += db.execute('SELECT COALESCE(sum(length(CAST(body AS BLOB))),0) FROM analyses').fetchone()[0]
        if count < cfg['retention']['max_clips'] and used+MIN_PCM <= cfg['retention']['max_bytes']:
            return True
        return ('analysis' in cfg and db.execute('SELECT 1 FROM clips LEFT JOIN analyses ON clips.id=analyses.clip_id WHERE analyses.clip_id IS NULL LIMIT 1').fetchone() is not None)


def timestamps(path, pin):
    if not path.exists():
        return 0., 0.
    if path.is_symlink() or path.is_junction():
        raise ValueError('Invalid collection status location')
    old = schedule.read_permission(path)
    if (old.get('schema') != schedule.STATUS or old.get('config_sha256') != pin
            or old.get('status') not in ('running','waiting','blocked')):
        raise ValueError('Changed or invalid source status')
    a, b = old['started_epoch'], old.get('finished_epoch', old['started_epoch'])
    if any(type(v) not in (int,float) or not math.isfinite(v) or not 0 <= v < 10**11 for v in (a,b)) or b < a:
        raise ValueError('Invalid collection timestamps')
    return a, b


class CollectionPlan:
    """One source per idle boundary; prefer the least recently served region."""
    def __init__(self, state, *, config):
        self.state = Path(state).resolve()
        self.config = str(config)
        self.path = self.state/FILENAME
        self.next_check = 0.

    def bind(self, pin):
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Invalid collection plan status location')
        expected = {'schema': STATUS, 'plan_sha256': pin, 'training_authorized': False}
        if self.path.exists():
            if schedule.read_permission(self.path) != expected:
                raise PermissionError('Collection plan changed; inspect and archive binding while stopped')
        else:
            # Do not bypass an existing single-source reservation on migration.
            if (self.state/schedule.FILENAME).exists():
                raise PermissionError('Inspect/archive single-source status before switching plans')
            schedule.save_json(self.path, expected)

    def tick(self, release_model, *, stopping=lambda: False):
        if stopping() or time.monotonic() < self.next_check:
            return False
        self.next_check = time.monotonic()+60
        try:
            pin, interval, rows = inventory(self.config, self.state)
            self.bind(pin)
        except Exception as exc:
            print(f'gobshite: collection plan blocked ({type(exc).__name__})', file=sys.stderr, flush=True)
            return False
        def cancelled():
            if stopping():
                return True
            try:
                return q.digest(schedule.read_permission(Path(self.config))) != pin
            except Exception:
                return True
        now = time.time()
        regional = defaultdict(float)
        candidates = []
        last_finish = 0.
        for row in rows:
            child = schedule.SynthesisSchedule(self.state, config=row['config'], expected_config_sha256=row['pin'])
            child.path = self.state/f"synthesis-source-{row['slot']}.json"
            try:
                started, finished = timestamps(child.path, row['pin'])
                regional[row['region']] = max(regional[row['region']], started)
                last_finish = max(last_finish, finished)
                candidates.append((row, child, started))
            except Exception as exc:
                print(f'gobshite: collection source status blocked ({type(exc).__name__})', file=sys.stderr, flush=True)
        if now < last_finish+interval:
            return False
        candidates.sort(key=lambda x: (regional[x[0]['region']], x[2], x[0]['region'], x[0]['slot']))
        for row, child, _ in candidates:
            if cancelled():
                return False
            try:
                cfg = schedule.load(row['config'], self.state)
                if cfg['config_sha256'] != row['pin']:
                    raise PermissionError('Source config changed')
                due = child.prior(cfg)
                if (due is not None and now < due) or not cfg['valid_from_epoch'] <= now < cfg['expires_epoch']:
                    continue
                schedule._check(cfg)
                if not capacity(cfg):
                    continue
                if child.tick(release_model, stopping=cancelled):
                    return True
            except Exception as exc:
                # A revoked grant, full/blocked queue or failed source is not
                # a reason to discard other independently authorised sources.
                print(f'gobshite: collection source deferred ({type(exc).__name__})', file=sys.stderr, flush=True)
        return False
