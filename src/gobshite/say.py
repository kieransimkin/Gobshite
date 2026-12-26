"""Local CLI for the existing authenticated resident rewrite service."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from uuid import uuid4

from .client import DaemonClient
from .daemon import workspace_identity
from .workbench import request


def connect(args):
    from .linux_service import config_home, private_text
    config = args.config_dir or config_home() / 'gobshite'
    token = os.environ.get('GOBSHITE_API_TOKEN')
    port = args.port
    root = None
    if sys.platform == 'linux':
        try:
            rest = json.loads(private_text(config / 'rest.json'))
        except FileNotFoundError:
            rest = {}
        if port is None:
            port = rest.get('port')
            if rest.get('workspace'):
                root = Path(rest['workspace'])
        if token is None:
            token = private_text(config / 'api-token').strip()
    client = DaemonClient(port=8765 if port is None else port, token=token, timeout=10)
    if root is not None:
        health = client.health()
        if health.get('workspace_id') != workspace_identity(root) or health.get('api_version') != 1:
            raise ValueError('Wrong or incompatible daemon on configured port')
    return client


def run(args, style, *, client=None):
    if not 1 <= args.timeout <= 86400:
        raise ValueError('Timeout must be 1–86400 seconds')
    inputs = sum((args.source is not None, args.text is not None, args.file is not None, args.stdin))
    if args.job and inputs:
        raise ValueError('--job resumes an existing job; do not supply input text')
    if inputs > 1:
        raise ValueError('Choose positional text, --text, --file or --stdin')
    if args.job and args.request_id:
        raise ValueError('--request-id is only for new submissions')
    if not args.job:
        if args.source is not None:
            source = args.source
        elif args.text is not None:
            source = args.text
        elif args.file is not None:
            source = args.file.read_text(encoding='utf-8-sig')
        elif args.stdin or not sys.stdin.isatty():
            source = sys.stdin.read()
        else:
            raise ValueError('Supply text, --file or pipe text on stdin')
        params = {'source': source, 'style': style.to_dict(), 'candidates': args.candidates, 'lyrics': args.lyrics}
        request(params)  # validate against the daemon's native request schema
    client = client or connect(args)
    if args.job:
        job_id = args.job
        if len(job_id) != 32 or any(c not in '0123456789abcdef' for c in job_id):
            raise ValueError('Expected a daemon job ID')
        state = client.job(job_id)
        if state.get('operation') != 'rewrite':
            raise ValueError('Not a native rewrite job')
    else:
        request_id = args.request_id or uuid4().hex
        print('Request key: ' + request_id, file=sys.stderr, flush=True)
        job_id = client.submit('rewrite', params, idempotency_key=request_id)['id']
    print('Job: ' + job_id, file=sys.stderr, flush=True)
    try:
        state = client.wait(job_id, timeout=args.timeout)
    except TimeoutError:
        print('Job still active; resume with gobshite say --job ' + job_id, file=sys.stderr)
        return 1
    if state['status'] not in ('succeeded', 'completed_with_issues'):
        print('Rewrite ' + state['status'] + '; inspect daemon job ' + job_id, file=sys.stderr)
        return 1
    value = client.result(job_id)['value']
    candidates = value['candidates']
    passing = [c for c in candidates if c['validation']['passed']]
    if args.json:
        print(json.dumps(value, ensure_ascii=False, indent=2))
    elif args.all:
        for i, candidate in enumerate(candidates, 1):
            if candidate['validation']['passed']:
                print(f'[{i}] {candidate["output"]}')
    elif passing:
        print(passing[0]['output'])
    if not passing:
        print('No structurally valid candidate; resume with --job ' + job_id + ' --json to inspect', file=sys.stderr)
    return 0 if passing else 2
