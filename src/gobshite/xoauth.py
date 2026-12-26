"""Operator-owned X OAuth 2.0 PKCE login and durable rotating credentials.

Only fixed official HTTPS endpoints are used. No network on import, no token
in arguments, logs or the Gobshite model service. Managed storage is POSIX-only
(private file mode/ownership checks); legacy token files remain available.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
from getpass import getpass
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import math
import os
from pathlib import Path
import secrets
import stat
import time
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

SCOPES = frozenset(('tweet.read', 'tweet.write', 'users.read', 'offline.access'))
DEFAULT_REDIRECT = 'http://localhost:8080/callback'
VERSION = 1
MAX_RESPONSE = 65536


class OAuthError(RuntimeError):
    """Sanitised authentication error, never contains a provider response."""


class ReauthenticationRequired(OAuthError):
    pass


class OAuthRetry(OAuthError):
    def __init__(self, delay):
        self.delay = delay
        super().__init__('X OAuth rate limited; retry later')


def default_path():
    home = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return home.expanduser().absolute() / 'gobshite' / 'x-oauth.json'


def require_posix():
    if os.name != 'posix':
        raise OAuthError('Managed OAuth credentials require POSIX private-file permissions; use the legacy token-file option on Windows')


def secret_text(value):
    if not isinstance(value, str) or not 0 < len(value) <= 8192 or any(not 33 <= ord(c) <= 126 for c in value):
        raise OAuthError('Missing or invalid OAuth credential')
    return value


def redirect_parts(uri):
    try:
        p = urlsplit(uri)
        port = p.port
        if (p.scheme != 'http' or p.hostname not in ('localhost', '127.0.0.1')
                or p.netloc != f'{p.hostname}:{port}' or not port or p.path != '/callback'
                or p.query or p.fragment or p.username or p.password):
            raise ValueError
    except (TypeError, ValueError):
        raise OAuthError('Register an exact HTTP loopback callback, e.g. http://localhost:8080/callback') from None
    return p


def authorization_url(client_id, redirect_uri, state, verifier):
    secret_text(client_id)
    redirect_parts(redirect_uri)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).decode().rstrip('=')
    return 'https://x.com/i/oauth2/authorize?' + urlencode({
        'response_type': 'code', 'client_id': client_id, 'redirect_uri': redirect_uri,
        'scope': ' '.join(sorted(SCOPES)), 'state': state,
        'code_challenge': challenge, 'code_challenge_method': 'S256',
    })


def callback_code(uri, redirect_uri, state):
    """Validate the exact callback and one-time CSRF state, including headless mode."""
    expected = redirect_parts(redirect_uri)
    try:
        actual = urlsplit(uri)
        if len(uri) > 16384 or (actual.scheme, actual.netloc, actual.path) != (expected.scheme, expected.netloc, expected.path) or actual.fragment:
            raise ValueError
        q = parse_qs(actual.query, strict_parsing=True, keep_blank_values=True, max_num_fields=20)
        if len(q.get('state', [])) != 1 or not secrets.compare_digest(q['state'][0].encode(), state.encode()):
            raise ValueError
        if 'error' in q and 'code' not in q:
            raise PermissionError('X authorization was denied')
        if len(q.get('code', [])) != 1 or 'error' in q:
            raise ValueError
        return secret_text(q['code'][0])
    except (ValueError, OAuthError):
        raise OAuthError('Invalid OAuth callback or state; no credentials saved') from None


def receive_callback(url, redirect_uri, state, *, timeout=300, headless=False, open_browser=webbrowser.open):
    if headless:
        print('Open this URL in your browser, sign in as the bot, then copy the full resulting callback URL:')
        print(url, flush=True)
        return callback_code(getpass('Callback URL (hidden): '), redirect_uri, state)
    parts = redirect_parts(redirect_uri)
    result = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Never log the authorization code or state in the URL.

        def do_GET(self):
            if self.headers.get('Host') != parts.netloc or not self.path.startswith('/callback?'):
                self.respond(400, 'Invalid callback.')
                return
            try:
                code = callback_code(f'{parts.scheme}://{parts.netloc}{self.path}', redirect_uri, state)
            except PermissionError:
                result['denied'] = True
                self.respond(400, 'Authorization denied. Return to your terminal.')
            except OAuthError:
                self.respond(400, 'Invalid callback. Continue with the original authorization request.')
            else:
                result['code'] = code
                self.respond(200, 'Authorization received. Return to your terminal. You can close this tab.')

        def respond(self, status, message):
            body = message.encode()
            self.send_response(status)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def setup(self):
            self.request.settimeout(3)
            super().setup()

    with HTTPServer(('127.0.0.1', parts.port), Handler) as server:
        server.timeout = .5
        print('Open this authorization URL (SSH: forward the callback port to this host):')
        print(url, flush=True)
        try:
            open_browser(url)
        except (OSError, webbrowser.Error):
            pass  # Printed URL can still be opened manually or via SSH forwarding.
        deadline = time.monotonic() + timeout
        while not result and time.monotonic() < deadline:
            server.handle_request()
    if result.get('denied'):
        raise PermissionError('X authorization was denied')
    if 'code' not in result:
        raise OAuthError('OAuth callback timed out; retry login or use --headless')
    return result['code']


def request_json(method, path, headers, body=None):
    """Bounded TLS request; no redirects, proxies or retries, no raw errors."""
    conn = http.client.HTTPSConnection('api.x.com', timeout=20)
    try:
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        if response.status == 429:
            raw = response.getheader('Retry-After', '')
            raise OAuthRetry(min(3600, max(60, int(raw))) if raw.isdecimal() and len(raw) <= 10 else 60)
        if response.status != 200:
            if response.status in (400, 401, 403):
                raise ReauthenticationRequired(f'X rejected OAuth authentication (HTTP {response.status}); sign in again or check the app configuration')
            raise OAuthError(f'X OAuth request failed (HTTP {response.status})')
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise OAuthError('Oversized OAuth response')
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError
        return value
    except (OSError, http.client.HTTPException, ValueError):
        raise OAuthError('X OAuth transport or response failed') from None
    finally:
        conn.close()


def exchange(client_id, client_secret, fields):
    headers = {'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json', 'User-Agent': 'Gobshite-XBot/0.1'}
    fields = {**fields, 'client_id': secret_text(client_id)}
    if client_secret is not None:
        basic = base64.b64encode((client_id + ':' + secret_text(client_secret)).encode('ascii')).decode('ascii')
        headers['Authorization'] = 'Basic ' + basic
    return request_json('POST', '/2/oauth2/token', headers, urlencode(fields).encode('ascii'))


def identify(token):
    result = request_json('GET', '/2/users/me?user.fields=protected', {'Authorization': 'Bearer ' + secret_text(token), 'Accept': 'application/json'})
    from .xbot import numeric_id, username
    try:
        data = result['data']
        if data.get('protected') is not False:
            raise ValueError
        return numeric_id(data['id']), username(data['username'])
    except (ValueError, KeyError, AttributeError, TypeError):
        raise OAuthError('Token does not identify a public X account') from None


def token_fields(response, old=None, *, now=None):
    """Accept only full user grants and finite lifetimes; keep rotated refresh token."""
    now = time.time() if now is None else now
    if not isinstance(response, dict) or str(response.get('token_type', '')).lower() != 'bearer':
        raise OAuthError('Invalid X OAuth token type')
    access = secret_text(response.get('access_token'))
    refresh = secret_text(response.get('refresh_token', old.get('refresh_token') if old else None))
    scope = response.get('scope', ' '.join(old['scopes']) if old else '')
    if not isinstance(scope, str) or not SCOPES.issubset(scope.split()):
        raise ReauthenticationRequired('X did not grant the required bot and offline-access scopes')
    expires = response.get('expires_in')
    if type(expires) is not int or not 1 <= expires <= 365 * 86400:
        raise OAuthError('Invalid X OAuth token expiry')
    return {'access_token': access, 'refresh_token': refresh, 'scopes': sorted(set(scope.split())),
            'expires_at': now + expires, 'refresh_pending': False}


@contextmanager
def credential_lock(path):
    require_posix()
    from .linux_service import private_dir
    import fcntl
    private_dir(path.parent)
    lock = path.with_suffix(path.suffix + '.lock')
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise OAuthError('OAuth lock is not an owned private file')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise OAuthError('OAuth credential is busy; stop the bot before logging in') from None
        yield
    finally:
        os.close(fd)


def load_credentials(path, account_id=None):
    require_posix()
    from .linux_service import private_text, private_dir
    from .xbot import numeric_id, username
    private_dir(path.parent)
    try:
        doc = json.loads(private_text(path))
        keys = {'version', 'account_id', 'username', 'client_id', 'client_secret', 'redirect_uri',
                'access_token', 'refresh_token', 'scopes', 'expires_at', 'refresh_pending'}
        if not isinstance(doc, dict) or set(doc) != keys or doc['version'] != VERSION:
            raise ValueError
        numeric_id(doc['account_id']); username(doc['username']); redirect_parts(doc['redirect_uri'])
        for key in ('client_id', 'access_token', 'refresh_token'):
            secret_text(doc[key])
        if doc['client_secret'] is not None:
            secret_text(doc['client_secret'])
        if (not isinstance(doc['scopes'], list) or not all(isinstance(s, str) for s in doc['scopes'])
                or not SCOPES.issubset(doc['scopes']) or type(doc['expires_at']) not in (int, float)
                or not math.isfinite(doc['expires_at']) or doc['expires_at'] <= 0
                or type(doc['refresh_pending']) is not bool):
            raise ValueError
    except (ValueError, TypeError, KeyError, OAuthError):
        raise OAuthError('Invalid or insecure managed OAuth file; sign in again after inspecting its permissions') from None
    if account_id is not None and doc['account_id'] != account_id:
        raise OAuthError('OAuth credential belongs to a different X account')
    return doc


def save_credentials(path, doc):
    from .linux_service import write_atomic
    write_atomic(path, json.dumps(doc, indent=2, allow_nan=False) + '\n')
    # Flush directory metadata after the atomic replacement as well as contents.
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def status(path, account_id=None):
    doc = load_credentials(path, account_id)
    return {'account_id': doc['account_id'], 'username': doc['username'], 'scopes': doc['scopes'],
            'expires_at': doc['expires_at'], 'status': 'reauthentication-required' if doc['refresh_pending'] else
            ('refresh-due' if doc['expires_at'] <= time.time() + 120 else 'ready')}


class ManagedToken:
    def __init__(self, path, account_id, *, clock=time.time, exchange_tokens=exchange):
        self.path, self.account_id = Path(path), account_id
        self.clock, self.exchange_tokens = clock, exchange_tokens
        # Fail early for the wrong account or corrupt permissions.
        doc = load_credentials(self.path, account_id)
        if doc['refresh_pending']:
            raise ReauthenticationRequired('Previous refresh outcome uncertain; sign in again')

    def __call__(self):
        with credential_lock(self.path):
            doc = load_credentials(self.path, self.account_id)
            if doc['refresh_pending']:
                raise ReauthenticationRequired('Previous refresh outcome uncertain; sign in again')
            if self.clock() + 120 < doc['expires_at']:
                return doc['access_token']
            # A refresh token may be single-use. Persist the in-flight marker
            # before crossing the network boundary; don't repeat an ambiguous
            # rotation after a crash, response loss or failed durable write.
            save_credentials(self.path, {**doc, 'refresh_pending': True})
            try:
                response = self.exchange_tokens(doc['client_id'], doc['client_secret'], {
                    'grant_type': 'refresh_token', 'refresh_token': doc['refresh_token']})
                fields = token_fields(response, doc, now=self.clock())
            except OAuthRetry:
                # 429 is an explicit rejection, not a successful rotation.
                save_credentials(self.path, doc)
                raise
            except (OAuthError, OSError, ValueError):
                raise ReauthenticationRequired('Refresh failed or outcome uncertain; sign in again') from None
            save_credentials(self.path, {**doc, **fields})
            return fields['access_token']


def login(path, *, expected_username, account_id=None, client_id, client_secret,
          redirect_uri=DEFAULT_REDIRECT, headless=False, configure_service=False,
          receiver=receive_callback, exchange_tokens=exchange, identify_account=identify):
    """Obtain a grant interactively; pin it to the intended public bot account."""
    require_posix()
    from .linux_service import private_dir, private_text, write_atomic
    from .xbot import numeric_id, username
    username(expected_username)
    redirect_parts(redirect_uri)
    secret_text(client_id)
    if client_secret is not None:
        secret_text(client_secret)
    private_dir(path.parent)
    config_path = path.parent / 'xbot.json'
    if configure_service and path.name != 'x-oauth.json':
        raise OAuthError('Service setup requires the managed x-oauth.json filename')
    with credential_lock(path):
        if path.exists() or path.is_symlink():
            old = load_credentials(path)
            if account_id is not None and old['account_id'] != account_id:
                raise OAuthError('Existing credentials belong to a different account; do not replace them')
            account_id = old['account_id']
        config = None
        if configure_service:
            try:
                config = json.loads(private_text(config_path))
                if not isinstance(config, dict) or 'account_id' not in config or 'allow_api_reads' not in config:
                    raise ValueError
                if config['account_id'] is not None:
                    configured = numeric_id(config['account_id'])
                    if account_id is not None and configured != account_id:
                        raise OAuthError('Service and OAuth account IDs disagree')
                    account_id = configured
            except (OSError, ValueError, TypeError):
                raise OAuthError('Install the Linux services first, and check xbot.json permissions/configuration') from None
        if account_id is not None:
            numeric_id(account_id)
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        code = receiver(authorization_url(client_id, redirect_uri, state, verifier), redirect_uri, state, headless=headless)
        fields = token_fields(exchange_tokens(client_id, client_secret, {
            'grant_type': 'authorization_code', 'code': secret_text(code), 'redirect_uri': redirect_uri,
            'code_verifier': verifier}))
        actual_id, handle = identify_account(fields['access_token'])
        if handle.casefold() != expected_username.casefold() or (account_id is not None and actual_id != account_id):
            raise OAuthError('Authorized account is not the intended bot; existing credentials were not replaced')
        if config is not None and json.loads(private_text(config_path)) != config:
            raise OAuthError('Service configuration changed during login; retry after reviewing it')
        save_credentials(path, {'version': VERSION, 'account_id': actual_id, 'username': handle,
            'client_id': client_id, 'client_secret': client_secret, 'redirect_uri': redirect_uri, **fields})
        if config is not None:
            # Explicit --configure-service plus --allow-api-reads is permission
            # to set up reads; never change live mode, approval or journal.
            write_atomic(config_path, json.dumps({**config, 'account_id': actual_id, 'allow_api_reads': True}, indent=2) + '\n')
    return status(path, actual_id)
