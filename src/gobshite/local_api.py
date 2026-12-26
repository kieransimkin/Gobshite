"""Small authenticated, loopback-only integration API. No hosted routing or CORS."""
from __future__ import annotations

import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

from .workbench import ModelSettings, Session, request

MAX_BODY = 256 * 1024


def make_server(settings: ModelSettings, *, token: str, port: int = 8765,
                session: Session | None = None) -> HTTPServer:
    if not isinstance(token, str) or not 32 <= len(token) <= 256 or not token.isascii() or any(not 33 <= ord(c) <= 126 for c in token):
        raise ValueError('Set GOBSHITE_API_TOKEN to a random ASCII secret of at least 32 characters')
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError('Invalid port')
    session = session or Session()
    expected = ('Bearer ' + token).encode('ascii')

    class Handler(BaseHTTPRequestHandler):
        server_version = 'GobshiteLocal/1'
        sys_version = ''

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, *_args):
            pass  # Do not log request URLs, text, headers or provider secrets.

        def reply(self, status, value):
            encoded = json.dumps(value, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(encoded)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.write(encoded)
            self.close_connection = True

        def authorised(self):
            # No browser origins and no DNS rebinding host names. The service is
            # for native clients; never expose it via port forwarding/proxies.
            if (self.headers.get_all('Host') != [f'127.0.0.1:{self.server.server_port}']
                    or self.headers.get('Origin') is not None):
                self.reply(403, {'error': 'loopback native clients only'})
                return False
            auth = self.headers.get_all('Authorization')
            if not auth or len(auth) != 1 or not hmac.compare_digest(auth[0].encode('utf-8'), expected):
                self.reply(401, {'error': 'unauthorised'})
                return False
            return True

        def do_GET(self):
            if self.authorised():
                if self.path == '/health':
                    self.reply(200, {'status': 'ready', 'model_loaded': session.backend is not None, 'local_only': True})
                else:
                    self.reply(404, {'error': 'not found'})

        def do_POST(self):
            if not self.authorised():
                return
            if self.path != '/v1/rewrite':
                self.reply(404, {'error': 'not found'})
                return
            if self.headers.get('Transfer-Encoding') is not None or self.headers.get_all('Content-Type') is None or len(self.headers.get_all('Content-Type')) != 1 or self.headers.get_content_type() != 'application/json':
                self.reply(415, {'error': 'application/json with Content-Length required'})
                return
            lengths = self.headers.get_all('Content-Length') or []
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit() or len(lengths[0]) > 9:
                self.reply(400, {'error': 'invalid Content-Length'})
                return
            length = int(lengths[0])
            if not 0 < length <= MAX_BODY:
                self.reply(413, {'error': 'body exceeds allowed size'})
                return
            try:
                body = self.rfile.read(length)
                if len(body) != length:
                    raise ValueError('incomplete body')
                data = json.loads(body.decode('utf-8'))
                request(data)  # preflight before loading the model
            except (ValueError, TypeError, UnicodeError, TimeoutError, RecursionError):
                self.reply(400, {'error': 'invalid rewrite request'})
                return
            try:
                result = session.run(settings, data)
            except Exception:
                # Never expose local paths, input, weights or traceback remotely.
                self.reply(500, {'error': 'local model generation failed; inspect the local runtime'})
                return
            self.reply(200, result)

    return HTTPServer(('127.0.0.1', port), Handler)


def serve(settings: ModelSettings, *, port: int = 8765, session: Session | None = None):
    token = os.environ.get('GOBSHITE_API_TOKEN', '')
    with make_server(settings, token=token, port=port, session=session) as server:
        print(f'Gobshite local API listening on http://127.0.0.1:{server.server_port} (Ctrl+C to stop)', flush=True)
        server.serve_forever()
