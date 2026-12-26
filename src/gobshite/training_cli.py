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
    if args.training_command == 'intake':
        status = client.training_status()
        print(json.dumps({'enabled':status['settings'].get('intake_enabled',False),
                          'intake':status.get('intake'),
                          'regional':client.geezer_request('GET','/intake/regional/status'),
                          'publications':client.geezer_request('GET','/intake/regional/episodes',
                                          query={'after':args.after,'limit':args.limit})},indent=2))
        return 0
    if args.training_command == 'neutral-work':
        if not 1 <= args.limit <= 100 or args.after < 0:
            raise ValueError('Invalid neutral work pagination')
        if args.sample:
            result = client.geezer_request('GET','/intake/pair-proposals',
                                           query={'sample_id':args.sample,'limit':args.limit})
        else:
            query = {'after':args.after,'limit':args.limit}
            if args.dialect is not None:
                query['dialect'] = args.dialect
            result = client.geezer_request('GET','/intake/pair-queue',query=query)
            if args.submit and result['samples']:
                from .training_control import digest
                row = result['samples'][0]
                ref = {k:row[k] for k in ('id','revision')}
                # Use the scheduler's exact idempotency identity. No extra
                # batch of duplicate work or rights inference from corpus leads.
                job = client.submit('geezer-propose-pairs',{'samples':[ref]},
                                    idempotency_key='regional-pair:'+digest(ref))
                result = {'submitted':job,'sample':ref,'next_after':result['next_after']}
        print(json.dumps(result,indent=2))
        return 0
    if args.training_command == 'approve':
        print(json.dumps(client.approve_qualification(args.qualification_id, args.reviewer, args.note), indent=2))
        return 0
    if args.training_command == 'pin-serving':
        cfg = client.training_settings()
        current = client.health()['default_model']
        if (not cfg['revision'] or current['adapter'] or current['model'] != cfg['model']
                or current['device'] != cfg['device'] or current['quantize'] != cfg['qlora']):
            raise ValueError('Pinning requires an unadapted compatible serving model and an exact training revision')
        if current['revision'] == cfg['revision']:
            print('Serving base already pinned')
            return 0
        if current['revision']:
            raise ValueError('Refusing to replace a different pinned serving revision')
        job = client.submit('model-load', {'model': {'revision': cfg['revision'], 'download': False}})
        print(json.dumps(job, indent=2), flush=True)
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
