"""Offline OAuth lifecycle, account binding and deployment integration."""
import base64
import hashlib
import json
import os
import time
from urllib.parse import parse_qs, urlsplit

import pytest

from gobshite import xoauth
from gobshite.linux_service import install, bot_args, private_dir, write_atomic
from gobshite.xbot import main

pytestmark = pytest.mark.skipif(os.name != 'posix', reason='Managed OAuth uses POSIX private files')


def tokens(access='fixture-access', refresh='fixture-refresh', expires=3600):
    return {'token_type': 'bearer', 'access_token': access, 'refresh_token': refresh,
            'scope': ' '.join(xoauth.SCOPES), 'expires_in': expires}


def login(path, **kwargs):
    def receiver(url, redirect, state, **opts):
        q = parse_qs(urlsplit(url).query)
        assert q['state'] == [state] and q['code_challenge_method'] == ['S256']
        return 'fixture-code'
    args = dict(expected_username='Gobshite', client_id='fixture-id', client_secret='fixture-secret',
                receiver=receiver, exchange_tokens=lambda *a: tokens(), identify_account=lambda token: ('900','Gobshite'))
    return xoauth.login(path, **{**args, **kwargs})


def test_pkce_and_callback_exact_state():
    uri = xoauth.DEFAULT_REDIRECT
    url = xoauth.authorization_url('id', uri, 'state', 'verifier')
    q = parse_qs(urlsplit(url).query)
    assert q['code_challenge'] == [base64.urlsafe_b64encode(hashlib.sha256(b'verifier').digest()).decode().rstrip('=')]
    assert set(q['scope'][0].split()) == xoauth.SCOPES
    assert xoauth.callback_code(uri+'?state=state&code=code', uri, 'state') == 'code'
    for bad in (uri+'?state=wrong&code=code', uri+'?state=state&code=x&code=y',
                uri.replace('localhost','127.0.0.1')+'?state=state&code=code'):
        with pytest.raises(xoauth.OAuthError):
            xoauth.callback_code(bad, uri, 'state')
    with pytest.raises(xoauth.OAuthError):
        xoauth.redirect_parts('https://example.com/callback')


def test_login_binds_account_and_never_overwrites_wrong_account(owned_tmp):
    path = owned_tmp/'private'/'x-oauth.json'
    report = login(path)
    assert report['account_id'] == '900' and report['username'] == 'Gobshite'
    assert 'fixture-' not in str(report)
    assert path.stat().st_mode & 0o777 == 0o600
    original = path.read_bytes()
    with pytest.raises(xoauth.OAuthError, match='intended bot'):
        login(path, identify_account=lambda token: ('901','Wrong'))
    assert path.read_bytes() == original
    with pytest.raises(xoauth.OAuthError, match='different'):
        xoauth.ManagedToken(path, '901')
    path.chmod(0o644)
    with pytest.raises(xoauth.OAuthError):
        xoauth.load_credentials(path)


def test_refresh_rotation_and_reload(owned_tmp):
    path = owned_tmp/'private'/'x-oauth.json'
    login(path)
    doc = xoauth.load_credentials(path)
    now = doc['expires_at'] - 30
    calls = []
    def exchange(cid, secret, payload):
        calls.append(payload)
        assert xoauth.load_credentials(path)['refresh_pending'] is True
        return tokens('rotated-access','rotated-refresh')
    source = xoauth.ManagedToken(path, '900', clock=lambda: now, exchange_tokens=exchange)
    assert source() == 'rotated-access'
    assert source() == 'rotated-access'
    assert calls == [{'grant_type':'refresh_token','refresh_token':'fixture-refresh'}]
    assert xoauth.load_credentials(path)['refresh_token'] == 'rotated-refresh'
    assert xoauth.ManagedToken(path,'900',clock=lambda:now)() == 'rotated-access'


def test_refresh_uncertain_blocks_retry_and_429_recovers(owned_tmp):
    path = owned_tmp/'private'/'x-oauth.json'
    login(path)
    now = xoauth.load_credentials(path)['expires_at']
    def rate(*a): raise xoauth.OAuthRetry(60)
    with pytest.raises(xoauth.OAuthRetry):
        xoauth.ManagedToken(path,'900',clock=lambda:now,exchange_tokens=rate)()
    assert not xoauth.load_credentials(path)['refresh_pending']
    def lost(*a): raise OSError('response lost')
    with pytest.raises(xoauth.ReauthenticationRequired):
        xoauth.ManagedToken(path,'900',clock=lambda:now,exchange_tokens=lost)()
    assert xoauth.status(path)['status'] == 'reauthentication-required'
    with pytest.raises(xoauth.ReauthenticationRequired):
        xoauth.ManagedToken(path,'900')
    login(path)
    assert xoauth.status(path)['status']=='ready'


def test_missing_scopes_rejected(owned_tmp):
    path = owned_tmp/'private'/'x-oauth.json'
    with pytest.raises(xoauth.ReauthenticationRequired):
        login(path, exchange_tokens=lambda *a: {**tokens(),'scope':'tweet.read'})
    assert not path.exists()


def test_service_configure_managed_and_status(owned_tmp, capsys):
    import sys
    if sys.platform != 'linux': pytest.skip('Linux service integration')
    config, data, units = [owned_tmp/x for x in ('config','data','units')]
    install(config,data,units, __import__('pathlib').Path(sys.executable))
    path = config/'x-oauth.json'
    login(path, configure_service=True)
    args, env = bot_args(config,data,8765)
    assert env == {'GOBSHITE_XBOT_OAUTH_FILE':str(path)} and '--live' not in args
    assert json.loads((config/'xbot.json').read_text())['account_id']=='900'
    assert main(['--oauth-file',str(path),'auth-status'])==0
    assert 'fixture-' not in capsys.readouterr().out


def test_login_requires_explicit_read_permission(capsys):
    assert main(['login','--username','Gobshite'])==1
    assert 'authorize API reads' in capsys.readouterr().err
