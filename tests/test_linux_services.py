"""Linux user-unit installer: private configuration, validation and HTTP readiness."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from gobshite.linux_service import (BOT_UNIT, REST_UNIT, bot_args, install,
                                    rest_args, units, wait_ready, write_atomic)
from test_daemon import running

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Linux user service deployment')


def setup(root, **kwargs):
    config, data, unit_dir = (root / 'config % space', root / 'private data', root / 'units')
    install(config, data, unit_dir, Path(sys.executable), **kwargs)
    return config, data, unit_dir


def edit_json(path, **values):
    current = json.loads(path.read_text())
    current.update(values)
    write_atomic(path, json.dumps(current))


def test_install_preserves_private_config_and_is_offline(owned_tmp):
    def forbidden(*a, **kw):
        pytest.fail('Install-only must not contact systemd')
    config, data, unit_dir = setup(owned_tmp, runner=forbidden)
    token = (config / 'api-token').read_text()
    assert len(token.strip()) >= 32
    for p in config.iterdir():
        assert p.stat().st_mode & 0o777 == 0o600
    assert config.stat().st_mode & 0o777 == data.stat().st_mode & 0o777 == 0o700
    edit_json(config / 'rest.json', port=9234)
    setup(owned_tmp, runner=forbidden)
    assert (config / 'api-token').read_text() == token
    args, root, port = rest_args(config, data)
    assert port == 9234 and '--port=9234' in args
    assert root == data / 'workspace'
    assert '--download' not in args and '--allow-hosted' not in args
    assert not json.loads((config / 'xbot.json').read_text())['live']
    assert token.strip() not in ''.join(p.read_text() for p in unit_dir.iterdir())
    assert 'PartOf=gobshite.service' in (unit_dir / BOT_UNIT).read_text()
    assert 'After=gobshite.service network-online.target' in (unit_dir / BOT_UNIT).read_text()
    assert '%%' in (unit_dir / REST_UNIT).read_text()


def test_enable_both_requires_configuration_and_separate_journals(owned_tmp):
    calls = []
    def runner(argv, **kwargs):
        calls.append(argv)
        assert kwargs == {'check': True}
    config, data, unit_dir = setup(owned_tmp)
    with pytest.raises(ValueError):
        setup(owned_tmp, enable_xbot=True, runner=runner)
    assert not calls
    edit_json(config / 'xbot.json', account_id='12345', allow_api_reads=True,
              dialects=['brighton-town-boy', 'east-end-cockney'])
    write_atomic(config / 'x-access-token', 'fixture-oauth-token\n')
    setup(owned_tmp, enable_xbot=True, runner=runner)
    assert calls == [['systemctl', '--user', 'daemon-reload'],
                     ['systemctl', '--user', 'enable', '--now', REST_UNIT, BOT_UNIT]]
    preview, env = bot_args(config, data, 8765)
    assert '--live' not in preview and '--allow-api-reads' in preview
    assert any(x.endswith('12345-preview.sqlite') for x in preview)
    assert 'fixture-oauth-token' not in str(preview) + str(env)
    edit_json(config / 'xbot.json', live=True)
    with pytest.raises(ValueError, match='approval'):
        bot_args(config, data, 8765)
    write_atomic(config / 'x-approval-reference', 'fixture-approval\n')
    live, env = bot_args(config, data, 8765)
    assert '--live' in live and any(x.endswith('12345-live.sqlite') for x in live)
    assert env['GOBSHITE_XBOT_APPROVAL_REFERENCE'] == 'fixture-approval'
    assert 'fixture-approval' not in str(live)


def test_refuses_insecure_credentials_and_unmanaged_units(owned_tmp):
    config, data, unit_dir = setup(owned_tmp)
    (config / 'api-token').chmod(0o644)
    with pytest.raises(ValueError, match='private regular file'):
        setup(owned_tmp)
    (config / 'api-token').chmod(0o600)
    existing = 'my custom daemon\n'
    (unit_dir / REST_UNIT).write_text(existing)
    with pytest.raises(ValueError, match='unmanaged unit'):
        setup(owned_tmp)
    assert (unit_dir / REST_UNIT).read_text() == existing


def test_readiness_uses_real_authenticated_http_and_workspace(owned_tmp):
    other = owned_tmp / 'other'; other.mkdir()
    with running(owned_tmp / 'workspace') as (client, service):
        wait_ready(service.root, client.port, timeout=3, client=client)
        with pytest.raises(ValueError, match='Wrong or incompatible'):
            wait_ready(other, client.port, timeout=3, client=client)


def test_systemd_analyze_unit_syntax(owned_tmp):
    analyze = shutil.which('systemd-analyze')
    if not analyze:
        pytest.skip('systemd-analyze unavailable')
    config, data, unit_dir = setup(owned_tmp)
    paths = [str(unit_dir / name) for name in (REST_UNIT, BOT_UNIT)]
    result = subprocess.run([analyze, 'verify', '--man=no', *paths], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
