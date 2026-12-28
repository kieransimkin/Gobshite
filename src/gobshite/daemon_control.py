"""Explicit user-mode service lifecycle; no sudo, global services or PID kills."""
from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import uuid4

from .client import DaemonClient, APIError
from .daemon import default_workspace, initialise_workspace, workspace_identity, valid_token, valid_port, lan_config


def startup_timeout(value):
    if type(value) is not int or not 1 <= value <= 300:
        raise ValueError('Startup timeout must be an integer from 1 to 300 seconds')
    return value


def wait_for_ready(child, client, expected, lan_address, lan_subnet, log, *, timeout=60,
                   clock=time.monotonic, sleep=time.sleep, progress=None):
    """Bounded authenticated readiness polling, without killing another process."""
    timeout = startup_timeout(timeout)
    progress = progress or (lambda message: print(message, file=sys.stderr, flush=True))
    started = clock()
    deadline = started + timeout
    next_heartbeat = started
    last = 'not-probed'
    while clock() < deadline:
        if child.poll() is not None:
            raise RuntimeError(f'Daemon exited with code {child.returncode}; inspect {log}')
        try:
            health = client.health()
        except OSError as exc:
            last = type(exc).__name__
        except APIError as exc:
            last = f'HTTP-{exc.status}'
            if exc.status in (401, 403, 404):
                raise RuntimeError(f'Unexpected daemon response ({last}); inspect {log}') from None
        else:
            if (not isinstance(health, dict) or health.get('workspace_id') != expected
                    or (health.get('lan_address'), health.get('lan_subnet')) != (lan_address, lan_subnet)):
                raise RuntimeError(f'Different service or listener configuration; inspect {log}')
            status = health.get('status')
            if status == 'ready':
                progress(f'gobshite: authenticated daemon ready ({clock()-started:.1f}s elapsed)')
                return
            if status == 'stopping':
                raise RuntimeError(f'Daemon is stopping; inspect {log}')
            last = 'degraded' if status == 'degraded' else 'unexpected-health-status'
        current = clock()
        if current >= next_heartbeat:
            progress(f'gobshite: waiting for daemon readiness ({current-started:.1f}s elapsed; last probe: {last})')
            next_heartbeat = current + 5
        sleep(max(0., min(.2, deadline - clock())))
    # No PID kill: the daemon may still be starting. Inspect the launch log
    # and authenticate to the service before attempting another launch.
    raise RuntimeError(f'Daemon readiness not confirmed after {timeout}s ({last}); inspect {log} and daemon-status before retrying')


def port_is_vacant(port):
    """Probe the local kernel, not DNS; no reuse flags and no listening socket.

    A successful probe does not reserve the port for the child. The real server
    must still bind and authenticate, and the workspace lease prevents duplicate
    work. On Windows exclusive addressing also rejects SO_REUSEADDR listeners.
    """
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as probe:
            if os.name == 'nt':
                probe.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            probe.bind(('127.0.0.1',port))
        return True
    except OSError:
        return False


def start(args):
    timeout = startup_timeout(args.startup_timeout)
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
    except ConnectionRefusedError:
        pass
    except OSError as exc:
        # A timeout/reset alone is not evidence of vacancy. Some Windows
        # hosts time out connecting to unused ports; require an independent bind.
        if not port_is_vacant(port):
            raise RuntimeError(f'Could not confirm port is vacant ({type(exc).__name__}); inspect daemon-status before retrying') from None
        print('gobshite: health probe inconclusive; exclusive local bind succeeded',file=sys.stderr,flush=True)
    except APIError as exc:
        raise RuntimeError('Port already serves an unauthorised or different service') from exc
    else:
        if (isinstance(current, dict) and current.get('workspace_id') == expected and current.get('status') == 'ready'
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
    print(f'gobshite: launching detached daemon on loopback port {port}; startup log: {log}', file=sys.stderr, flush=True)
    with log.open('xb') as stream:
        child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT, cwd=root, env=env, **flags)
    wait_for_ready(child, client, expected, lan_address, lan_subnet, log, timeout=timeout)
    return {'status': 'ready', 'port': port, 'workspace': str(root), 'log': str(log)}
