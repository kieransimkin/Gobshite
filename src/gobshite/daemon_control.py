"""Explicit user-mode service lifecycle; no sudo, global services or PID kills."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

from .client import DaemonClient, APIError
from .daemon import default_workspace, initialise_workspace, workspace_identity, valid_token, valid_port, lan_config


def start(args):
    valid_token(os.environ.get('GOBSHITE_API_TOKEN', ''))
    port = valid_port(args.port)
    lan_address, lan_subnet = lan_config(args.lan_address, args.lan_subnet)
    if port == 0:
        raise ValueError('Detached daemon requires a fixed nonzero port')
    root, state = initialise_workspace(args.workspace or default_workspace())
    client = DaemonClient(port=port, timeout=1)
    expected = workspace_identity(root)
    try:
        current = client.health()
    except OSError:
        current = None
    except APIError as exc:
        raise RuntimeError('Port already serves an unauthorised or different service') from exc
    if current is not None:
        if (current.get('workspace_id') == expected and current.get('status') == 'ready'
                and (current.get('lan_address'),current.get('lan_subnet')) == (lan_address,lan_subnet)):
            return {'status': 'already-running', 'port': port, 'workspace': str(root)}
        raise RuntimeError('Port already occupied by a different or stopping daemon')
    argv = [sys.executable, '-P', '-u', '-m', 'gobshite', 'serve', '--workspace', str(root), '--port', str(port),
            '--model', args.model, '--max-tokens', str(args.max_tokens), '--seed', str(args.seed), '--device', args.device]
    if lan_address:
        argv += ['--lan-address', lan_address, '--lan-subnet', lan_subnet]
    for name in ('adapter', 'revision', 'pronunciations'):
        value = getattr(args, name)
        if value is not None:
            argv += ['--' + name, str(Path(value).resolve() if name != 'revision' else value)]
    for name in ('download', 'quantize', 'allow_hosted', 'allow_downloads'):
        if getattr(args, name):
            argv += ['--' + name.replace('_', '-')]
    if Path(args.model).is_dir():
        argv[argv.index('--model')+1] = str(Path(args.model).resolve())
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join([str(Path(__file__).resolve().parents[1]), *[str(Path(p).resolve()) for p in env.get('PYTHONPATH', '').split(os.pathsep) if p]])
    env['PYTHONSAFEPATH'] = '1'
    flags = {'creationflags': subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == 'nt' else {'start_new_session': True}
    log = state / ('launch-' + uuid4().hex + '.log')
    with log.open('xb') as stream:
        child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT, cwd=root, env=env, **flags)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError(f'Daemon exited with code {child.returncode}; inspect {log}')
        try:
            health = client.health()
            if (health.get('workspace_id') == expected and health.get('status') == 'ready'
                    and (health.get('lan_address'),health.get('lan_subnet')) == (lan_address,lan_subnet)):
                return {'status': 'ready', 'port': port, 'workspace': str(root), 'log': str(log)}
        except (OSError, APIError):
            pass
        time.sleep(.1)
    # No PID kill: the daemon may still be starting. The caller can inspect and
    # authenticate to the service without racing a potentially reused PID.
    raise RuntimeError(f'Daemon readiness not confirmed; inspect {log} and daemon-status before retrying')
