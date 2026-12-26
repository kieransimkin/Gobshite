"""Operator-installed Linux user services. No downloads, sudo or token-bearing units."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import tempfile
import time

from .client import APIError, DaemonClient
from .daemon import valid_token, workspace_identity, lan_config
from .workbench import ModelSettings
from .xbot import numeric_id, parser as bot_parser

MANAGED = '# Managed by gobshite.linux_service v1\n'
REST_UNIT = 'gobshite.service'
BOT_UNIT = 'gobshite-xbot.service'


def config_home():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config').expanduser().absolute()


def data_home():
    return Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share').expanduser().absolute()


def private_dir(path):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError(f'Expected an owned private directory (0700): {path}')


def private_text(path):
    # Same-user local configuration is trusted. Never follow a final-component
    # symlink or accept a group/world-accessible credential file.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'r', encoding='utf-8') as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise ValueError(f'Expected an owned private regular file (0600): {path}')
        if st.st_size > 65536:
            raise ValueError(f'Configuration file too large: {path}')
        return f.read(65537)


def write_atomic(path, text, *, mode=0o600, create_only=False):
    # Publish a complete file. A hardlink gives no-clobber initial creation;
    # existing operator credentials and JSON are never replaced on reinstall.
    fd, temporary = tempfile.mkstemp(prefix='.gobshite-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            os.fchmod(f.fileno(), mode)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if create_only:
            try:
                os.link(temporary, path)
            except FileExistsError:
                return False
        else:
            os.replace(temporary, path)
        return True
    finally:
        Path(temporary).unlink(missing_ok=True)


def initial_configs(config, data):
    rest = {'workspace': str(data / 'workspace'), 'port': 8765,
            'model': 'google/flan-t5-small', 'revision': None, 'adapter': None,
            'device': 'cpu', 'quantize': False, 'max_tokens': 256, 'seed': 42,
            'pronunciations': None, 'download': False, 'allow_downloads': False,
            'allow_hosted': False, 'lan_address': None, 'lan_subnet': None}
    bot = {'account_id': None, 'state_dir': str(data / 'xbot'),
           'access_token_file': str(config / 'x-access-token'), 'allow_api_reads': False,
           'live': False, 'approval_reference_file': str(config / 'x-approval-reference'),
           'interval': 60, 'max_pages': 5, 'max_requests': 5, 'daily_limit': 25,
           'cooldown': 60, 'max_age_hours': 24, 'api_schema': 'post',
           'dialects': [], 'eras': [], 'profiles': []}
    return rest, bot


def json_config(path, allowed, *, optional=()):
    try:
        value = json.loads(private_text(path))
    except json.JSONDecodeError:
        raise ValueError(f'Invalid JSON configuration: {path}') from None
    if not isinstance(value, dict) or set(value)-set(allowed) or set(allowed)-set(value)-set(optional):
        raise ValueError(f'Unexpected or missing configuration fields: {path}')
    return {**{k:allowed[k] for k in optional}, **value}


def absolute_path(value, label):
    if not isinstance(value, str) or not value.strip() or '\x00' in value:
        raise ValueError(f'Invalid {label}')
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError(f'{label} must be an absolute path')
    return path


def boolean(value, label):
    if type(value) is not bool:
        raise ValueError(f'{label} must be a JSON boolean')
    return value


def integer(value, lo, hi, label):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f'{label} must be an integer in {lo}–{hi}')
    return value


def rest_args(config, data):
    rest = json_config(config / 'rest.json', initial_configs(config, data)[0], optional=('lan_address','lan_subnet'))
    root = absolute_path(rest['workspace'], 'workspace')
    port = integer(rest['port'], 1, 65535, 'port')
    settings = ModelSettings(**{k: rest[k] for k in ('model', 'revision', 'adapter', 'device', 'quantize', 'max_tokens', 'seed', 'download')})
    if not settings.model or settings.model.startswith('-'):
        raise ValueError('Invalid model identifier')
    model = str(Path(settings.model).expanduser()) if settings.model.startswith(('/', '~')) else settings.model
    args = ['serve', f'--workspace={root}', f'--port={port}', f'--model={model}',
            f'--device={settings.device}', f'--max-tokens={settings.max_tokens}', f'--seed={settings.seed}']
    address, subnet = lan_config(rest['lan_address'],rest['lan_subnet'])
    if address is not None:
        args += [f'--lan-address={address}',f'--lan-subnet={subnet}']
    if settings.revision:
        args.append(f'--revision={settings.revision}')
    for name in ('adapter', 'pronunciations'):
        if rest[name] is not None:
            args.append(f'--{name}={absolute_path(rest[name], name)}')
    for flag in ('download', 'quantize', 'allow_downloads', 'allow_hosted'):
        if boolean(rest[flag], flag):
            args.append('--' + flag.replace('_', '-'))
    private_dir(root)
    return args, root, port


def bot_args(config, data, port):
    bot = json_config(config / 'xbot.json', initial_configs(config, data)[1])
    account = numeric_id(bot['account_id'])
    if not boolean(bot['allow_api_reads'], 'allow_api_reads'):
        raise ValueError('Set allow_api_reads=true only after authorising X API reads and costs')
    live = boolean(bot['live'], 'live')
    state_dir = absolute_path(bot['state_dir'], 'state_dir')
    managed = config / 'x-oauth.json'
    if managed.exists() or managed.is_symlink():
        from .xoauth import load_credentials, ReauthenticationRequired
        credential = load_credentials(managed, account)
        if credential['refresh_pending']:
            raise ReauthenticationRequired('Previous refresh outcome uncertain; sign in again')
        env = {'GOBSHITE_XBOT_OAUTH_FILE': str(managed)}
    else:
        token_file = absolute_path(bot['access_token_file'], 'access_token_file')
        token = private_text(token_file).strip()
        if not token or any(c.isspace() for c in token):
            raise ValueError('Run gobshite-xbot login --configure-service, or supply a legacy private access token file')
        env = {'GOBSHITE_XBOT_ACCESS_TOKEN_FILE': str(token_file)}
    if live:
        approval = private_text(absolute_path(bot['approval_reference_file'], 'approval_reference_file')).strip()
        if not approval:
            raise ValueError('Live mode requires the documented X approval reference')
        env['GOBSHITE_XBOT_APPROVAL_REFERENCE'] = approval
    private_dir(state_dir)
    # Keep each account and preview/live mode in distinct durable journals.
    state = state_dir / f'{account}-{"live" if live else "preview"}.sqlite'
    args = [f'--account-id={account}', f'--state={state}'] + (['--live'] if live else [])
    args += ['run', '--allow-api-reads', f'--port={port}']
    for key, limits in {'interval': (30, 3600), 'max_pages': (1, 20), 'max_requests': (1, 50),
                        'daily_limit': (1, 100), 'cooldown': (30, 86400), 'max_age_hours': (1, 48)}.items():
        args.append(f'--{key.replace("_", "-")}={integer(bot[key], *limits, key)}')
    if bot['api_schema'] not in ('post', 'tweet'):
        raise ValueError('Invalid X API schema')
    args.append(f'--api-schema={bot["api_schema"]}')
    for key, flag in (('dialects', 'dialect'), ('eras', 'era'), ('profiles', 'profile')):
        values = bot[key]
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError(f'{key} must be an array of strings')
        args.extend(f'--{flag}={v}' for v in values)
    # Use the actual worker parser to validate the exact dialect/era/profile choices.
    bot_parser().parse_args(args)
    return args, env


def unit_arg(value):
    # systemd ExecStart token, NOT shell quoting. Suppress specifier and
    # environment expansion even for spaces, %, $, quotes in absolute paths.
    value = str(value)
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('Control characters in service paths are unsupported')
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%').replace('$', '$$') + '"'


def units(python, config):
    command = ' '.join(map(unit_arg, [python, '-P', '-u', '-m', 'gobshite.linux_service', '--config-dir', config]))
    common = '[Service]\nType=exec\nUMask=0077\nNoNewPrivileges=yes\nRestart=on-failure\n'
    rest = (MANAGED + '[Unit]\nDescription=Gobshite local REST daemon\nStartLimitIntervalSec=300\nStartLimitBurst=5\n\n' + common +
            f'ExecStart={command} run-rest\nRestartSec=5\nTimeoutStopSec=300\nKillMode=mixed\n\n[Install]\nWantedBy=default.target\n')
    bot = (MANAGED + '[Unit]\nDescription=Gobshite on-demand X answer service\nAfter=gobshite.service network-online.target\n'
           'Requires=gobshite.service\nPartOf=gobshite.service\nStartLimitIntervalSec=600\nStartLimitBurst=5\n\n' + common +
           f'ExecStart={command} run-xbot\nRestartSec=60\nTimeoutStopSec=45\n\n[Install]\nWantedBy=default.target\n')
    return {REST_UNIT: rest, BOT_UNIT: bot}


def install(config, data, unit_dir, python, *, enable=False, enable_xbot=False, runner=subprocess.run):
    private_dir(config)
    private_dir(data)
    rest, bot = initial_configs(config, data)
    for filename, value in (('rest.json', rest), ('xbot.json', bot)):
        write_atomic(config / filename, json.dumps(value, indent=2) + '\n', create_only=True)
        private_text(config / filename)
    for filename, value in (('api-token', secrets.token_urlsafe(48) + '\n'), ('x-access-token', ''), ('x-approval-reference', '')):
        write_atomic(config / filename, value, create_only=True)
        private_text(config / filename)
    valid_token(private_text(config / 'api-token').strip())
    generated = units(python, config)
    unit_dir.mkdir(parents=True, exist_ok=True)
    # Refuse to overwrite hand-written service units. Check both before writing.
    for filename in generated:
        path = unit_dir / filename
        if path.is_symlink() or (path.exists() and (not path.is_file() or not path.read_text(encoding='utf-8').startswith(MANAGED))):
            raise ValueError(f'Existing unmanaged unit: {path}; back it up and remove it manually first')
    for filename, contents in generated.items():
        write_atomic(unit_dir / filename, contents, mode=0o644)
    if enable or enable_xbot:
        _, _, port = rest_args(config, data)
        if enable_xbot:
            bot_args(config, data, port)  # No network calls during install preflight.
        runner(['systemctl', '--user', 'daemon-reload'], check=True)
        runner(['systemctl', '--user', 'enable', '--now', REST_UNIT, *([BOT_UNIT] if enable_xbot else [])], check=True)
    return {'config': str(config), 'units': str(unit_dir), 'rest_enabled_requested': enable or enable_xbot,
            'xbot_enabled_requested': enable_xbot}


def wait_ready(root, port, *, timeout=60, client=None):
    client = client or DaemonClient(port=port, timeout=2)
    expected = workspace_identity(root)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            health = client.health()
        except APIError as exc:
            if exc.status in (401, 403):
                raise ValueError('Daemon authentication failed; check shared API token') from None
        except OSError:
            pass
        else:
            if health.get('workspace_id') != expected or health.get('api_version') != 1 or type(health.get('local_only')) is not bool:
                raise ValueError('Wrong or incompatible REST daemon on configured port')
            if health.get('status') == 'ready' and health.get('worker_alive') is True:
                return
        time.sleep(.25)
    raise TimeoutError('REST daemon did not become ready before X bot startup')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config-dir', type=Path, default=config_home() / 'gobshite')
    sub = parser.add_subparsers(dest='command', required=True)
    setup = sub.add_parser('install', help='Create user units and private configuration')
    setup.add_argument('--enable', action='store_true', help='Enable and start REST service')
    setup.add_argument('--enable-xbot', action='store_true', help='Enable and start both services; X configuration required')
    sub.add_parser('run-rest', help=argparse.SUPPRESS)
    sub.add_parser('run-xbot', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if sys.platform != 'linux' or os.getuid() == 0:
            raise ValueError('Run as the ordinary Linux service user, not root or sudo')
        os.umask(0o077)
        config = args.config_dir.expanduser().absolute()
        data = data_home() / 'gobshite'
        # Preserve the venv interpreter symlink rather than resolving to the
        # system Python executable. The installed module must be importable.
        python = Path(sys.executable).absolute()
        if args.command == 'install':
            print(json.dumps(install(config, data, config_home() / 'systemd/user', python,
                                     enable=args.enable, enable_xbot=args.enable_xbot), indent=2))
            return 0
        private_dir(config)
        os.environ['GOBSHITE_API_TOKEN'] = valid_token(private_text(config / 'api-token').strip())
        rest, root, port = rest_args(config, data)
        if args.command == 'run-rest':
            os.environ.setdefault('GOBSHITE_REGIONAL_FEEDS', str(config / 'regional-feeds.json'))
            os.execv(str(python), [str(python), '-P', '-u', '-m', 'gobshite', *rest])
        bot, env = bot_args(config, data, port)
        wait_ready(root, port)
        for key in ('GOBSHITE_XBOT_ACCESS_TOKEN', 'GOBSHITE_XBOT_ACCESS_TOKEN_FILE', 'GOBSHITE_XBOT_OAUTH_FILE', 'GOBSHITE_XBOT_APPROVAL_REFERENCE'):
            os.environ.pop(key, None)
        os.environ.update(env)
        os.execv(str(python), [str(python), '-P', '-u', '-m', 'gobshite.xbot', *bot])
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        # Avoid including raw config values or secret-bearing HTTP responses.
        print(f'gobshite-linux-service: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
