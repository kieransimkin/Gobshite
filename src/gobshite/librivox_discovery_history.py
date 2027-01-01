"""Private helpers for pinned discovery backlog and completed-batch feedback."""
from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from . import librivox_reader_discovery as discovery
from . import librivox_reader_priority as priority
require=manager.require


def validate_retained_state(cfg,obj):
    backlog=obj['backlog']
    if backlog is not None:
        require(isinstance(backlog,dict) and set(backlog)=={'scan_attempt','scan_sha256','remaining'}
                and type(backlog['scan_attempt']) is int and 1<=backlog['scan_attempt']<=obj['attempts']
                and isinstance(backlog['remaining'],list) and 1<=len(backlog['remaining'])<=cfg['scan_pages']
                and all(isinstance(pin,str) and cv.HEX.fullmatch(pin) for pin in backlog['remaining'])
                and len(set(backlog['remaining']))==len(backlog['remaining']),
                'Invalid retained discovery backlog')
        manager.pending.pin(backlog['scan_sha256'])
    ledger=obj['completed_batches']
    require(isinstance(ledger,list) and len(ledger)<=cfg['max_runs'],'Invalid completed discovery history')
    last=0
    for item in ledger:
        require(isinstance(item,dict) and set(item)=={'attempt','batch_sha256'}
                and type(item['attempt']) is int and last<item['attempt']<=obj['attempts'],
                'Invalid completed discovery attempt')
        manager.pending.pin(item['batch_sha256'])
        last=item['attempt']
    if obj['status'] in ('running','blocked'):
        require(last<obj['attempts'],'Unfinished attempt cannot supply feedback')


def completed_yield_sources(cfg,reservation):
    from .librivox_discovery_schedule import run_path,verify_batch
    result=[]
    for item in reservation['completed_batches']:
        root=run_path(cfg,item['attempt'])
        batch=verify_batch(root,batch_sha256=item['batch_sha256'])
        rows=batch.get('plans')
        require(isinstance(rows,list) and len(rows)<=manager.MAX_READER_PLAN_PAGES,
                'Invalid historical discovery plans')
        seen=set()
        scan_pin=manager.pending.pin(batch['scan_sha256'])
        for row in rows:
            require(isinstance(row,dict) and type(row.get('offset')) is int,
                    'Invalid historical plan summary')
            discovery.query(row['offset'],1)
            ident=f"reader-{scan_pin[:16]}-{row['offset']:07d}"
            require(row['id']==ident and ident not in seen,'Invalid historical plan ID')
            seen.add(ident)
            entry={'directory':str(manager.canonical(root/'plans'/ident,directory=True)),
                   'plan_sha256':manager.pending.pin(row['plan_sha256'])}
            plan=manager.reader_plan(entry)
            require(plan['catalogue_sha256']==row['catalogue_sha256']
                    and plan['offset']==row['offset']
                    and len(plan['source_rows'])==row['verified_originals']
                    and plan['original_bytes']==row['original_bytes'],
                    'Historical discovery plan differs')
            result.append(entry)
    return result


def retained_scan(cfg,reservation):
    from .librivox_discovery_schedule import run_path
    backlog=reservation['backlog']
    origin=backlog['scan_attempt'] if backlog else reservation['attempts']
    return origin,run_path(cfg,origin)/'scan'


def remaining_pages(cfg,reservation,current,scan_root,scan_pin,batch_root,batch):
    eligible,_=priority.replay(scan_root,scan_sha256=scan_pin,count=cfg['candidate_count'])
    by_digest={p['response_sha256']:p for p in eligible}
    backlog=reservation['backlog']
    allowed=set(backlog['remaining']) if backlog else set(by_digest)
    require(allowed<=set(by_digest),'Backlog page is not in retained scan')
    raw=priority.bounded_bytes(batch_root/'plans','ranking.json',priority.MAX_MANIFEST)
    require(cv.sha(raw)==batch['ranking_sha256'],'Retained ranking digest differs')
    ranking=cv.read_json(batch_root/'plans'/'ranking.json',priority.MAX_MANIFEST)
    require(ranking['scan_sha256']==scan_pin
            and ranking['managed_inventory_sha256']==current['inventory_sha256']
            and ranking['count_per_plan']==cfg['candidate_count']
            and batch['max_pages']==cfg['plan_pages'],'Retained ranking binding differs')
    ranked=ranking['ranked_pages']
    require(isinstance(ranked,list) and len(ranked)==len(allowed)
            and {p['response_sha256'] for p in ranked}==allowed,'Retained ranked page scope differs')
    for page in ranked:
        require(all(page.get(k)==v for k,v in by_digest[page['response_sha256']].items()),
                'Ranked page differs from retained scan')
    existing={manager.reader_plan(entry)['catalogue_sha256'] for entry in current['entries'].values()
              if entry['kind']=='librivox-reader-source'}
    pending=[p['response_sha256'] for p in ranked if p['response_sha256'] not in existing]
    attempted=[p['catalogue_sha256'] for p in batch['plans']]
    require(attempted==pending[:cfg['plan_pages']],'Retained batch page sequence differs')
    for row in batch['plans']:
        ident=f"reader-{scan_pin[:16]}-{row['offset']:07d}"
        require(row['id']==ident,'Invalid retained plan ID')
        plan=manager.reader_plan({'directory':batch_root/'plans'/ident,'plan_sha256':row['plan_sha256']})
        require(plan['catalogue_sha256']==row['catalogue_sha256']
                and len(plan['source_rows'])==row['verified_originals'],
                'Retained plan summary differs')
    return pending[len(attempted):]
