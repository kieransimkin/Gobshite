"""Host-only schedule tests; no network, real consent, or model inference."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from types import ModuleType

import pytest

from gobshite import synthesis_qualification as q
from gobshite import synthesis_schedule as schedule
from gobshite.synthesis_audio import Block
from gobshite.synthesis_stream import GRANT

PIN = 'b'*64


def write(path, obj):
    path.write_text(json.dumps(obj), encoding='utf-8')


@pytest.fixture
def setup(tmp_path, monkeypatch):
    tmp_path = tmp_path.resolve()
    state = tmp_path/'workspace'/'.gobshite'
    state.parent.mkdir()
    model = tmp_path/'model'
    scratch = tmp_path/'scratch'
    for p in (state, model, scratch):
        p.mkdir()
    now = datetime.now(timezone.utc)
    grant = {'schema': GRANT, 'source_id': 'fixture', 'stream_reference': 'https://example.invalid/audio',
             'programme': None, 'valid_from_utc': (now-timedelta(hours=1)).isoformat(),
             'expires_utc': (now+timedelta(hours=1)).isoformat(), 'revoked': False,
             'collection_evidence_sha256': 'a'*64, 'retention_evidence_sha256': 'c'*64}
    grant_path = tmp_path/'permission.json'
    write(grant_path, grant)
    event = {'path': str(model)}
    event_path = tmp_path/'event.json'
    write(event_path, event)
    cfg = {'schema': schedule.SCHEMA, 'permission': str(grant_path), 'permission_sha256': q.digest(grant),
           'event_config': str(event_path), 'event_config_sha256': q.digest(event), 'event_model_fingerprint': PIN,
           'scratch_root': str(scratch), 'device': 'cpu', 'interval_seconds': 900, 'max_seconds': 60,
           'timeout_seconds': 120, 'max_connections': 2, 'max_blocks': 5, 'max_bytes': 1024**2,
           'core_seconds': 3, 'context_seconds': 1, 'min_speech_score': .9, 'max_music_score': .05}
    path = tmp_path/'schedule.json'
    write(path, cfg)
    capture = ModuleType('gobshite.radio_capture')
    capture.stations = lambda: [{'id': 'fixture'}]
    capture.stream_url = lambda url: None
    monkeypatch.setitem(sys.modules, 'gobshite.radio_capture', capture)
    return state, path, cfg, grant_path, grant


def test_config_pins_and_paths(setup):
    state, path, cfg, grant_path, grant = setup
    loaded = schedule.load(path, state)
    assert loaded['config_sha256'] == q.digest(cfg)
    assert schedule._check(loaded) == q.digest(grant)
    grant['revoked'] = True
    write(grant_path, grant)
    with pytest.raises(PermissionError):
        schedule._check(loaded)
    with pytest.raises(PermissionError):
        schedule.load(path, state)
    grant['revoked'] = False
    write(grant_path, grant)
    cfg['scratch_root'] = str(state)
    write(path, cfg)
    with pytest.raises(ValueError, match='separate'):
        schedule.load(path, state)


def block():
    rate = 24000
    return Block('epoch', rate, 1, 100, 100+rate, 100+4*rate, bytes(5*rate*2))


def observation(b):
    rate = b.rate
    return {'native_pcm_sha256': b.pcm_sha256, 'session': b.session, 'start': b.start, 'end': b.end,
            'training_eligible': False,
            'events': {'provenance': {'model_fingerprint': PIN}, 'intervals': [
                {'start': b.start, 'end': b.start+2*rate, 'scores': {'Speech': .98, 'Music': .01, 'Singing': .01}},
                {'start': b.start+2*rate, 'end': b.start+3*rate, 'scores': {'Speech': .98, 'Music': .9, 'Singing': .01}},
                {'start': b.start+3*rate, 'end': b.end, 'scores': {'Speech': .98, 'Music': .01, 'Singing': .01}}]}}


def test_core_only_screen_and_incomplete_coverage(setup):
    _, _, cfg, _, _ = setup
    b = block()
    obs = observation(b)
    assert schedule.screen(b, obs, cfg) == (3., 2.)
    obs['events']['intervals'][1]['start'] += 1
    with pytest.raises(ValueError, match='coverage'):
        schedule.screen(b, obs, cfg)


def receiver_result(windows=1):
    return {'connections': 1, 'epochs': 1, 'clock_resets': 0, 'windows': windows,
            'input_bytes': 1024, 'interruptions': 0, 'discarded_tail_seconds': 1.,
            'status': 'time-limit', 'training_eligible': False}


def test_discovery_counts_only_and_revocation(setup):
    state, path, cfg, grant_path, grant = setup
    loaded = schedule.load(path, state)
    b = block()
    seen = []
    def receive(source, url, **kw):
        assert kw['permission_provider']() == grant
        receipt = {'source': q.source(b), 'collection_permission_sha256': q.digest(grant)}
        context = {'origin': {'capture_receipt_sha256': q.digest(receipt)}}
        kw['on_block'](b, receipt, context)
        return receiver_result()
    def factory(path, **kw):
        seen.append(kw)
        return object()
    def observe(block, **kw):
        assert kw['scratch_root'] == loaded['scratch']
        return observation(block)
    result = schedule.discover(loaded, receiver=receive, provider_factory=factory, observer=observe)
    assert result['screened_seconds'] == 3 and result['speech_event_seconds'] == 2
    assert result['retained_clips'] == 0 and result['training_authorized'] is False
    assert result['speech_event_blocks'] == 1 and seen[0]['expected_fingerprint'] == PIN
    assert not list(loaded['scratch'].iterdir())
    def revoke_during_analysis(block, **kw):
        write(grant_path, {**grant, 'revoked': True})
        return observation(block)
    with pytest.raises(PermissionError):
        schedule.discover(loaded, receiver=receive, provider_factory=factory, observer=revoke_during_analysis)


def counts(cfg):
    raw = receiver_result()
    raw.pop('training_eligible')
    return {**raw, 'screened_blocks': 1, 'speech_event_blocks': 1,
            'screened_seconds': 3., 'speech_event_seconds': 2., 'retained_clips': 0,
            'training_authorized': False}


def test_persisted_cadence_and_no_crash_replay(setup, monkeypatch):
    state, path, cfg, _, _ = setup
    worker = schedule.SynthesisSchedule(state, config=path)
    calls = []
    def execute(loaded, stopping):
        # Reservation is durable before child launch.
        assert json.loads(worker.path.read_text())['status'] == 'running'
        calls.append('child')
        return counts(cfg)
    monkeypatch.setattr(worker, 'execute', execute)
    assert worker.tick(lambda: calls.append('release'))
    assert calls == ['release', 'child']
    result = json.loads(worker.path.read_text())
    assert result['status'] == 'waiting' and result['counts']['retained_clips'] == 0
    restart = schedule.SynthesisSchedule(state, config=path)
    assert not restart.tick(lambda: pytest.fail('Cadence ignored'))
    write(worker.path, {**result, 'status': 'running'})
    restart.next_check = 0
    assert not restart.tick(lambda: pytest.fail('Uncertain run replayed'))
    assert json.loads(worker.path.read_text())['status'] == 'running'


def test_child_failure_and_stopping(setup, monkeypatch):
    state, path, cfg, _, _ = setup
    worker = schedule.SynthesisSchedule(state, config=path)
    assert not worker.tick(lambda: pytest.fail('Started while stopping'), stopping=lambda: True)
    def execute(loaded, stopping):
        raise TimeoutError('fixture')
    monkeypatch.setattr(worker, 'execute', execute)
    assert worker.tick(lambda: None)
    result = json.loads(worker.path.read_text())
    assert result['status'] == 'blocked' and result['reason'] == 'TimeoutError'
    worker.next_check = 0
    assert not worker.tick(lambda: pytest.fail('Blocked run replayed'))


@pytest.mark.parametrize('field,value', [('retained_clips', 1), ('screened_seconds', 4.),
                                         ('speech_event_seconds', 8.), ('windows', 6), ('training_authorized', True)])
def test_reject_inconsistent_counts(setup, field, value):
    _, _, cfg, _, _ = setup
    with pytest.raises(ValueError):
        schedule.validate_result({**counts(cfg), field: value}, cfg)


def test_child_timeout_kills_only_owned_process_and_cleans_scratch(setup, monkeypatch):
    state, path, cfg, _, _ = setup
    loaded = schedule.load(path, state)
    worker = schedule.SynthesisSchedule(state, config=path)
    class Child:
        killed = False
        def wait(self, timeout=None):
            if self.killed:
                return -9
            raise schedule.subprocess.TimeoutExpired('fixture', timeout)
        def poll(self):
            return -9 if self.killed else None
        def kill(self):
            self.killed = True
    child = Child()
    def popen(argv, **kwargs):
        scratch = Path(argv[-1])
        (scratch/'temporary.wav').write_bytes(b'fixture')
        assert kwargs['stdout'] == schedule.subprocess.DEVNULL
        return child
    monkeypatch.setattr(schedule.subprocess, 'Popen', popen)
    ticks = iter([0, 0, 121])
    monkeypatch.setattr(schedule.time, 'monotonic', lambda: next(ticks))
    with pytest.raises(TimeoutError):
        worker.execute(loaded, lambda: False)
    assert child.killed and not list(loaded['scratch'].iterdir()) and not list(state.iterdir())
