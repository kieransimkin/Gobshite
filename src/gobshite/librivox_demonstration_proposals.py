"""Build bounded v4 proposals using only retained fixed-source metadata.

No audio reads, network calls, inventory registration or rights grants.
The v4 plan format and explicit acquisition acknowledgement remain unchanged.
"""
import json
from pathlib import Path
import shutil

from . import librivox_acquisition as lv
from . import librivox_demonstration_acquisition as demo
from . import librivox_demonstration_targets as targets
from . import librivox_reader_acquisition as reader
from . import librivox_reader_discovery as discovery
from . import librivox_reader_priority as priority
from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from .dataset import write_jsonl

SCHEMA='gobshite.librivox-local-demonstration-proposals.v1'
MAX_PAGES=2
require=lv.require


def expected(scan,report,entries,legacy_plans,*,count,new_scan):
    """Return deterministic decisions and exact bytes for eligible page plans."""
    require(type(count) is int and 1<=count<=reader.MAX_LEADS and type(new_scan) is bool,
            'Invalid demonstration planning budget')
    require(report['schema']==targets.SCHEMA and report['training_authorized'] is False,
            'Invalid demonstration targets')
    scan=manager.canonical(scan,directory=True)
    require(cv.file_sha(scan/'scan.json')==report['scan_sha256'],'Proposal scan differs')
    used=set()
    for entry in entries.values():
        if entry['kind']=='librivox-reader-source':
            used.update(reader.original_key(row) for row in manager.reader_plan(entry)['source_rows'])
    for plan in legacy_plans:
        used.update(reader.original_key(row) for row in plan['source_rows'])
    capacity=max(0,manager.MAX_SOURCES-len(entries)-sum(bool(p['source_rows']) for p in legacy_plans))
    groups={}
    for target in report['targets']:
        groups.setdefault(target['page_sha256'],[]).append(target)
    decisions=[]
    selected=[]
    for digest,rows in groups.items():
        first=rows[0]
        decision={'page_sha256':digest,'offset':first['offset'],'target_count':len(rows)}
        candidates=set.intersection(*[{s['source_id'] for s in r['fixed_receipt_candidates']} for r in rows])
        reason=None
        if not new_scan:
            reason='retained-scan-no-repeat'
        elif any(r['already_registered'] for r in rows):
            reason='registered-target-on-page'
        elif len(rows)>count:
            reason='candidate-budget'
        elif not candidates:
            reason='no-common-fixed-receipt'
        elif len(selected)>=min(MAX_PAGES,capacity):
            reason='proposal-budget'
        if reason:
            decisions.append({**decision,'status':reason})
            continue
        ident=min(candidates)
        source=manager.canonical(entries[ident]['directory'],directory=True)
        receipt_pin=report['fixed_receipt_pins'][ident]
        require(cv.file_sha(source/'acquisition.json')==receipt_pin,'Fixed receipt changed')
        receipt=lv.recorded_source(source)
        fixed_raw=priority.bounded_bytes(source,'discovery.json',lv.MAX_METADATA)
        require(cv.sha(fixed_raw)==receipt['discovery_sha256'],'Fixed discovery digest differs')
        fixed_discovery=json.loads(fixed_raw,object_pairs_hook=lv.unique)
        raw=priority.bounded_bytes(scan,first['snapshot'],discovery.MAX_BYTES)
        require(cv.sha(raw)==digest,'Proposal catalogue differs')
        _,chosen=demo.candidates(raw,first['offset'],first['limit'],len(rows))
        require({targets.locator(r) for r in chosen}=={targets.locator(r) for r in rows},
                'Proposal target scope differs')
        snapshots={item:priority.bounded_bytes(source,lv.snapshot_path(source,item).name,lv.MAX_METADATA)
                   for item in reader.scope(chosen)}
        require(all(cv.sha(data)==fixed_discovery['metadata_sha256'][item]
                    for item,data in snapshots.items()),'Fixed metadata snapshot changed')
        plan=demo.build(raw,snapshots,offset=first['offset'],limit=first['limit'],count=len(rows))
        originals={(r['archive_item'],r['file']):r for r in receipt['rows']}
        matching=len(plan['source_rows'])==len(rows)
        for row in plan['source_rows']:
            old=originals.get((row['archive_item'],row['file']))
            matching=matching and old is not None and all(old[k]==row[k] for k in
                         ('id','publisher_source','size','published_md5','published_sha1'))
        require(cv.file_sha(source/'acquisition.json')==receipt_pin,'Fixed receipt changed')
        keys={reader.original_key(row) for row in plan['source_rows']}
        if not matching:
            decisions.append({**decision,'status':'fixed-original-mismatch'})
        elif keys&used:
            decisions.append({**decision,'status':'duplicate-reader-original'})
        else:
            name=f"demo-{report['scan_sha256'][:16]}-{first['offset']:07d}"
            require(name not in entries,'Demonstration proposal ID already registered')
            selected.append((name,raw,snapshots,plan,ident,receipt_pin))
            decisions.append({**decision,'status':'proposed','id':name})
            used.update(keys)
    return decisions,selected


def reconcile(output,scan,report,entries,legacy_plans,*,count,new_scan,publish=False):
    """Write fresh plans or replay the exact expected proposals in the parent."""
    decisions,selected=expected(scan,report,entries,legacy_plans,count=count,new_scan=new_scan)
    output=Path(output)
    if publish:
        require(output.is_absolute() and output.resolve()==output and not output.exists()
                and not output.is_symlink() and not output.is_junction(),'Choose fresh proposal directory')
        if selected:
            required=sum(len(raw)+sum(map(len,snapshots.values()))+reader.MAX_PLAN
                         for _,raw,snapshots,_,_,_ in selected)
            require(shutil.disk_usage(output.parent).free>=lv.RESERVE+required,
                    'Insufficient local proposal disk reserve')
        output.mkdir(mode=0o700)
    else:
        output=manager.canonical(output,directory=True)
    proposals=[]
    for name,raw,snapshots,plan,source_id,pin in selected:
        root=output/name
        if publish:
            root.mkdir(mode=0o700)
            (root/'catalogue.json').write_bytes(raw)
            for item,data in snapshots.items():
                (root/reader.snapshot_name(item)).write_bytes(data)
            write_jsonl(root/'plan.json',[plan])
        root=manager.canonical(root,directory=True)
        plan_pin=cv.file_sha(root/'plan.json')
        require(manager.reader_plan({'directory':root,'plan_sha256':plan_pin})==plan,
                'Local demonstration proposal differs')
        require(priority.bounded_bytes(root,'catalogue.json',discovery.MAX_BYTES)==raw
                and all(priority.bounded_bytes(root,reader.snapshot_name(item),lv.MAX_METADATA)==data
                        for item,data in snapshots.items()),'Local proposal snapshot differs')
        require({p.name for p in root.iterdir()}=={'catalogue.json','plan.json',
                *(reader.snapshot_name(item) for item in snapshots)},'Unexpected proposal files')
        proposals.append({'id':name,'kind':'librivox-reader-source','directory':str(root),
                          'plan_sha256':plan_pin,'fixed_source_id':source_id,
                          'fixed_receipt_sha256':pin,'originals':len(plan['source_rows']),
                          'original_bytes':plan['original_bytes']})
    result={'schema':SCHEMA,'scan_sha256':report['scan_sha256'],
            'inventory_sha256':report['inventory_sha256'],'targets_sha256':cv.row_hash(report),
            'candidate_count':count,'new_scan':new_scan,'decisions':decisions,'proposals':proposals,
            'audio_downloaded':False,'training_authorized':False}
    if publish:
        write_jsonl(output/'proposals.json',[result])
    require(cv.row_hash(cv.read_json(output/'proposals.json',priority.MAX_MANIFEST))==cv.row_hash(result),
            'Local demonstration proposals differ')
    require({p.name for p in output.iterdir()}=={'proposals.json',*(r['id'] for r in proposals)},
            'Unexpected local proposal directory')
    return result
