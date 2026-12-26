"""Client-side continuous training controls; no automatic downloads."""
from __future__ import annotations

import json
from pathlib import Path
import time

from .say import connect
from .training_control import DEFAULTS


def run(args, *, client=None):
    client = client or connect(args)
    if args.training_command == 'status':
        print(json.dumps(client.training_status(), indent=2))
        return 0
    if args.training_command == 'configure':
        patch = json.loads(args.file.read_text(encoding='utf-8')) if args.file else {}
        if not isinstance(patch, dict):
            raise ValueError('Expected JSON settings object')
        patch.update({key: getattr(args, key) for key in DEFAULTS if getattr(args, key, None) is not None})
        if args.pin_cached:
            if 'revision' in patch:
                raise ValueError('Choose an explicit revision or --pin-cached')
            from huggingface_hub import snapshot_download
            model = patch.get('model') or client.training_settings()['model']
            revision = Path(snapshot_download(repo_id=model, local_files_only=True)).name
            patch['revision'] = revision
            patch['model'] = model
        if 'model' in patch and 'revision' not in patch:
            current = client.training_settings()
            if patch['model'] != current['model']:
                patch['revision'] = None
        print(json.dumps(client.training_settings(patch), indent=2))
        return 0
    if not 2 <= args.interval <= 3600:
        raise ValueError('Watch interval must be 2–3600 seconds')
    previous = None
    while True:
        status = client.training_status()
        if status != previous:
            print(json.dumps(status, indent=2), flush=True)
            previous = status
        time.sleep(args.interval)
