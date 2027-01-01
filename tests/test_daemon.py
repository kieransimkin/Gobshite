from contextlib import contextmanager, closing
import argparse
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

from gobshite.cli import build_parser
from gobshite.client import APIError, DaemonClient
from gobshite.daemon import JobService, Lease, make_server, workspace_identity
from gobshite.daemon_ops import CLI_OPERATIONS, OPERATIONS, cli_args, describe, workspace_path
from gobshite.workbench import ModelSettings, Session

TOKEN = 'gobshite-local-test-token-' + 'x' * 32


class FixtureBackend:
    instances = 0
    gate = None
    entered = None

    def __init__(self, model, **kwargs):
        FixtureBackend.instances += 1
        self.resolved_revision = kwargs.get('revision')

    def generate(self, messages):
        if self.entered:
            self.entered.set()
        if self.gate:
            assert self.gate.wait(10)
        return 'This plan is a right bloody faff.'


@contextmanager
def running(root, session=None):
    server = make_server(root, ModelSettings(), token=TOKEN, port=0, session=session)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield DaemonClient(port=server.server_port, token=TOKEN), server.service
    finally:
        server.shutdown()
        thread.join(5)
        server.server_close()
        server.service.close()


def done(client, op, params=None):
    job = client.submit(op, params)
    job = client.wait(job['id'], timeout=30, interval=.05)
    assert job['status'] == 'succeeded', (job, client.logs(job['id'], stream='stderr'))
    return client.result(job['id'])['value']


def test_every_headless_cli_operation_is_discoverable(owned_tmp):
    parser = build_parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices
    excluded = {'desktop', 'review-gui', 'serve', 'daemon-start', 'daemon-status', 'daemon-stop', 'rewrite', 'say', 'training', 'diagnostic-replay', 'prompt-experiment', 'corpus-import-slr83', 'corpus-import-scots', 'corpus-analyse', 'corpus-contrast', 'corpus-import-english', 'radio-sources', 'radio-capture', 'radio-discover', 'radio-monitor', 'radio-acoustic-score', 'radio-acoustic-qualify', 'accent-plan', 'accent-train', 'accent-corpus-cv', 'accent-prepare', 'radio-bootstrap', 'radio-review-init', 'radio-review-export', 'radio-speech-score', 'radio-schedule', 'radio-schedule-status', 'radio-schedule-recover', 'radio-schedule-init', 'radio-transcribe'}
    # Private source evidence and local registries deliberately stay outside remote jobs.
    excluded.update({'radio-transcript-evaluate', 'radio-transcript-review-init',
                     'radio-transcript-review-import', 'radio-transcript-review-refresh',
                     'radio-transcription-plan-build', 'decte-queue-build'})
    assert set(sub) - excluded == CLI_OPERATIONS
    assert set(describe()) == OPERATIONS
    args = cli_args(owned_tmp, 'train', {'train': 'train.jsonl', 'eval': 'eval.jsonl', 'output_dir': 'my run', 'device': 'cpu', 'qlora': False})
    assert '--no-qlora' in args and '--device=cpu' in args
    assert cli_args(owned_tmp, 'benchmark-compare', {'output_dir': 'reports', 'reports': ['a.json', 'b.json']})[1:] == [str(owned_tmp/'reports'), str(owned_tmp/'a.json'), str(owned_tmp/'b.json')]
    with pytest.raises(ValueError):
        cli_args(owned_tmp, 'train', {'train': 'a', 'eval': 'b', 'output_dir': 'c', 'qlora': 'false'})
    with pytest.raises(ValueError):
        cli_args(owned_tmp, 'review-gui', {'journal': 'a'})
    with pytest.raises(ValueError):
        cli_args(owned_tmp, 'prompt', {'text': 'a', 'file': 'b'})
    with pytest.raises(PermissionError):
        cli_args(owned_tmp, 'rewrite-cli', {'text': 'x', 'backend': 'flowproviders', 'provider': 'groq', 'model': 'a', 'allow_hosted': True})
    with pytest.raises(PermissionError):
        cli_args(owned_tmp, 'qualify', {'output_dir': 'a', 'revision': 'local', 'download': True})


def test_native_resident_jobs_and_review(owned_tmp):
    FixtureBackend.instances = 0
    with running(owned_tmp, Session(factory=FixtureBackend)) as (client, service):
        assert len(client.operations()['operations']) == 55
        assert 'brighton-town-boy' in client._request('GET', '/v1/catalog/styles')['dialects']
        payload = {'source': 'This plan is complicated.', 'style': {'dialect': 'brighton-town-boy'}, 'candidates': 2}
        one = client.submit('rewrite', payload, idempotency_key='one')
        assert client.wait(one['id'], interval=.05)['status'] == 'succeeded'
        assert client.submit('rewrite', payload, idempotency_key='one')['id'] == one['id']
        with pytest.raises(APIError) as err:
            client.submit('rewrite', {**payload, 'candidates': 1}, idempotency_key='one')
        assert err.value.status == 409
        result = client.result(one['id'])['value']
        assert len(result['candidates']) == 2
        assert done(client, 'rewrite', payload)['style']['dialect'] == 'brighton-town-boy'
        assert FixtureBackend.instances == 1
        done(client, 'queue-for-review', {'job_id': one['id'], 'journal': 'review.sqlite'})
        rows = done(client, 'review-list', {'journal': 'review.sqlite'})
        assert len(rows) == 2 and all(r['status'] == 'pending' for r in rows)
        assert client.health()['model_loaded']
        done(client, 'model-unload')
        assert not client.health()['model_loaded']
        loaded = done(client, 'model-load', {'model': {'model': 'google/flan-t5-small', 'device': 'cpu'}})
        assert loaded['model']['model'] == 'google/flan-t5-small'
        assert client.health()['default_model']['device'] == 'cpu'
        assert done(client, 'rewrite', payload)['model']['id'] == 'google/flan-t5-small'


def test_health_while_busy_and_cancel_queued(owned_tmp):
    FixtureBackend.gate, FixtureBackend.entered = threading.Event(), threading.Event()
    try:
        with running(owned_tmp, Session(factory=FixtureBackend)) as (client, service):
            job = client.submit('rewrite', {'source': 'This plan is complicated.'})
            assert FixtureBackend.entered.wait(5)
            assert client.health()['jobs']['running'] == 1
            next_job = client.submit('styles')
            assert client.cancel(next_job['id'])['status'] == 'cancelled'
            with pytest.raises(APIError) as err:
                client.cancel(job['id'])
            assert err.value.status == 409
            with pytest.raises(APIError) as err:
                client.upload('input.json', b'{}')
            assert err.value.status == 409
            FixtureBackend.gate.set()
            assert client.wait(job['id'], interval=.05)['status'] == 'succeeded'
    finally:
        FixtureBackend.gate.set()
        FixtureBackend.gate = FixtureBackend.entered = None


def test_workspace_files_and_real_cli(owned_tmp):
    with running(owned_tmp) as (client, service):
        with pytest.raises(APIError) as err:
            DaemonClient(port=client.port, token='y'*32).health()
        assert err.value.status == 401
        for name in ('../escape', '/etc/passwd', 'C:/Windows', 'a\\b', '.gobshite/jobs.sqlite'):
            with pytest.raises(APIError) as err:
                client.upload(name, b'x')
            assert err.value.status == 400
        client.upload('unicode £/text.txt', 'A perfectly sensible plan.'.encode())
        assert client.files('unicode £/text.txt') == b'A perfectly sensible plan.'
        with pytest.raises(APIError) as err:
            client.upload('unicode £/text.txt', b'overwrite')
        assert err.value.status == 409
        assert done(client, 'prompt', {'file': 'unicode £/text.txt', 'dialect': 'east-end-cockney'})
        result = done(client, 'benchmark-plan', {'output': 'fixtures/cases.jsonl', 'dialect': ['brighton-town-boy', 'east-end-cockney']})
        assert result['cases'] > 0
        assert client.files('fixtures/cases.jsonl')
        assert '.gobshite' not in [e['name'] for e in client.files()['entries']]
        with pytest.raises(APIError) as err:
            client.submit('train', {'train': '../a', 'eval': 'b', 'output_dir': 'out'})
        assert err.value.status == 400
        with pytest.raises(APIError) as err:
            client.submit('rewrite', {'source': 'Hello', 'model': {'download': True}})
        assert err.value.status == 403


def test_restart_interrupted_and_queued_recovery(owned_tmp):
    service = JobService(owned_tmp, ModelSettings())
    first = service.enqueue('styles', {}, 'first')
    second = service.enqueue('models', {}, 'second')
    assert service._claim()['id'] == first['id']
    with pytest.raises(RuntimeError):
        JobService(owned_tmp, ModelSettings())
    service.close()
    with running(owned_tmp) as (client, recovered):
        assert client.job(first['id'])['status'] == 'interrupted'
        assert client.submit('styles', {}, idempotency_key='first')['id'] == first['id']
        assert client.wait(second['id'], timeout=15, interval=.05)['status'] == 'succeeded'
    # Simulate a surviving independent CLI worker, even though parent exited.
    with Lease(owned_tmp/'.gobshite'/'worker.lock'):
        with pytest.raises(RuntimeError):
            JobService(owned_tmp, ModelSettings())


def test_detached_cli_lifecycle(owned_tmp):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    root = owned_tmp / 'daemon space £'
    env = dict(os.environ, GOBSHITE_API_TOKEN=TOKEN, PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src'))
    args = [sys.executable, '-m', 'gobshite']
    client = DaemonClient(port=port, token=TOKEN, timeout=2)
    def launch_logs():
        # This is a synthetic isolated workspace. Keep diagnostics before cleanup.
        logs = []
        for log in (root/'.gobshite').glob('launch-*.log'):
            with log.open('rb') as stream:
                stream.seek(max(0, log.stat().st_size - 16384))
                logs.append(stream.read(16384).decode('utf-8', errors='replace'))
        return '\n'.join(logs)

    try:
        run = subprocess.run(args + ['daemon-start', '--workspace', str(root), '--port', str(port)], env=env, capture_output=True, timeout=90)
        assert run.returncode == 0, run.stderr.decode(errors='replace') + '\n' + launch_logs()
        assert client.health()['status'] == 'ready'
        assert done(client, 'styles')['defaults']['era'] == 'contemporary'
        again = subprocess.run(args + ['daemon-start', '--workspace', str(root), '--port', str(port)], env=env, capture_output=True, timeout=20)
        assert json.loads(again.stdout)['status'] == 'already-running'
        stop = subprocess.run(args + ['daemon-stop', '--port', str(port)], env=env, capture_output=True, timeout=10)
        assert stop.returncode == 0
    finally:
        try:
            if client.health().get('workspace_id') == workspace_identity(root):
                client.shutdown()
        except (OSError, APIError):
            pass
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                with Lease(root/'.gobshite'/'daemon.lock'):
                    break
            except RuntimeError:
                time.sleep(.1)
        else:
            pytest.fail('Detached daemon did not release its workspace lock\n' + launch_logs())
        # The lock is released just before interpreter exit. On Windows the
        # inherited stdout/stderr log can remain locked for that brief interval.
        # Retry only our own launch logs, never suppress an actual cleanup failure.
        deadline = time.monotonic() + 10
        while True:
            blocked = False
            for log in (root/'.gobshite').glob('launch-*.log'):
                try:
                    log.unlink()
                except PermissionError:
                    blocked = True
            if not blocked:
                break
            if time.monotonic() >= deadline:
                pytest.fail('Detached daemon did not close its launch log')
            time.sleep(.1)


def test_actual_cpu_training_job_and_reload(owned_tmp):
    pytest.importorskip('torch')
    pytest.importorskip('safetensors')
    with running(owned_tmp) as (client, _service):
        history = done(client, 'seed-train', {'output_dir': 'tiny run', 'steps': 1, 'threads': 1})
        assert history['step'] == 1  # one JSON training-progress record
        report = json.loads(client.files('tiny run/experiment.json'))
        assert report['steps'] == 1 and report['pretrained'] is False
        reloaded = done(client, 'seed-reload', {'run_dir': 'tiny run'})
        assert reloaded['loss_parity'] and reloaded['output_parity']


def test_workspace_root_alias(owned_tmp):
    # A root alias is allowed; paths *inside* the root cannot be links.
    root = owned_tmp/'physical'; root.mkdir()
    alias = owned_tmp/'alias'
    try:
        alias.symlink_to(root, target_is_directory=True)
    except OSError:
        pytest.skip('Directory symlink not permitted on this runner')
    assert workspace_identity(root) == workspace_identity(alias)
    assert workspace_path(alias,'a.jsonl') == root/'a.jsonl'
    (root/'child').symlink_to(owned_tmp, target_is_directory=True)
    with pytest.raises(ValueError):
        workspace_path(alias,'child/a.jsonl')
