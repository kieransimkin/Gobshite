"""Native daemon client: loopback by default, no third-party dependencies or proxies."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import time
from urllib.parse import urlencode
from uuid import uuid4

from .daemon import TERMINAL, valid_port, valid_token, PRIVATE_V4
from ipaddress import IPv4Address


class APIError(RuntimeError):
    def __init__(self, status, body):
        self.status, self.body = status, body
        super().__init__(f'Gobshite API returned HTTP {status}')


class DaemonClient:
    def __init__(self, *, host="127.0.0.1", port=8765, token=None, timeout=45):
        if not isinstance(host,str):
            raise ValueError("Expected literal IPv4 host")
        ip = IPv4Address(host)
        if str(ip) != "127.0.0.1" and not any(ip in net for net in PRIVATE_V4):
            raise ValueError("Client host must be loopback or RFC1918 IPv4")
        self.host = str(ip)
        self.port = valid_port(port)
        self.token = valid_token(token if token is not None else os.environ.get('GOBSHITE_API_TOKEN', ''))
        self.timeout = timeout

    def _request(self, method, path, data=None, *, binary=False):
        headers = {'Authorization': 'Bearer ' + self.token}
        if data is not None:
            headers['Content-Type'] = 'application/octet-stream' if binary else 'application/json'
            if not binary:
                data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8')
        conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            conn.request(method, path, body=data, headers=headers)
            response = conn.getresponse()
            body = response.read()
            if response.status >= 400:
                try:
                    error = json.loads(body)
                except ValueError:
                    error = None
                raise APIError(response.status, error)
            if response.getheader('Content-Type', '').startswith('application/json'):
                return json.loads(body)
            return body
        finally:
            conn.close()

    def health(self):
        return self._request('GET', '/health')

    def training_status(self):
        return self._request('GET', '/v1/training')

    def approve_qualification(self, ident, reviewer, note):
        return self._request('POST', '/v1/training/qualification/approve', {'id': ident, 'reviewer': reviewer, 'note': note})

    def training_settings(self, patch=None):
        return self._request('GET' if patch is None else 'POST', '/v1/training/settings', patch)

    def operations(self):
        return self._request('GET', '/v1/operations')

    def submit(self, operation, parameters=None, *, idempotency_key=None):
        # Retain the key yourself if retrying after an uncertain transport failure.
        return self._request('POST', '/v1/jobs', {'operation': operation, 'parameters': parameters or {},
                                                  'idempotency_key': idempotency_key or uuid4().hex})

    def job(self, job_id):
        return self._request('GET', '/v1/jobs/' + job_id)

    def jobs(self, *, after=0, limit=100):
        return self._request('GET', '/v1/jobs?' + urlencode({'after': after, 'limit': limit}))

    def wait(self, job_id, *, timeout=600, interval=.5):
        deadline = time.monotonic() + timeout
        while True:
            result = self.job(job_id)
            if result['status'] in TERMINAL:
                return result
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f'Job {job_id} still active; poll again, do not resubmit')
            time.sleep(min(interval, remaining))

    def result(self, job_id):
        return self._request('GET', '/v1/jobs/' + job_id + '/result')

    def logs(self, job_id, *, stream='stdout', offset=0, limit=65536):
        return self._request('GET', '/v1/jobs/' + job_id + '/logs?' + urlencode({'stream': stream, 'offset': offset, 'limit': limit}))

    def cancel(self, job_id):
        return self._request('DELETE', '/v1/jobs/' + job_id)

    def upload(self, relative_path, data: bytes):
        return self._request('PUT', '/v1/files?' + urlencode({'path': relative_path}), data, binary=True)

    def files(self, relative_path=None):
        return self._request('GET', '/v1/files' + ('?' + urlencode({'path': relative_path}) if relative_path is not None else ''))

    def shutdown(self):
        return self._request('POST', '/v1/shutdown', {})

    def geezers(self, dialect=None):
        return self._request('GET', '/v1/geezers' + ('?' + urlencode({'dialect': dialect}) if dialect else ''))

    def geezer_request(self, method, resource='', *, data=None, query=None):
        """Access contributor registry resources (operator token required)."""
        if resource and (not resource.startswith('/') or '?' in resource or '#' in resource):
            raise ValueError('Registry resource must be a relative resource path')
        return self._request(method, '/v1/geezers' + resource + ('?' + urlencode(query) if query else ''), data)
