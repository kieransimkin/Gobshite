"""Host-opt-in native synthesis discovery on the daemon worker.

Counts-only by default; explicit bounded retention stages provisional regions
privately. Independent review and synthesis rights remain separate gates.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from . import synthesis_qualification as q
from .synthesis_stream import check_permission, read_permission, stream_native

ENV = 'GOBSHITE_SYNTHESIS_SCHEDULE'
SCHEMA = 'gobshite.synthesis-schedule.v1'
STATUS = 'gobshite.synthesis-schedule-status.v1'
FILENAME = 'synthesis-schedule.json'
NO_CAPTURE_REASONS = ('analysis-only', 'retention-full')
STOP_REASONS = ('connection-limit', 'time-limit', 'block-limit', 'byte-limit', 'cancelled') + NO_CAPTURE_REASONS
COUNTERS = ('connections', 'epochs', 'clock_resets', 'windows', 'input_bytes', 'interruptions')


def local(value, *, directory=False):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError('Use absolute private local schedule paths')
    p = Path(value)
    if p.is_symlink() or p.is_junction() or not (p.is_dir() if directory else p.is_file()):
        raise ValueError('Require existing regular schedule paths, not links')
    # Refuse aliases through linked parent directories as well.
    if p.resolve(strict=True) != p:
        raise ValueError('Use canonical private local schedule paths')
    return p


def load(config, state):
    config = local(str(config))
    state = local(str(state), directory=True)
    obj = read_permission(config)
    fields = {'schema', 'permission', 'permission_sha256', 'event_config', 'event_config_sha256',
              'event_model_fingerprint', 'scratch_root', 'device', 'interval_seconds', 'max_seconds',
              'timeout_seconds', 'max_connections', 'max_blocks', 'max_bytes',
              'core_seconds', 'context_seconds', 'min_speech_score', 'max_music_score'}
    if not isinstance(obj, dict) or set(obj)-{'programme_schedule'} not in (fields, fields|{'retention'}, fields|{'retention','analysis'}) or obj['schema'] != SCHEMA:
        raise ValueError('Invalid private synthesis schedule inventory')
    for k, lo, hi in (('interval_seconds', 900, 86400), ('max_seconds', 30, 300),
                      ('timeout_seconds', 60, 900), ('max_connections', 1, 3),
                      ('max_blocks', 1, 30), ('max_bytes', 1024, 128*1024**2),
                      ('core_seconds', 3, 25), ('context_seconds', 1, 5)):
        if type(obj[k]) is not int or not lo <= obj[k] <= hi:
            raise ValueError('Invalid discovery cadence or resource limit')
    if (obj['timeout_seconds'] < obj['max_seconds'] + 30
            or obj['max_seconds'] < obj['core_seconds'] + obj['context_seconds']):
        raise ValueError('Allow receiver context and bounded startup/analysis time')
    for k in ('min_speech_score', 'max_music_score'):
        if type(obj[k]) not in (int, float) or not math.isfinite(obj[k]) or not 0 < obj[k] <= 1:
            raise ValueError('Invalid provisional speech-event threshold')
    if obj['device'] not in ('cpu', 'cuda'):
        raise ValueError('Explicit CPU/CUDA device required')
    for k in ('permission_sha256', 'event_config_sha256', 'event_model_fingerprint'):
        q.sha(obj[k])
    grant_path = local(obj['permission'])
    event_path = local(obj['event_config'])
    scratch = local(obj['scratch_root'], directory=True)
    event_config = read_permission(event_path)
    if q.digest(event_config) != obj['event_config_sha256'] or not isinstance(event_config, dict):
        raise ValueError('Event configuration differs from pinned bytes')
    model = local(event_config.get('path'), directory=True)
    # The actual daemon state is workspace/.gobshite; private inputs and
    # analysis scratch must never be reachable through workspace file APIs.
    if state.name != '.gobshite':
        raise ValueError('Expected daemon private state directory')
    for writer in (state.parent, scratch):
        for protected in (config, grant_path, event_path, model):
            if writer.is_relative_to(protected) or protected.is_relative_to(writer):
                raise ValueError('Keep schedule writers separate from private inputs and model')
    if state.parent.is_relative_to(scratch) or scratch.is_relative_to(state.parent):
        raise ValueError('Keep scratch and daemon status trees separate')
    if 'retention' in obj:
        from .synthesis_pending import limits
        directory = limits(obj['retention'])
        for protected in (state.parent, scratch, config, grant_path, event_path, model):
            if directory.is_relative_to(protected) or protected.is_relative_to(directory):
                raise ValueError('Keep discovery retention separate from workspace, scratch and protected inputs')
    if 'analysis' in obj:
        from .synthesis_analysis_queue import settings
        settings(obj['analysis'], local, (state.parent, scratch, directory))
    grant = read_permission(grant_path)
    if not isinstance(grant, dict) or q.digest(grant) != obj['permission_sha256']:
        raise PermissionError('Collection grant differs from schedule pin')
    for key in ('source_id', 'stream_reference', 'programme'):
        if key not in grant:
            raise ValueError('Incomplete stream grant')
    if 'programme_schedule' in obj:
        binding = obj['programme_schedule']
        if isinstance(binding,dict) and set(binding)=={'path','sha256'}:
            snapshot = local(binding['path'])
            q.sha(binding['sha256'])
            writers = [state.parent,scratch]
            if 'retention' in obj:
                writers.append(directory)
            if any(snapshot.is_relative_to(w) or w.is_relative_to(snapshot) for w in writers):
                raise ValueError('Keep publisher schedule outside collection writers')
        else:
            from .synthesis_programme_feed import binding as validate_feed
            validate_feed(binding)
    # Grant time is checked at execution, not configuration discovery, so a
    # future authorised window can wait without acquiring a model or socket.
    from .synthesis_corpus import utc
    from datetime import datetime
    first = datetime.fromisoformat(utc(grant['valid_from_utc'])).timestamp()
    last = datetime.fromisoformat(utc(grant['expires_utc'])).timestamp()
    if first >= last or grant.get('revoked') is not False:
        raise PermissionError('Invalid or revoked collection window')
    return {**obj, 'config_sha256': q.digest(obj), 'config_path': config,
            'grant_path': grant_path, 'event_path': event_path, 'scratch': scratch,
            'grant': grant, 'valid_from_epoch': first, 'expires_epoch': last,
            'programme_cache': state/'publisher-programmes'}


def _grant(cfg):
    # A schedule edit is not a new authorization for an in-flight child.
    if q.digest(read_permission(cfg['config_path'])) != cfg['config_sha256']:
        raise PermissionError('Schedule changed during discovery')
    if q.digest(read_permission(cfg['event_path'])) != cfg['event_config_sha256']:
        raise PermissionError('Event configuration changed during discovery')
    return read_permission(cfg['grant_path'])


def _check(cfg):
    g = cfg['grant']
    return check_permission(lambda: _grant(cfg), cfg['permission_sha256'],
                            g['source_id'], g['stream_reference'], g['programme'])


def screen(block, observation, cfg):
    """Count only complete core-owned intersections of raw event observations."""
    if (observation.get('native_pcm_sha256') != block.pcm_sha256
            or observation.get('session') != block.session
            or observation.get('start') != block.start or observation.get('end') != block.end
            or observation.get('training_eligible') is not False):
        raise ValueError('Discovery observation differs from native source')
    events = observation.get('events')
    if not isinstance(events, dict) or events.get('provenance', {}).get('model_fingerprint') != cfg['event_model_fingerprint']:
        raise ValueError('Missing pinned speech event observations')
    rows = events.get('intervals')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise ValueError('Missing bounded event intervals')
    cursor = block.start
    total = passing = 0
    for row in rows:
        a, b = row['start'], row['end']
        if type(a) is not int or type(b) is not int or a != cursor or not a < b <= block.end:
            raise ValueError('Incomplete speech-event coverage')
        scores = row['scores']
        if (not isinstance(scores, dict) or set(scores) != {'Speech', 'Music', 'Singing'}
                or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in scores.values())):
            raise ValueError('Invalid raw speech-event scores')
        n = max(0, min(b, block.core_end) - max(a, block.core_start))
        total += n
        if (scores['Speech'] >= cfg['min_speech_score']
                and max(scores['Music'], scores['Singing']) <= cfg['max_music_score']):
            passing += n
        cursor = b
    if cursor != block.end or total != block.core_end-block.core_start:
        raise ValueError('Incomplete core screening')
    return total/block.rate, passing/block.rate


def discover(cfg, *, receiver=stream_native, provider_factory=None, observer=None):
    """One bounded receiver pass; only aggregate counts escape the private worker."""
    _check(cfg)
    from .radio_capture import stations, stream_url
    stream_url(cfg['grant']['stream_reference'])
    if cfg['grant']['source_id'] not in {s['id'] for s in stations()}:
        raise ValueError('Choose a documented radio source')
    counts = {'screened_blocks': 0, 'speech_event_blocks': 0,
              'screened_seconds': 0., 'speech_event_seconds': 0., 'retained_clips': 0}
    pending = None
    room, backlog = True, False
    if 'retention' in cfg:
        from .synthesis_pending import Pending
        pending = Pending(cfg['retention'], permission_provider=lambda: _grant(cfg),
                          permission_sha256=cfg['permission_sha256'])
        room, backlog = pending.capacity()
    if not room:
        _check(cfg)
        result = {**dict.fromkeys(COUNTERS, 0), **counts,
                  'discarded_tail_seconds': 0., 'status': 'retention-full',
                  'training_authorized': False}
        if 'analysis' in cfg:
            result['analysed_clips'] = 0
            if backlog:
                if provider_factory is None:
                    from .synthesis_acoustics import StemLabEventProvider
                    provider_factory = StemLabEventProvider
                provider = provider_factory(cfg['event_path'], device=cfg['device'],
                                            expected_fingerprint=cfg['event_model_fingerprint'])
                _check(cfg)
                from .synthesis_analysis_queue import run
                result['analysed_clips'] = run(pending, cfg, provider)
                result['status'] = 'analysis-only'
        _check(cfg)
        return validate_result(result, cfg)
    if provider_factory is None or observer is None:
        from .synthesis_acoustics import StemLabEventProvider, observe
        provider_factory = provider_factory or StemLabEventProvider
        observer = observer or observe
    provider = provider_factory(cfg['event_path'], device=cfg['device'],
                                expected_fingerprint=cfg['event_model_fingerprint'])
    _check(cfg)

    def on_block(block, receipt, context):
        _check(cfg)
        if (receipt.get('source') != q.source(block)
                or receipt.get('collection_permission_sha256') != cfg['permission_sha256']
                or context.get('origin', {}).get('capture_receipt_sha256') != q.digest(receipt)):
            raise ValueError('Discovery receipt differs from current authorised native block')
        observation = observer(block, scratch_root=cfg['scratch'], events=provider)
        total, passing = screen(block, observation, cfg)
        _check(cfg)
        if pending is not None:
            counts['retained_clips'] += pending.stage(block, receipt, context, observation, cfg)
        counts['screened_blocks'] += 1
        counts['speech_event_blocks'] += int(passing > 0)
        counts['screened_seconds'] += total
        counts['speech_event_seconds'] += passing

    grant = cfg['grant']
    metadata = {}
    try:
        from .synthesis_programme_feed import default_binding
        binding = cfg.get('programme_schedule') or default_binding(grant['source_id'])
        if binding is None:
            from .synthesis_programme_schedule import bundled_snapshot
            snapshot = bundled_snapshot(grant['source_id'])
            if snapshot is not None:
                metadata['programme_schedule'] = snapshot
        if binding is not None:
            from .synthesis_programme_schedule import load as load_programmes
            if 'path' in binding:
                snapshot = load_programmes(binding['path'],grant['source_id'],binding['sha256'])
            else:
                from .synthesis_programme_feed import refresh
                snapshot = refresh(cfg['programme_cache'],grant['source_id'],binding,
                                   guard=lambda: _check(cfg))
            if snapshot is not None:
                metadata['programme_schedule'] = snapshot
    except (OSError,ValueError,TypeError,KeyError) as exc:
        _check(cfg)
        print(f'gobshite: programme metadata unavailable ({type(exc).__name__})',file=sys.stderr,flush=True)
    _check(cfg)
    summary = receiver(grant['source_id'], grant['stream_reference'], programme=grant['programme'],
                       permission_provider=lambda: _grant(cfg), permission_sha256=cfg['permission_sha256'],
                       on_block=on_block, **metadata, **{k: cfg[k] for k in ('max_seconds', 'max_connections',
                          'max_blocks', 'max_bytes', 'core_seconds', 'context_seconds')})
    _check(cfg)
    if summary.get('training_eligible') is not False:
        raise ValueError('Receiver unexpectedly claims training eligibility')
    result = {k: summary[k] for k in (*COUNTERS, 'status', 'discarded_tail_seconds')}
    result.update(counts, training_authorized=False)
    if 'analysis' in cfg:
        from .synthesis_analysis_queue import run
        result['analysed_clips'] = run(pending, cfg, provider)
        _check(cfg)
    return validate_result(result, cfg)


def validate_result(result, cfg):
    keys = {*COUNTERS, 'status', 'discarded_tail_seconds', 'screened_blocks', 'speech_event_blocks',
            'screened_seconds', 'speech_event_seconds', 'retained_clips', 'training_authorized'}
    if 'analysis' in cfg:
        keys.add('analysed_clips')
        if (not isinstance(result, dict) or type(result.get('analysed_clips')) is not int
                or not 0 <= result['analysed_clips'] <= cfg['analysis']['batch_limit']):
            raise ValueError('Invalid full-analysis count')
    if (not isinstance(result, dict) or set(result) != keys or result['status'] not in STOP_REASONS
            or result['training_authorized'] is not False or type(result['retained_clips']) is not int
            or not 0 <= result['retained_clips'] <= (cfg['max_blocks']*(cfg['core_seconds']//3) if 'retention' in cfg else 0)):
        raise ValueError('Invalid counts-only discovery result')
    for k in (*COUNTERS, 'screened_blocks', 'speech_event_blocks'):
        if type(result[k]) is not int or not 0 <= result[k] <= 10**9:
            raise ValueError('Invalid discovery counter')
    for k in ('discarded_tail_seconds', 'screened_seconds', 'speech_event_seconds'):
        if type(result[k]) not in (int, float) or not math.isfinite(result[k]) or not 0 <= result[k] <= 10**7:
            raise ValueError('Invalid discovery duration')
    if (result['connections'] > cfg['max_connections'] or result['input_bytes'] > cfg['max_bytes']
            or result['windows'] > cfg['max_blocks'] or result['screened_blocks'] != result['windows']
            or result['retained_clips'] > result['windows'] * (cfg['core_seconds']//3)
            or result['speech_event_blocks'] > result['screened_blocks']
            or result['speech_event_seconds'] > result['screened_seconds']
            or not math.isclose(result['screened_seconds'], result['windows']*cfg['core_seconds'], abs_tol=1e-6)):
        raise ValueError('Discovery result exceeds configured bounds')
    if result['status'] in NO_CAPTURE_REASONS:
        if ('retention' not in cfg
                or any(result[k] != 0 for k in (*COUNTERS, 'discarded_tail_seconds',
                    'screened_blocks', 'speech_event_blocks', 'screened_seconds',
                    'speech_event_seconds', 'retained_clips'))
                or (result['status'] == 'analysis-only' and 'analysis' not in cfg)
                or (result['status'] == 'retention-full' and result.get('analysed_clips', 0))):
            raise ValueError('Invalid no-capture discovery result')
    return result


def save_json(path, obj, *, overwrite=False):
    from .dataset import write_jsonl
    write_jsonl(path, [obj], overwrite=overwrite)


def run_child(config, state, pin, result_path, scratch_path):
    from .daemon import Lease
    state = local(str(state), directory=True)
    dest = Path(result_path)
    if (dest.name != 'result.json' or dest.exists() or dest.is_symlink()
            or dest.parent.parent != state or not dest.parent.name.startswith('.synthesis-discovery-')
            or local(str(dest.parent), directory=True) != dest.parent):
        raise ValueError('Invalid private result location')
    with Lease(state/'worker.lock'):
        cfg = load(config, state)
        if cfg['config_sha256'] != pin:
            raise ValueError('Schedule changed before child execution')
        scratch = local(str(scratch_path), directory=True)
        if scratch.parent != cfg['scratch'] or not scratch.name.startswith('.synthesis-analysis-'):
            raise ValueError('Invalid parent-owned analysis scratch')
        result = discover({**cfg, 'scratch': scratch})
        save_json(dest, result)


class SynthesisSchedule:
    def __init__(self, state, *, config, expected_config_sha256=None):
        self.state = Path(state).resolve()
        self.config = str(config)
        self.expected_config_sha256 = q.sha(expected_config_sha256) if expected_config_sha256 is not None else None
        self.path = self.state/FILENAME
        self.next_check = 0.
        self.observer = None

    def prior(self, cfg):
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Invalid discovery status location')
        if not self.path.exists():
            return None
        old = read_permission(self.path)
        if (old.get('schema') != STATUS or old.get('config_sha256') != cfg['config_sha256']
                or old.get('status') not in ('running', 'waiting', 'blocked')):
            raise ValueError('Schedule changed; archive status while daemon is stopped')
        if old['status'] != 'waiting':
            raise RuntimeError('Uncertain or failed discovery requires operator recovery')
        due = old.get('next_due_epoch')
        if type(due) not in (int, float) or not math.isfinite(due) or not 0 <= due < 10**11:
            raise ValueError('Invalid persisted discovery cadence')
        return due

    def save(self, report):
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Discovery status must not be a link')
        exists = self.path.exists()
        if exists and read_permission(self.path).get('schema') != STATUS:
            raise ValueError('Refusing to overwrite unrelated status')
        save_json(self.path, report, overwrite=exists)

    def tick(self, release_model, *, stopping=lambda: False):
        if stopping() or time.monotonic() < self.next_check:
            return False
        self.next_check = time.monotonic()+60
        try:
            if self.expected_config_sha256 is None and (self.state/'synthesis-collection-plan.json').exists():
                raise PermissionError('Inspect/archive collection plan binding before single-source scheduling')
            cfg = load(self.config, self.state)
            if self.expected_config_sha256 is not None and cfg['config_sha256'] != self.expected_config_sha256:
                raise PermissionError('Source config differs from collection plan pin')
            if stopping():
                return False
            if 'retention' in cfg:
                from .synthesis_pending import Pending
                # Purging owned expired rows does not require an active grant.
                Pending(cfg['retention'], permission_provider=lambda: _grant(cfg),
                        permission_sha256=cfg['permission_sha256']).purge_expired()
            due = self.prior(cfg)
            now = time.time()
            if (due is not None and now < due) or now < cfg['valid_from_epoch']:
                return False
            if now >= cfg['expires_epoch']:
                raise PermissionError('Scheduled grant has expired')
            _check(cfg)
            from . import synthesis_yield_history as history
            previous = []
            if self.path.exists():
                try:
                    previous = history.from_status(read_permission(self.path), cfg, now=now)
                except (ValueError, KeyError, TypeError):
                    # Derived forecasts must not block a valid collection run.
                    print('gobshite: invalid yield history; using fresh observations', file=sys.stderr, flush=True)
            report = {'schema': STATUS, 'config_sha256': cfg['config_sha256'],
                      'status': 'running', 'started_epoch': now, 'training_authorized': False,
                      'yield_history': previous}
            self.save(report)
        except Exception as exc:
            print(f'gobshite: synthesis discovery blocked ({type(exc).__name__})', file=sys.stderr, flush=True)
            return False
        start = time.monotonic()
        reserved = False
        try:
            if self.observer is not None:
                self.observer(cfg, report)
                reserved = True
            print('gobshite: scheduled synthesis discovery; unloading resident model', file=sys.stderr, flush=True)
            if stopping():
                raise InterruptedError('Daemon stopping')
            release_model()
            report['counts'] = validate_result(self.execute(cfg, stopping), cfg)
            report['status'] = 'waiting'
            report['next_due_epoch'] = time.time()+cfg['interval_seconds']
        except Exception as exc:
            report.update(status='blocked', reason=type(exc).__name__)
        report.update(finished_epoch=time.time(), elapsed_seconds=round(time.monotonic()-start, 2))
        if report['status'] == 'waiting':
            try:
                report['yield_history'] = history.record(previous, report['started_epoch'],
                    report['finished_epoch'], report['counts'])
            except (ValueError, KeyError, TypeError):
                print('gobshite: yield sample deferred', file=sys.stderr, flush=True)
        try:
            self.save(report)
        except Exception:
            # The original running reservation prevents an uncertain replay.
            print('gobshite: synthesis discovery status write failed', file=sys.stderr, flush=True)
        else:
            if reserved:
                try:
                    self.observer(cfg, report)
                except Exception:
                    # Leave the durable ledger reservation uncertain; never
                    # claim exposure from an uncommitted observation.
                    print('gobshite: collection observation finalization failed', file=sys.stderr, flush=True)
        print(f"gobshite: synthesis discovery {report['status']} ({report['elapsed_seconds']:.1f}s elapsed)",
              file=sys.stderr, flush=True)
        return True

    def execute(self, cfg, stopping):
        env = dict(os.environ)
        env.pop('GOBSHITE_API_TOKEN', None)
        env.update(PYTHONSAFEPATH='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
        env['PYTHONPATH'] = os.pathsep.join([str(Path(__file__).resolve().parents[1]),
            *[str(Path(p).resolve()) for p in env.get('PYTHONPATH', '').split(os.pathsep) if p]])
        with (tempfile.TemporaryDirectory(prefix='.synthesis-discovery-', dir=self.state) as tmp,
              tempfile.TemporaryDirectory(prefix='.synthesis-analysis-', dir=cfg['scratch']) as scratch):
            dest = Path(tmp)/'result.json'
            for directory in (Path(tmp), Path(scratch)):
                probe = directory/'probe'
                probe.write_bytes(b'preflight')
                if probe.read_bytes() != b'preflight':
                    raise OSError('Discovery scratch preflight failed')
                moved = probe.rename(directory/'probe-renamed')
                moved.unlink()
            child = subprocess.Popen([sys.executable, '-P', '-u', '-m', 'gobshite.synthesis_schedule',
                         self.config, str(self.state), cfg['config_sha256'], str(dest), scratch], env=env,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            start = last = time.monotonic()
            try:
                while True:
                    if stopping():
                        raise InterruptedError('Daemon stopping')
                    _check(cfg)
                    now = time.monotonic()
                    if now-start >= cfg['timeout_seconds']:
                        raise TimeoutError('Discovery child exceeded deadline')
                    try:
                        code = child.wait(timeout=min(1, cfg['timeout_seconds']-(now-start)))
                        break
                    except subprocess.TimeoutExpired:
                        if now-last >= 10:
                            print(f'gobshite: synthesis discovery running ({now-start:.1f}s elapsed)',
                                  file=sys.stderr, flush=True)
                            last = now
                if code != 0:
                    raise RuntimeError('Discovery subprocess failed')
                _check(cfg)
                return validate_result(read_permission(dest), cfg)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()


if __name__ == '__main__':
    if len(sys.argv) != 6:
        raise SystemExit(2)
    try:
        run_child(*sys.argv[1:])
    except Exception:
        raise SystemExit(1)
