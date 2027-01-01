"""Local Gobshite installation doctor; no network calls beyond loopback."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys

from .client import DaemonClient, APIError
from .daemon import valid_token, workspace_identity
from .linux_service import (wait_ready, config_home, data_home, private_text, rest_args,
                            initial_configs, json_config, units, write_atomic,
                            REST_UNIT, BOT_UNIT, MANAGED)
from .research_plan import research_plan
from .collection_setup import setup_collection, watch_rows


def systemctl(*args):
    return subprocess.run(['systemctl', '--user', *args], capture_output=True,
                          text=True, timeout=20, check=False)


def unit_state(unit):
    result = systemctl('show', unit, '--property=LoadState,ActiveState,UnitFileState')
    if result.returncode:
        return {'manager': 'unavailable'}
    return dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)


def private_owned_dir(path):
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError('Directory must be private and owned by service user')


def report(config, data, *, repair=False, enable_rest=False, client_factory=DaemonClient,
           setup=False, apply_collection=False, approve_candidates=False, enable_existing=False, retry_failed=False):
    checks = []
    actions = []
    def add(name, status, detail):
        checks.append({'name': name, 'status': status, 'detail': detail})

    add('python', 'ok' if sys.version_info >= (3, 12) else 'error',
        '.'.join(map(str, sys.version_info[:3])))
    for name in ('torch', 'transformers', 'peft', 'stemlab', 'flowproviders'):
        available = importlib.util.find_spec(name) is not None
        add('dependency:' + name, 'ok' if available else 'optional',
            'Import discoverable; not runtime-qualified' if available else 'Not installed; install only if feature needed')
    from .media_tools import availability
    tools = availability()
    add('media-tools', 'ok' if all(t['available'] for t in tools.values()) else 'warning', tools)
    if sys.platform != 'linux' or os.getuid() == 0:
        add('platform', 'error', 'Run as the ordinary Linux service user')
        return {'checks': checks, 'actions': actions}
    token = None
    root = None
    port = None
    try:
        private_owned_dir(config)
        token = valid_token(private_text(config / 'api-token').strip())
        add('credentials', 'ok', 'Private API token is valid; value hidden')
    except (OSError, ValueError) as exc:
        add('credentials', 'error', type(exc).__name__ + ': inspect private configuration and API token')
    try:
        private_owned_dir(config)
        rest = json_config(config / 'rest.json', initial_configs(config, data)[0],
                           optional=('lan_address', 'lan_subnet'))
        candidate = Path(rest['workspace']).expanduser()
        if not candidate.is_absolute():
            raise ValueError('Workspace must be absolute')
        if not repair:
            private_owned_dir(candidate)
        _, root, port = rest_args(config, data)
        add('rest-config', 'ok', 'Configuration and workspace validated')
        free = shutil.disk_usage(root).free
        add('workspace-space', 'warning' if free < 2**30 else 'ok',
            str(free // 2**20) + ' MiB free')
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        add('rest-config', 'error', type(exc).__name__ + ': inspect rest.json and workspace permissions')
        root = port = None

    try:
        rest_state = unit_state(REST_UNIT)
        bot_state = unit_state(BOT_UNIT)
        for name, state in ((REST_UNIT, rest_state), (BOT_UNIT, bot_state)):
            active = state.get('ActiveState') == 'active'
            add(name, 'ok' if active else ('warning' if name == BOT_UNIT else 'error'), state)
    except (OSError, subprocess.TimeoutExpired):
        rest_state = {}
        add('systemd', 'error', 'User service manager unavailable')
    if repair and token and root is not None and rest_state.get('manager') != 'unavailable' and rest_state:
        try:
            unit_dir = config_home() / 'systemd/user'
            path = unit_dir / REST_UNIT
            if path.is_symlink():
                raise ValueError('Refusing symlink unit')
            if path.exists() and not path.read_text(encoding='utf-8').startswith(MANAGED):
                raise ValueError('Refusing unmanaged unit')
            if not path.exists():
                unit_dir.mkdir(parents=True, exist_ok=True)
                if write_atomic(path, units(Path(sys.executable).absolute(), config)[REST_UNIT],
                                mode=0o644, create_only=True):
                    actions.append('Created missing managed REST unit')
                if systemctl('daemon-reload').returncode:
                    raise RuntimeError('daemon-reload failed')
            state = unit_state(REST_UNIT)
            if state.get('ActiveState') not in ('active', 'activating', 'reloading'):
                if enable_rest or state.get('UnitFileState') == 'enabled':
                    # Never start over another process listening on the configured port.
                    with socket.socket() as sock:
                        sock.settimeout(1)
                        if sock.connect_ex(('127.0.0.1', port)) == 0:
                            raise RuntimeError('Port occupied; refusing to start another daemon')
                    systemctl('reset-failed', REST_UNIT)
                    command = ('enable', '--now', REST_UNIT) if enable_rest else ('start', REST_UNIT)
                    if systemctl(*command).returncode:
                        raise RuntimeError('REST start failed')
                    actions.append('Requested managed REST service start')
            elif enable_rest and state.get('UnitFileState') != 'enabled':
                if systemctl('enable', REST_UNIT).returncode:
                    raise RuntimeError('REST enable failed')
                actions.append('Enabled existing active REST service')
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            add('repair', 'error', type(exc).__name__ + ': inspect systemd unit and port')
    if token and root is not None:
        try:
            client = client_factory(port=port, token=token, timeout=3)
            if repair and actions:
                wait_ready(root, port, timeout=15, client=client)
                state = unit_state(REST_UNIT)
                checks[:] = [c for c in checks if c['name'] != REST_UNIT]
                add(REST_UNIT, 'ok' if state.get('ActiveState') == 'active' else 'error', state)
            health = client.health()
            if health.get('workspace_id') != workspace_identity(root) or health.get('api_version') != 1:
                raise ValueError('Wrong daemon workspace or API')
            ready = health.get('status') == 'ready' and health.get('worker_alive') is True
            add('daemon', 'ok' if ready else 'error', 'Authenticated workspace and worker readiness' if ready else 'Worker not ready')
            if 'media_tools' in health:
                live_tools = health['media_tools']
                add('daemon-media-tools', 'ok' if all(t['available'] for t in live_tools.values()) else 'warning', live_tools)
            if setup and ready:
                setup_result = setup_collection(client, config, apply=apply_collection,
                                                approve_candidates=approve_candidates,
                                                enable_existing=enable_existing)
                failed = any(a['status'].startswith(('error:', 'invalid-')) for a in setup_result['actions'])
                add('collection-setup', 'error' if failed else 'info', setup_result)
            status = client.geezer_request('GET', '/intake/regional/status')

            watches = client.geezer_request('GET', '/intake/regional/watches')
            if isinstance(watches, dict):
                watches = watches.get('watches', watches.get('rows', []))
            if not isinstance(watches, list):
                raise ValueError('Unexpected watch response')
            active = [w for w in watches if w.get('enabled')]
            failed = [w for w in active if w.get('consecutive_failures', 0)]
            if retry_failed:
                for w in failed:
                    client.geezer_request('POST', '/intake/regional/watches/' + w['id'] + '/enable', data={'enabled': True})
                add('retry-failed', 'info', f'Reset {len(failed)} enabled failing watches for scheduler retry; results pending')
            detail = {k: status.get(k) for k in ('watch_count', 'enabled_watches', 'episodes', 'plans', 'pair_jobs', 'settings', 'last_cycle')}
            detail['provider_backoff'] = status.get('provider_backoff', [])
            detail['youtube_api_metadata_count'] = status.get('youtube_api_metadata_count',0)
            detail['youtube_api_enabled_sources'] = status.get('youtube_api_enabled_sources',0)
            detail['youtube_api_credential_configured'] = status.get('youtube_api_credential_configured',False)
            detail['youtube_api_quota_reserved_units'] = status.get('youtube_api_quota_reserved_units',0)
            detail['successful_watches'] = sum(w.get('last_result') == 'ok' for w in active)
            detail['failed_watches'] = len(failed)
            add('collection', 'error' if active and len(failed) == len(active) else
                'ok' if active and detail['successful_watches'] == len(active) else 'warning', detail)
            add('watch-errors', 'warning' if failed else 'ok',
                [{'id': w['id'], 'source_id': w['source_id'], 'failures': w.get('consecutive_failures', 0),
                  'next_due': w.get('next_due'), 'last_result': w.get('last_result')} for w in watches if w.get('enabled') and w.get('consecutive_failures', 0)])
            try:
                radio = client.geezer_request('GET', '/intake/radio-discovery/status')
                add('radio-discovery', 'ok' if radio['enabled'] else 'warning', radio)
            except (OSError, APIError, ValueError, RuntimeError, KeyError, TypeError) as exc:
                add('radio-discovery', 'warning', type(exc).__name__ + ': metadata status unavailable')
            try:
                social = watch_rows(client.geezer_request('GET', '/intake/watches'))
                publications = client.geezer_request('GET', '/intake/items', query={'limit': 100})
                add('social-collection', 'ok' if any(w.get('enabled') for w in social) else 'warning',
                    {'watches': len(social), 'enabled': sum(bool(w.get('enabled')) for w in social),
                     'publications_at_least': len(publications['items']),
                     'more_publications': publications.get('next_after') is not None,
                     'failed_watches': sum(str(w.get('last_result', '')).startswith('error:') for w in social)})
            except (OSError, APIError, ValueError, RuntimeError, KeyError, TypeError) as exc:
                add('social-collection', 'warning', type(exc).__name__ + ': social status unavailable')
            try:
                training = client.training_status()
                policy = training['settings']
                add('training', 'info' if policy['enabled'] else 'warning',
                    {'enabled': policy['enabled'], 'last_cycle': training['last_cycle'],
                     'min_examples': policy['min_examples'], 'recent_trials': len(training['trials']),
                     'learning_rates': policy['learning_rates'],
                     'best': [{'rate': t['rate'], 'eval_loss': t['eval_loss']}
                              for t in training['best_per_cohort'][:3]]})
                intake = training.get('intake')
                if intake is not None:
                    add('training-intake', 'info' if policy.get('intake_enabled') else 'warning',
                        {'enabled': policy.get('intake_enabled', False), **intake})
            except (OSError, APIError, ValueError, RuntimeError, KeyError, TypeError) as exc:
                add('training', 'warning', type(exc).__name__ + ': training controller unavailable')
            add('transcription-model', 'info', 'StemLab discovery is not ASR model qualification; supply a provisioned local CTranslate2 model in attributed manifests')
            plan = research_plan(watches)
            add('research-gaps', 'info', plan['targets'][:10])
        except (OSError, APIError, ValueError, RuntimeError) as exc:
            add('daemon-probe', 'error', type(exc).__name__ + ': verify service status and shared token')
    return {'checks': checks, 'actions': actions}


def render_status(result):
    lines = ['Gobshite installation status']
    for check in result['checks']:
        name, status, detail = check['name'], check['status'], check['detail']
        if name == 'research-gaps':
            detail = ', '.join(r['dialect'] for r in detail[:5])
        elif name == 'collection':
            settings = detail.get('settings') or {}
            backoff = detail.get('provider_backoff') or []
            detail = (f"{detail.get('enabled_watches', 0)}/{detail.get('watch_count', 0)} enabled; "
                      f"{detail.get('episodes', 0)} publications; "
                      f"{detail.get('successful_watches', '?')} healthy, {detail.get('failed_watches', '?')} failed; "
                      f"daily cap {settings.get('max_jobs_per_day', '?')}; "
                      f"auto pairs {settings.get('auto_pairs', '?')}; "
                      f"{sum(bool(r.get('failures')) for r in backoff)} provider failure streaks")
        elif name == 'collection-setup':
            lines.append(f"[{status.upper()}] {name}: {detail['approved_feeds']} approved feeds")
            for key, candidate in detail['unapproved_candidates'].items():
                lines.append(f"  Candidate {key}: {candidate['profile_reference']}")
            for action in detail['actions']:
                lines.append('  ' + json.dumps(action, ensure_ascii=False))
            continue
        elif isinstance(detail, (dict, list)):
            detail = json.dumps(detail, ensure_ascii=False)
        lines.append(f"[{status.upper()}] {name}: {detail}")
    for action in result['actions']:
        lines.append('ACTION: ' + action)
    if not result['actions']:
        lines.append('No installation repairs performed.')
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config-dir', type=Path, default=config_home() / 'gobshite')
    parser.add_argument('--repair', action='store_true', help='Repair missing managed REST unit and start enabled inactive REST service')
    parser.add_argument('--enable-rest', action='store_true', help='Explicitly enable/start REST; requires --repair')
    parser.add_argument('--json', action='store_true', help='Full machine-readable diagnostics')
    parser.add_argument('--setup-collection', action='store_true', help='Preview approved feeds and catalogue candidates')
    parser.add_argument('--apply-collection', action='store_true', help='Register and enable approved discovery feeds')
    parser.add_argument('--approve-catalogue-feeds', action='store_true', help='Explicitly approve reviewed catalogue candidates for metadata discovery')
    parser.add_argument('--enable-existing', action='store_true', help='Explicitly re-enable previously disabled approved discovery watches')
    parser.add_argument('--retry-failed', action='store_true', help='Reset enabled failing regional watches for one immediate scheduler retry')
    args = parser.parse_args(argv)
    if (args.approve_catalogue_feeds or args.enable_existing) and not args.apply_collection:
        parser.error('Approval and re-enabling require --apply-collection')
    if args.enable_rest and not args.repair:
        parser.error('--enable-rest requires --repair')
    result = report(args.config_dir.expanduser().absolute(), data_home() / 'gobshite',
                    repair=args.repair, enable_rest=args.enable_rest,
                    setup=args.setup_collection or args.apply_collection,
                    apply_collection=args.apply_collection, approve_candidates=args.approve_catalogue_feeds,
                    enable_existing=args.enable_existing, retry_failed=args.retry_failed)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render_status(result))
    return 1 if any(c['status'] == 'error' for c in result['checks']) else 0


if __name__ == '__main__':
    raise SystemExit(main())
