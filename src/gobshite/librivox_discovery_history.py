"""Private helpers for pinned discovery backlog and completed-batch feedback."""
from pathlib import Path
import json
from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from . import librivox_reader_discovery as discovery
from . import librivox_reader_priority as priority
require=manager.require


def validate_retained_state(cfg,obj):
    backlog=obj['backlog']
    if backlog is not None:
        require(isinstance(backlog,dict) and set(backlog) in ({'scan_attempt','scan_sha256','remaining'},
                    {'scan_attempt','scan_sha256','remaining','combined'},
                    {'scan_attempt','scan_sha256','remaining','combined','historical_revisit'})
                and ('historical_revisit' not in backlog or
                     (backlog['historical_revisit'] is True and backlog['combined'] is True))
                and type(backlog.get('combined',False)) is bool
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
        require(isinstance(item,dict) and set(item) in ({'attempt','batch_sha256'},
                    {'attempt','batch_sha256','demonstration_proposals_sha256'})
                and type(item['attempt']) is int and last<item['attempt']<=obj['attempts'],
                'Invalid completed discovery attempt')
        manager.pending.pin(item['batch_sha256'])
        if 'demonstration_proposals_sha256' in item:
            manager.pending.pin(item['demonstration_proposals_sha256'])
        last=item['attempt']
    if obj['status'] in ('running','blocked'):
        require(last<obj['attempts'],'Unfinished attempt cannot supply feedback')


def completed_yield_sources(cfg,reservation):
    from .librivox_discovery_schedule import run_path,verify_batch
    result=[]
    for item in reservation['completed_batches']:
        root=run_path(cfg,item['attempt'])
        batch=verify_batch(root,batch_sha256=item['batch_sha256'])
        if 'demonstration_proposals_sha256' in item:
            verify_demo_proposals(root,batch,item['demonstration_proposals_sha256'])
        ranking_raw=priority.bounded_bytes(root/'plans','ranking.json',priority.MAX_MANIFEST)
        require(cv.sha(ranking_raw)==batch['ranking_sha256'],'Historical ranking digest differs')
        ranking=json.loads(ranking_raw,object_pairs_hook=discovery.unique)
        require(ranking['schema'] in priority.RANKING_SCHEMAS,'Unknown historical ranking policy')
        rows=batch.get('plans')
        require(isinstance(rows,list) and len(rows)<=manager.MAX_READER_PLAN_PAGES,
                'Invalid historical discovery plans')
        seen=set()
        scan_pin=manager.pending.pin(batch['scan_sha256'])
        for row in rows:
            require(isinstance(row,dict) and type(row.get('offset')) is int,
                    'Invalid historical plan summary')
            discovery.query(row['offset'],1)
            ident=priority.source_id(scan_pin,row['offset'],ranking['schema'])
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


def historical_revisit(cfg,state,entries):
    """Select one committed retained scan with unattempted expanded-reader pages.

    Scan only the bounded ledger of this schedule, never arbitrary directories.
    Do not repeat a page already attempted under the combined policy, including
    empty attempts, or covered by a registered v6 plan.
    """
    from .librivox_discovery_schedule import run_path,verify_batch
    from . import librivox_reader_acquisition as reader
    from . import librivox_expanded_readers as extra
    require(state['backlog'] is None,'Drain existing backlog before historical revisit')
    covered=priority.covered_pages([manager.reader_plan(e) for e in entries.values()
                if e['kind']=='librivox-reader-source'],priority.REVISIT_SCHEMA)
    completed=[]
    attempted=set()
    for item in state['completed_batches']:
        root=run_path(cfg,item['attempt'])
        batch=verify_batch(root,batch_sha256=item['batch_sha256'])
        raw=priority.bounded_bytes(root/'plans','ranking.json',priority.MAX_MANIFEST)
        require(cv.sha(raw)==batch['ranking_sha256'],'Historical ranking digest differs')
        ranking=json.loads(raw,object_pairs_hook=discovery.unique)
        require(ranking['schema'] in priority.RANKING_SCHEMAS
                and ranking['scan_sha256']==batch['scan_sha256'],'Historical ranking binding differs')
        if ranking['schema'] in (priority.COMBINED_SCHEMA,priority.REVISIT_SCHEMA):
            attempted.update(row['catalogue_sha256'] for row in batch['plans'])
        scan=root/'scan'
        if scan.exists() or scan.is_symlink() or scan.is_junction():
            scan=manager.canonical(scan,directory=True)
            completed.append((item['attempt'],scan,batch['scan_sha256']))
    for origin,scan,pin in completed:
        eligible,_=priority.replay(scan,scan_sha256=pin,count=cfg['candidate_count'],combined=True)
        remaining=[]
        for page in eligible:
            digest=page['response_sha256']
            if digest in covered or digest in attempted:
                continue
            raw=priority.bounded_bytes(scan,page['snapshot'],discovery.MAX_BYTES)
            require(cv.sha(raw)==digest,'Historical catalogue digest differs')
            _,pool=reader.candidate_pool(raw,page['offset'],page['limit'],
                                         2*cfg['candidate_count'],combined=True)
            if any(row['reader_id'] in extra.READERS for row in pool):
                remaining.append(digest)
        if remaining:
            return {'scan_attempt':origin,'scan_sha256':pin,'remaining':remaining,
                    'combined':True,'historical_revisit':True}
    return None


def retained_scan(cfg,reservation):
    from .librivox_discovery_schedule import run_path
    backlog=reservation['backlog']
    origin=backlog['scan_attempt'] if backlog else reservation['attempts']
    return origin,run_path(cfg,origin)/'scan'


def remaining_pages(cfg,reservation,current,scan_root,scan_pin,batch_root,batch):
    backlog=reservation['backlog']
    combined=backlog.get('combined',False) if backlog else True
    eligible,_=priority.replay(scan_root,scan_sha256=scan_pin,count=cfg['candidate_count'],combined=combined)
    by_digest={p['response_sha256']:p for p in eligible}
    allowed=set(backlog['remaining']) if backlog else set(by_digest)
    require(allowed<=set(by_digest),'Backlog page is not in retained scan')
    raw=priority.bounded_bytes(batch_root/'plans','ranking.json',priority.MAX_MANIFEST)
    require(cv.sha(raw)==batch['ranking_sha256'],'Retained ranking digest differs')
    ranking=cv.read_json(batch_root/'plans'/'ranking.json',priority.MAX_MANIFEST)
    require(ranking['schema']==(priority.REVISIT_SCHEMA if combined else priority.SCHEMA)
            and ranking['scan_sha256']==scan_pin
            and ranking['managed_inventory_sha256']==current['inventory_sha256']
            and ranking['count_per_plan']==cfg['candidate_count']
            and batch['max_pages']==cfg['plan_pages'],'Retained ranking binding differs')
    ranked=ranking['ranked_pages']
    require(isinstance(ranked,list) and len(ranked)==len(allowed)
            and {p['response_sha256'] for p in ranked}==allowed,'Retained ranked page scope differs')
    for page in ranked:
        require(all(page.get(k)==v for k,v in by_digest[page['response_sha256']].items()),
                'Ranked page differs from retained scan')
    existing=priority.covered_pages([manager.reader_plan(entry) for entry in current['entries'].values()
              if entry['kind']=='librivox-reader-source'],ranking['schema'])
    pending=[p['response_sha256'] for p in ranked if p['response_sha256'] not in existing]
    attempted=[p['catalogue_sha256'] for p in batch['plans']]
    require(attempted==pending[:cfg['plan_pages']],'Retained batch page sequence differs')
    for row in batch['plans']:
        ident=priority.source_id(scan_pin,row['offset'],ranking['schema'])
        require(row['id']==ident,'Invalid retained plan ID')
        plan=manager.reader_plan({'directory':batch_root/'plans'/ident,'plan_sha256':row['plan_sha256']})
        if combined:
            from . import librivox_reader_acquisition as reader
            require(plan['schema']==reader.COMBINED_PLAN,'Combined discovery plan policy differs')
        require(plan['catalogue_sha256']==row['catalogue_sha256']
                and len(plan['source_rows'])==row['verified_originals'],
                'Retained plan summary differs')
    return pending[len(attempted):]


def verify_demo_proposals(root,batch,pin):
    """Verify the committed local proposal artifact and each exact v4 plan."""
    from . import librivox_demonstration_proposals as local
    from . import librivox_reader_acquisition as reader
    directory=manager.canonical(root/'demonstration-plans',directory=True)
    raw=priority.bounded_bytes(directory,'proposals.json',priority.MAX_MANIFEST)
    require(cv.sha(raw)==manager.pending.pin(pin),'Discovery demonstration proposal digest differs')
    doc=json.loads(raw,object_pairs_hook=discovery.unique)
    require(isinstance(doc,dict) and doc.get('schema')==local.SCHEMA
            and doc.get('scan_sha256')==batch['scan_sha256']
            and doc.get('inventory_sha256')==batch['inventory_sha256']
            and doc.get('audio_downloaded') is False and doc.get('training_authorized') is False
            and isinstance(doc.get('proposals'),list) and len(doc['proposals'])<=local.MAX_PAGES,
            'Invalid committed demonstration proposals')
    seen={row['id'] for row in batch['proposed_sources']}
    for row in doc['proposals']:
        require(isinstance(row,dict) and set(row)=={
                'id','kind','directory','plan_sha256','fixed_source_id','fixed_receipt_sha256',
                'originals','original_bytes'} and row['kind']=='librivox-reader-source'
                and isinstance(row['id'],str) and row['id'] not in seen,
                'Invalid committed demonstration source')
        plan_root=manager.canonical(row['directory'],directory=True)
        require(plan_root.parent==directory and plan_root.name==row['id'],
                'Committed demonstration directory differs')
        manager.pending.pin(row['fixed_receipt_sha256'])
        plan=manager.reader_plan(row)
        require(plan['schema']==reader.DEMONSTRATION_PLAN
                and row['id']==f"demo-{batch['scan_sha256'][:16]}-{plan['offset']:07d}"
                and type(row['originals']) is int and row['originals']==len(plan['source_rows'])>0
                and type(row['original_bytes']) is int and row['original_bytes']==plan['original_bytes'],
                'Committed demonstration plan differs')
        seen.add(row['id'])
    return doc


def require_reviewed_sources(root,batch,demo_pin,entries,completed):
    """A completed successor must retain and acquire every pinned proposal."""
    expected=[{**item,'directory':Path(item['directory'])} for item in batch['proposed_sources']]
    if demo_pin is not None:
        doc=verify_demo_proposals(root,batch,demo_pin)
        for item in doc['proposals']:
            fixed=entries.get(item['fixed_source_id'])
            require(fixed is not None and fixed['kind']=='librivox-source',
                    'Awaiting reviewed demonstration fixed source')
            expected.append({'id':item['id'],'kind':item['kind'],
                'directory':Path(item['directory']),'plan_sha256':item['plan_sha256'],
                'fixed_source_directory':str(fixed['directory']),
                'fixed_receipt_sha256':item['fixed_receipt_sha256']})
    for item in expected:
        require(entries.get(item['id'])==item and item['id'] in completed,
                'Awaiting reviewed discovery proposals')
