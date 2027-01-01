"""Unified host-local licensed speech acquisition and intake manager.

A catalogue is not permission. Only registered adapters may perform an
explicitly requested operation; no downloads occur during list or status.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from . import licensed_speech_pending as cv
from . import vctk_speech_pending as vctk
from . import vctk_acquisition as va
from . import pending_speech_inventory as pending

SCHEMA='gobshite.licensed-acquisition-inventory.v1'
REPORT='gobshite.licensed-acquisition-status.v1'
MAX_SOURCES=32
CATALOGUE={
    'vctk':{'publisher':'University of Edinburgh CSTR','release':'0.92',
            'url':vctk.DOI,'terms':'CC BY 4.0; retain attribution',
            'material':'read-speech','acquisition':'publisher-download','intake':'plan-prepare'},
    'common-voice':{'publisher':cv.PUBLISHER,'release':cv.RELEASE,
                    'url':'https://mozilladatacollective.com/','terms':cv.LICENCE,
                    'material':'spontaneous-response','acquisition':'local-provisioning','intake':'plan-prepare'},
    'librivox-reader-source':{'publisher':'LibriVox Volunteers','release':'Pinned regional reader catalogue plan',
                       'url':'https://librivox.org/pages/public-domain/',
                       'terms':'US public domain; confirm applicable local rights',
                       'material':'scripted-read-speech','acquisition':'publisher-download','intake':'plan-prepare'},
    'librivox-source':{'publisher':'LibriVox Volunteers','release':'Celebration of Dialects and Accents, volumes 1 and 2',
                       'url':'https://librivox.org/pages/public-domain/',
                       'terms':'US public domain; confirm applicable local rights',
                       'material':'scripted-read-speech','acquisition':'publisher-download','intake':'plan-prepare'},
    'librivox':{'publisher':'LibriVox Volunteers','release':'publisher-original cohort',
                'url':'https://librivox.org/pages/public-domain/',
                'terms':'publisher public-domain basis; confirm applicable local rights',
                'material':'read-speech','acquisition':'existing-cohort-only','intake':'audit'},
    'slr83-source':{'publisher':'OpenSLR','release':'SLR83 regional archives',
                   'url':'https://www.openslr.org/83/','terms':'CC BY-SA 4.0; attribution and applicable share-alike',
                   'material':'scripted-read-speech','acquisition':'publisher-download','intake':'plan-prepare'},
    'slr83':{'publisher':'OpenSLR','release':'SLR83 supported regional cohort',
             'url':'https://www.openslr.org/83/','terms':'CC BY-SA 4.0; attribution and applicable share-alike',
             'material':'scripted-read-speech','acquisition':'existing-cohort-only','intake':'audit'},
}


def require(ok,message):
    if not ok:
        raise ValueError(message)


def canonical(value,*,directory=False,missing=False):
    require(isinstance(value,(str,Path)),'Require a local path')
    path=Path(value)
    require(path.is_absolute() and path.resolve()==path and not path.is_symlink()
            and not path.is_junction(),'Require canonical absolute path')
    if path.exists():
        require(path.is_dir() if directory else path.is_file(),'Unexpected local path type')
    else:
        require(missing and path.parent.is_dir(),'Missing local path or parent')
    return path


def overlap(a,b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def load(path):
    """Validate the bounded inventory before touching any source."""
    path=canonical(path)
    doc=cv.read_json(path,64*1024)
    return validate_inventory(path,doc)


def validate_inventory(path,doc):
    """Validate inventory contents against their intended canonical location."""
    require(isinstance(doc,dict) and set(doc)=={'schema','sources','training_eligible'}
            and doc['schema']==SCHEMA and doc['training_eligible'] is False
            and isinstance(doc['sources'],list) and 1<=len(doc['sources'])<=MAX_SOURCES,
            'Invalid local acquisition inventory')
    entries={}
    roots=[]
    protected=[]
    for item in doc['sources']:
        require(isinstance(item,dict),'Invalid source entry')
        kind=item.get('kind')
        require(isinstance(kind,str) and kind in CATALOGUE,'Unknown acquisition adapter')
        fields={'id','kind','directory'}
        if kind in ('librivox','slr83'):
            fields|={'fingerprint','results_sha256'}
            if kind=='slr83':
                fields.add('combined_index')
        if kind=='librivox-reader-source':
            fields.add('plan_sha256')
            if 'fixed_source_directory' in item or 'fixed_receipt_sha256' in item:
                fields|={'fixed_source_directory','fixed_receipt_sha256'}
        if kind=='slr83-source' and 'archive' in item:
            from . import slr83_acquisition as slr
            slr.limits(item['archive'])
            fields.add('archive')
        require(set(item)==fields and isinstance(item['id'],str)
                and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}',item['id'])
                and item['id'] not in entries,'Invalid or duplicate source entry')
        root=canonical(item['directory'],directory=True,missing=True)
        require(not overlap(path,root) and not any(overlap(r,root) for r in roots),
                'Keep inventory and source directories separate')
        roots.append(root)
        if kind=='librivox-reader-source':
            pending.pin(item['plan_sha256'])
            plan=reader_plan({**item,'directory':root})
            if 'fixed_source_directory' in item:
                from . import librivox_reader_acquisition as reader
                require(plan['schema']==reader.DEMONSTRATION_PLAN and bool(plan['source_rows']),
                        'Local reuse requires a nonempty demonstration plan')
                require(isinstance(item['fixed_source_directory'],str),'Invalid fixed source directory')
                canonical(item['fixed_source_directory'],directory=True,missing=True)
                pending.pin(item['fixed_receipt_sha256'])
        if kind in ('librivox','slr83'):
            pending.pin(item['fingerprint'])
            pending.pin(item['results_sha256'])
            if kind=='slr83':
                protected.append(canonical(item['combined_index']))
                protected.append(root.parent)
        entries[item['id']]={**item,'directory':root}
    fixed_roots={str(entry['directory']) for entry in entries.values() if entry['kind']=='librivox-source'}
    for entry in entries.values():
        if 'fixed_source_directory' in entry:
            require(entry['fixed_source_directory'] in fixed_roots,
                    'Local reuse requires a registered fixed source')
    # A managed download must never write within an SLR83 acquisition tree
    # or over the independently pinned combined index.
    for entry in entries.values():
        if CATALOGUE[entry['kind']]['acquisition']=='publisher-download':
            require(not any(overlap(entry['directory'],p) for p in protected),
                    'Keep acquisition separate from other source evidence')
    return path,entries


def catalogue():
    from . import slr83_acquisition as slr
    rows=[{'kind':kind,**meta} for kind,meta in sorted(CATALOGUE.items())]
    for row in rows:
        if row['kind']=='slr83-source':
            row['archives']=[{'archive':name,'dialect_lead':label,'publisher_lines':count}
                             for name,(label,_,count) in slr.ARCHIVES.items()]
    return {'schema':REPORT,'sources':rows,'training_eligible':False}


def vctk_receipt(directory,*,verify_bytes=False,progress=None):
    """Validate receipt and retained assets; no claim about every extracted byte."""
    receipt=cv.read_json(canonical(directory/'acquisition.json'),64*1024)
    fields={'schema','release','source_url','attribution','license_url','assets',
            'selected_members','selected_bytes','training_eligible'}
    require(isinstance(receipt,dict) and set(receipt)==fields and receipt['schema']==va.SCHEMA
            and receipt['release']=='0.92' and receipt['source_url']==vctk.DOI
            and receipt['attribution']==vctk.ATTRIBUTION
            and receipt['license_url']=='https://creativecommons.org/licenses/by/4.0/'
            and receipt['training_eligible'] is False and isinstance(receipt['assets'],dict)
            and set(receipt['assets'])==set(va.FILES),'Invalid VCTK acquisition receipt')
    for name,(_,md5,limit) in va.FILES.items():
        asset=receipt['assets'][name]
        require(isinstance(asset,dict) and set(asset)=={'bytes','md5','sha256'}
                and asset['md5']==md5 and type(asset['bytes']) is int and 0<asset['bytes']<=limit,
                'Invalid publisher asset receipt')
        pending.pin(asset['sha256'])
        file=canonical(directory/name)
        require(file.stat().st_size==asset['bytes'],'Retained publisher asset size differs')
        require(not (directory/(name+'.part')).exists() and not (directory/(name+'.part')).is_symlink(),
                'Ambiguous publisher asset state')
        if verify_bytes or name!='VCTK-Corpus-0.92.zip':
            if progress:
                progress(f'Verifying retained publisher asset: {name}')
            require(va.verify(file,md5,limit)==asset,'Publisher asset evidence changed')
    for key,limit in (('selected_members',va.MAX_MEMBERS),('selected_bytes',va.MAX_EXTRACTED)):
        require(type(receipt[key]) is int and 0<receipt[key]<=limit,'Invalid extraction accounting')
    corpus=canonical(directory/'corpus',directory=True)
    vctk.metadata(corpus)
    for name in ('README.txt','license_text.txt'):
        p=canonical(corpus/name)
        require(p.stat().st_size==receipt['assets'][name]['bytes']
                and cv.file_sha(p)==receipt['assets'][name]['sha256'],
                'Extracted publisher document differs')
    return receipt


def reader_plan(entry):
    from . import librivox_reader_acquisition as reader
    root=canonical(entry['directory'],directory=True)
    pin=pending.pin(entry['plan_sha256'])
    path=canonical(root/'plan.json')
    require(path.stat().st_size<=reader.MAX_PLAN and cv.file_sha(path)==pin,
            'Exact reader plan authorization differs')
    plan=reader.read_plan(root)
    require(cv.file_sha(path)==pin,'Reader plan changed while reading')
    return plan


def local_status(entry,*,verify_bytes=False,progress=None):
    kind,root=entry['kind'],entry['directory']
    base={'id':entry['id'],'kind':kind,'training_eligible':False}
    if kind=='librivox-reader-source':
        from . import librivox_reader_acquisition as reader
        plan=reader_plan(entry)
        receipt=root/'acquisition.json'
        detail={'plan_sha256':entry['plan_sha256'],'planned_originals':len(plan['source_rows']),
                'planned_bytes':plan['original_bytes']}
        if receipt.exists() or receipt.is_symlink() or receipt.is_junction():
            if progress:
                progress('Checking retained LibriVox reader originals')
            doc=reader.receipt(root,plan_sha256=entry['plan_sha256'],verify_bytes=verify_bytes)
            return {**base,**detail,'status':'publisher-assets-verified' if verify_bytes else 'receipt-present',
                    'original_files':len(doc['rows']),'original_bytes':sum(r['size'] for r in doc['rows']),
                    'receipt_sha256':cv.file_sha(receipt)}
        expected={'catalogue.json','plan.json',*(reader.snapshot_name(i) for i in plan['archive_metadata_sha256'])}
        names=set()
        for p in root.iterdir():
            names.add(p.name)
            if len(names)>len(expected)+1:
                break
        if names not in (expected,expected|{'acquisition.lock'}):
            status='uncertain-extraction'
        else:
            status='not-provisioned' if plan['source_rows'] else 'no-eligible-originals'
        return {**base,**detail,'status':status}
    if not root.exists():
        return {**base,'status':'not-provisioned'}
    if kind=='librivox-source':
        from . import librivox_acquisition as lv
        receipt=root/'acquisition.json'
        if receipt.exists() or receipt.is_symlink():
            doc=lv.receipt(root,verify_bytes=verify_bytes,progress=progress)
            return {**base,'status':'publisher-assets-verified' if verify_bytes else 'receipt-present',
                    'original_files':len(doc['rows']),'original_bytes':sum(r['size'] for r in doc['rows']),
                    'receipt_sha256':cv.file_sha(receipt)}
        return {**base,'status':'not-provisioned' if {p.name for p in root.iterdir()}<={'acquisition.lock'}
                else 'uncertain-extraction'}
    if kind=='slr83-source':
        from . import slr83_acquisition as slr
        receipt=root/'acquisition.json'
        if receipt.exists() or receipt.is_symlink():
            result=slr.receipt(root,archive=entry.get('archive',slr.ARCHIVE),verify_bytes=verify_bytes,progress=progress)
            return {**base,'status':'publisher-assets-verified' if verify_bytes else 'receipt-present',
                    'archive':slr.archive_name(result),
                    'archive_members':result['archive_members'],'archive_bytes':result['archive']['bytes'],
                    'receipt_sha256':cv.file_sha(receipt),'published_checksum_available':False}
        # No implicit resume for unsigned publisher assets. An incomplete tree is uncertain.
        contents={p.name for p in root.iterdir()}
        return {**base,'status':'not-provisioned' if contents<= {'acquisition.lock'} else 'uncertain-extraction'}
    if kind=='vctk':
        receipt=root/'acquisition.json'
        corpus=root/'corpus'
        if receipt.exists() or receipt.is_symlink():
            result=vctk_receipt(root,verify_bytes=verify_bytes,progress=progress)
            return {**base,'status':'publisher-assets-verified' if verify_bytes else 'receipt-present',
                    'selected_members':result['selected_members'],'selected_bytes':result['selected_bytes'],
                    'receipt_sha256':cv.file_sha(receipt),'extracted_audio_fully_verified':False}
        if corpus.exists() or corpus.is_symlink():
            return {**base,'status':'uncertain-extraction'}
        def observed(suffix):
            total=0
            for name,(_,_,limit) in va.FILES.items():
                file=root/(name+suffix)
                if file.exists() or file.is_symlink() or file.is_junction():
                    size=canonical(file).stat().st_size
                    require(0<=size<=limit,'Publisher asset outside size budget')
                    total+=size
            return total
        downloaded,partial=observed(''),observed('.part')
        return {**base,'status':'partial-acquisition' if downloaded or partial else 'not-provisioned',
                'downloaded_bytes':downloaded,'partial_bytes':partial,'publisher_assets_verified':False}
    if kind=='common-voice':
        _,readme,tsv,rows=cv.metadata(root)
        return {**base,'status':'local-metadata-validated','eligible_metadata_rows':len(rows),
                'readme_sha256':cv.file_sha(readme),'metadata_sha256':cv.file_sha(tsv),
                'audio_fully_verified':False}
    journal=canonical(root/'results.jsonl')
    require(0<journal.stat().st_size<=cv.MAX_METADATA,'Invalid pending journal size')
    require(cv.file_sha(journal)==entry['results_sha256'],'Pinned pending journal differs')
    if not verify_bytes:
        return {**base,'status':'audit-required','results_sha256':entry['results_sha256']}
    item={k:str(v) if isinstance(v,Path) else v for k,v in entry.items() if k!='id'}
    plan={'schema':pending.PLAN,'cohorts':[item],'training_eligible':False}
    report=pending.inventory(plan)
    return {**base,'status':'cohort-audited','totals':report['totals'],
            'results_sha256':entry['results_sha256'],'formal_qualification':False}


def status(entries):
    rows=[]
    for entry in entries.values():
        try:
            rows.append(local_status(entry))
        except (OSError,ValueError,TypeError,KeyError,PermissionError):
            rows.append({'id':entry['id'],'kind':entry['kind'],'status':'invalid-local-evidence',
                         'training_eligible':False})
    return {'schema':REPORT,'sources':rows,'training_eligible':False}


def acquire(entry,*,acknowledge=False,progress=None):
    require(CATALOGUE[entry['kind']]['acquisition']=='publisher-download',
            'This adapter requires local provisioning or existing audited cohort')
    if not acknowledge:
        raise PermissionError('Explicit source terms acknowledgement required')
    root=entry['directory']
    if (root/'acquisition.json').exists():
        # Already acquired: check the retained assets again without network.
        return local_status(entry,verify_bytes=True,progress=progress)
    if entry['kind']=='librivox-reader-source':
        from . import librivox_reader_acquisition as reader
        reader_plan(entry)
        reuse={}
        if 'fixed_source_directory' in entry:
            reuse={'fixed_source':entry['fixed_source_directory'],
                   'fixed_receipt_sha256':entry['fixed_receipt_sha256']}
        result=reader.acquire(root,plan_sha256=entry['plan_sha256'],acknowledge=True,progress=progress,**reuse)
        return {'id':entry['id'],'kind':entry['kind'],'status':'acquired',
                'plan_sha256':entry['plan_sha256'],'original_files':len(result['rows']),
                'original_bytes':sum(r['size'] for r in result['rows']),
                'receipt_sha256':cv.file_sha(root/'acquisition.json'),'training_eligible':False}
    if entry['kind']=='librivox-source':
        from . import librivox_acquisition as lv
        result=lv.acquire(root,acknowledge=True,progress=progress)
        return {'id':entry['id'],'kind':entry['kind'],'status':'acquired',
                'original_files':len(result['rows']),'original_bytes':sum(r['size'] for r in result['rows']),
                'receipt_sha256':cv.file_sha(root/'acquisition.json'),'training_eligible':False}
    if entry['kind']=='slr83-source':
        from . import slr83_acquisition as slr
        result=slr.acquire(root,archive=entry.get('archive',slr.ARCHIVE),acknowledge=True,progress=progress)
        return {'id':entry['id'],'kind':entry['kind'],'status':'acquired',
                'archive':slr.archive_name(result),'published_checksum_available':False,
                'archive_members':result['archive_members'],'archive_bytes':result['archive']['bytes'],
                'receipt_sha256':cv.file_sha(root/'acquisition.json'),'training_eligible':False}
    result=va.acquire(root,acknowledge=True,progress=progress)
    return {'id':entry['id'],'kind':entry['kind'],'status':'acquired',
            'selected_members':result['selected_members'],'selected_bytes':result['selected_bytes'],
            'receipt_sha256':cv.file_sha(root/'acquisition.json'),'training_eligible':False}


def intake_root(entry):
    if entry['kind']=='common-voice':
        return canonical(entry['directory'],directory=True)
    if entry['kind']=='slr83-source':
        from . import slr83_acquisition as slr
        slr.receipt(entry['directory'],archive=entry.get('archive',slr.ARCHIVE))
        return canonical(entry['directory'],directory=True)
    if entry['kind']=='vctk':
        vctk_receipt(entry['directory'])
        return canonical(entry['directory']/'corpus',directory=True)
    if entry['kind']=='librivox-source':
        from . import librivox_acquisition as lv
        lv.receipt(entry['directory'])
        return canonical(entry['directory'],directory=True)
    if entry['kind']=='librivox-reader-source':
        from . import librivox_reader_acquisition as reader
        reader.receipt(entry['directory'],plan_sha256=entry['plan_sha256'])
        return canonical(entry['directory'],directory=True)
    raise ValueError('This adapter supports existing-cohort audit only')


def output_path(value,inventory_path,entries):
    path=Path(value)
    require(path.is_absolute() and path.resolve()==path and not path.exists()
            and not path.is_symlink() and not path.is_junction(),
            'Choose a fresh canonical output path')
    protected=[e['directory'] for e in entries.values()]
    for e in entries.values():
        if e['kind']=='slr83':
            protected.extend((e['directory'].parent,Path(e['combined_index'])))
    require(not overlap(path,inventory_path)
            and not any(overlap(path,p) for p in protected),
            'Keep intake output outside inventory and source trees')
    return path


def dispatch_intake(entry,command,args,inventory_path,entries):
    if command=='prepare' and not args.acknowledge_source_terms:
        raise PermissionError('Explicit source terms acknowledgement required')
    root=intake_root(entry)
    if entry['kind']=='slr83-source':
        from . import slr83_speech_pending as module
        if command=='prepare':
            # The legacy OpenSLR auditor binds a cohort to its parent archive.
            others={k:v for k,v in entries.items() if k!=entry['id']}
            output=output_path(args.output,inventory_path,others)
            require(output.parent==root and output.name.startswith('pending-'),
                    'Choose a fresh pending-* child of the OpenSLR acquisition root')
        else:
            output=output_path(args.output,inventory_path,entries)
    else:
        output=output_path(args.output,inventory_path,entries)
        if entry['kind'] in ('librivox-source','librivox-reader-source'):
            from . import librivox_speech_pending as module
        else:
            module=cv if entry['kind']=='common-voice' else vctk
    argv=[command,str(root)]
    if command=='plan':
        argv.extend([str(output),'--count',str(args.count)])
    else:
        manifest=canonical(args.manifest)
        speech_config=canonical(args.speech_config)
        require(not overlap(output,manifest) and not overlap(output,speech_config),
                'Keep inputs separate from prepared output')
        argv.extend([str(manifest),str(output),'--speech-config',str(speech_config),
                     '--model-fingerprint',pending.pin(args.model_fingerprint),
                     '--acknowledge-source-terms'])
    if args.workspace is not None:
        argv.extend(['--workspace',str(args.workspace)])
    # Reuse the coordinated local CLI, including its shared index lock.
    # No arbitrary arguments are accepted from the inventory or network.
    module.main(argv)


def rank_reader_pages(inventory, scan, output, *, inventory_sha256, scan_sha256,
                      count=10, workspace=None, progress=None, page_digests=None,
                      additional_yield_sources=None, acoustic_history_path=None, acoustic_history_sha256=None,
                      review_history_path=None, review_history_sha256=None, combined=False):
    """Use only explicitly registered sources; no network, audio reads or mutation."""
    from . import librivox_reader_priority as priority
    from .dataset import write_jsonl
    inventory=canonical(inventory)
    require(inventory.stat().st_size<=64*1024 and cv.file_sha(inventory)==pending.pin(inventory_sha256),
            'Exact inventory digest differs')
    path,entries=load(inventory)
    scan=canonical(scan,directory=True)
    output=output_path(output,path,entries)
    require(output.parent.is_dir() and not overlap(output,scan)
            and not overlap(scan,path)
            and not any(overlap(scan,e['directory']) for e in entries.values()),
            'Keep scan, inventory, source and ranking trees separate')
    sources=[]
    yield_sources=[]
    waiting=0
    for entry in entries.values():
        if entry['kind']!='librivox-reader-source':
            continue
        if progress:
            progress('Checking registered narrator acquisition evidence')
        status=local_status(entry)
        yield_sources.append({'directory':str(entry['directory']),'plan_sha256':entry['plan_sha256']})
        if status['status'] in ('not-provisioned','no-eligible-originals'):
            waiting+=1
            continue
        require(status['status']=='receipt-present',
                'Inspect uncertain narrator acquisition before ranking')
        sources.append({'directory':str(entry['directory']),
                        'plan_sha256':entry['plan_sha256'],
                        'receipt_sha256':status['receipt_sha256']})
    extra=additional_yield_sources if additional_yield_sources is not None else []
    require(isinstance(extra,list) and len(extra)<=64,'Invalid additional planning history')
    by_directory={source['directory']:source for source in yield_sources}
    for source in extra:
        require(isinstance(source,dict) and set(source)=={'directory','plan_sha256'}
                and isinstance(source['directory'],str),'Invalid additional planning evidence')
        root=canonical(source['directory'],directory=True)
        require(not overlap(root,scan) and not overlap(root,output),
                'Separate historical planning evidence from current outputs')
        reader_plan(source)
        previous=by_directory.get(str(root))
        require(previous is None or previous==source,'Conflicting planning history pin')
        by_directory[str(root)]=source
    yield_sources=list(by_directory.values())
    result=priority.rank(scan,scan_sha256=scan_sha256,count=count,
                         workspace=workspace,managed_history=sources,page_digests=page_digests,
                         yield_sources=yield_sources,acoustic_history_path=acoustic_history_path,
                         acoustic_history_sha256=acoustic_history_sha256,
                         review_history_path=review_history_path,review_history_sha256=review_history_sha256,combined=combined)
    # Detect ordinary concurrent inventory/receipt changes before publication.
    require(cv.file_sha(path)==inventory_sha256,'Inventory changed during ranking')
    for entry in sources:
        root=Path(entry['directory'])
        require(cv.file_sha(canonical(root/'plan.json'))==entry['plan_sha256']
                and cv.file_sha(canonical(root/'acquisition.json'))==entry['receipt_sha256'],
                'Managed narrator evidence changed during ranking')
    for source in yield_sources:
        reader_plan(source)
    result.update({'managed_inventory_sha256':inventory_sha256,
                   'managed_yield_sources':yield_sources,
                   'managed_history_sha256':cv.row_hash(sources),
                   'managed_history_sources':sources,
                   'unprovisioned_reader_sources':waiting})
    write_jsonl(output,[result])
    return {'schema':result['schema'],'pages_examined':result['pages_examined'],
            'eligible_pages':len(result['ranked_pages']),
            'historical_sources':len(sources),'unprovisioned_reader_sources':waiting,
            'distinct_reader_leads':result['distinct_reader_leads'],
            'training_authorized':False}


MAX_READER_PLAN_PAGES=4
READER_PLAN_BATCH='gobshite.librivox-ranked-plan-batch.v1'


def plan_reader_pages(inventory,scan,output,*,inventory_sha256,scan_sha256,
                      count=10,max_pages=MAX_READER_PLAN_PAGES,workspace=None,progress=None,page_digests=None,
                      additional_yield_sources=None, acoustic_history_path=None, acoustic_history_sha256=None,
                      review_history_path=None, review_history_sha256=None, combined=False):
    """Generate ordinary reader plans from a fresh managed ranking; metadata only."""
    import shutil
    from . import librivox_reader_priority as priority
    from . import librivox_reader_acquisition as reader
    from . import librivox_acquisition as lv
    from .dataset import write_jsonl
    require(type(max_pages) is int and 1<=max_pages<=MAX_READER_PLAN_PAGES,
            'Bound reader plan batch to 1–4 pages')
    require(type(count) is int and 1<=count<=reader.MAX_LEADS,'Invalid reader candidate count')
    inventory=canonical(inventory)
    require(inventory.stat().st_size<=64*1024 and cv.file_sha(inventory)==pending.pin(inventory_sha256),
            'Exact inventory digest differs')
    path,entries=load(inventory)
    scan=canonical(scan,directory=True)
    output=output_path(output,path,entries)
    require(output.parent.is_dir() and not overlap(output,scan)
            and not overlap(scan,path)
            and not any(overlap(scan,e['directory']) for e in entries.values()),
            'Keep scan, inventory, source and plan output trees separate')
    require(max_pages<=MAX_SOURCES-len(entries),'Insufficient inventory slots for plan batch')
    require(shutil.disk_usage(output.parent).free>=lv.RESERVE+max_pages*(
        priority.discovery.MAX_BYTES+reader.MAX_CHECKED_LEADS*lv.MAX_METADATA+reader.MAX_PLAN)+2*priority.MAX_MANIFEST,
        'Insufficient reader plan batch disk reserve')
    output.mkdir(mode=0o700)
    ranking=output/'ranking.json'
    rank_reader_pages(path,scan,ranking,inventory_sha256=inventory_sha256,
                      scan_sha256=scan_sha256,count=count,workspace=workspace,progress=progress,
                      page_digests=page_digests,additional_yield_sources=additional_yield_sources,
                      acoustic_history_path=acoustic_history_path,acoustic_history_sha256=acoustic_history_sha256,
                         review_history_path=review_history_path,review_history_sha256=review_history_sha256,combined=combined)
    ranking_raw=priority.bounded_bytes(output,'ranking.json',priority.MAX_MANIFEST)
    report=json.loads(ranking_raw,object_pairs_hook=priority.discovery.unique)
    require(report['managed_inventory_sha256']==inventory_sha256
            and report['scan_sha256']==scan_sha256 and report['count_per_plan']==count
            and report['schema']==(priority.REVISIT_SCHEMA if combined else priority.SCHEMA),
            'Managed ranking binding differs')
    previous_plans=[reader_plan(entry) for entry in entries.values()
                    if entry['kind']=='librivox-reader-source']
    existing=priority.covered_pages(previous_plans,report['schema'])
    original_keys={reader.original_key(row) for plan in previous_plans for row in plan['source_rows']}
    def check_inputs():
        require(cv.file_sha(path)==inventory_sha256,'Inventory changed during planning')
        require(cv.sha(priority.bounded_bytes(scan,'scan.json',priority.MAX_MANIFEST))==scan_sha256,
                'Scan changed during planning')
        require(priority.bounded_bytes(output,'ranking.json',priority.MAX_MANIFEST)==ranking_raw,
                'Ranking changed during planning')
        for source in report.get('managed_yield_sources',[]):
            reader_plan(source)
        for source in report['managed_history_sources']:
            root=Path(source['directory'])
            require(cv.file_sha(canonical(root/'plan.json'))==source['plan_sha256']
                    and cv.file_sha(canonical(root/'acquisition.json'))==source['receipt_sha256'],
                    'Historical receipt changed during planning')
    results=[]
    proposals=[]
    skipped=0
    for page in report['ranked_pages']:
        if len(results)>=max_pages:
            break
        if page['response_sha256'] in existing:
            skipped+=1
            continue
        check_inputs()
        raw=priority.bounded_bytes(scan,page['snapshot'],priority.discovery.MAX_BYTES)
        require(cv.sha(raw)==page['response_sha256'],'Ranked catalogue snapshot changed')
        # Stable names bind the scan and offset rather than reader identities.
        ident=priority.source_id(scan_sha256,page['offset'],report['schema'])
        require(ident not in entries,'Proposed source ID already registered')
        root=output/ident
        if progress:
            progress(f'Preparing ranked reader metadata plan {len(results)+1}/{max_pages}')
        plan=reader.create_plan(root,raw,offset=page['offset'],limit=page['limit'],
                                count=count,progress=progress,
                                excluded_originals=sorted(original_keys),backfill_candidates=True,combined=combined)
        original_keys.update(reader.original_key(row) for row in plan['source_rows'])
        plan_sha=cv.file_sha(root/'plan.json')
        require(reader_plan({'directory':root,'plan_sha256':plan_sha})==plan,
                'Generated reader plan differs')
        result={'id':ident,'offset':page['offset'],'catalogue_sha256':page['response_sha256'],
                'plan_sha256':plan_sha,'verified_originals':len(plan['source_rows']),
                'original_bytes':plan['original_bytes']}
        results.append(result)
        if plan['source_rows']:
            proposals.append({'id':ident,'kind':'librivox-reader-source','directory':str(root),
                              'plan_sha256':plan_sha})
        existing.add(page['response_sha256'])
    check_inputs()
    for page in report['ranked_pages']:
        raw=priority.bounded_bytes(scan,page['snapshot'],priority.discovery.MAX_BYTES)
        require(cv.sha(raw)==page['response_sha256'],'Ranked catalogue snapshot changed')
    for row in results:
        reader_plan({'directory':output/row['id'],'plan_sha256':row['plan_sha256']})
    batch={'schema':READER_PLAN_BATCH,'inventory_sha256':inventory_sha256,
           'scan_sha256':scan_sha256,'ranking_sha256':cv.sha(ranking_raw),
           'max_pages':max_pages,'count_per_plan':count,'plans':results,
           'proposed_sources':proposals,'skipped_registered_snapshots':skipped,
           'audio_downloaded':False,'training_authorized':False}
    write_jsonl(output/'batch.json',[batch])
    return {'schema':READER_PLAN_BATCH,'plans':len(results),'proposed_sources':len(proposals),
            'verified_originals':sum(r['verified_originals'] for r in results),
            'planned_original_bytes':sum(r['original_bytes'] for r in results),
            'skipped_registered_snapshots':skipped,'batch_sha256':cv.file_sha(output/'batch.json'),
            'audio_downloaded':False,'training_authorized':False}


READER_REGISTRATION='gobshite.librivox-reader-registration.v1'


def register_reader_plans(inventory,batch_root,output,*,inventory_sha256,batch_sha256,
                          state=None,acknowledge=False,interval_seconds=900,timeout_seconds=3600,
                          previous_schedule=None,previous_sha256=None,previous_status_sha256=None,
                          demonstration_proposals_sha256=None):
    """Create a fresh inventory and optionally an explicitly authorized schedule.
    
    Never modify an active inventory, daemon configuration or reservation.
    """
    from . import librivox_reader_priority as priority
    from . import licensed_acquisition_schedule as scheduler
    from .dataset import write_jsonl
    inventory=canonical(inventory)
    require(inventory.stat().st_size<=64*1024 and cv.file_sha(inventory)==pending.pin(inventory_sha256),
            'Exact inventory digest differs')
    path,entries=load(inventory)
    batch_root=canonical(batch_root,directory=True)
    output=output_path(output,path,entries)
    require(output.parent.is_dir() and not overlap(output,batch_root)
            and not overlap(batch_root,path),
            'Keep registration output separate from batch and inventory')
    if state is not None:
        if not acknowledge:
            raise PermissionError('Explicit source terms acknowledgement required for schedule')
        state=canonical(state,directory=True)
        require(not overlap(output,state.parent) and not overlap(batch_root,state.parent),
                'Keep registration and acquisition outside daemon workspace')
        status=state/scheduler.FILENAME
        if previous_schedule is None:
            require(previous_sha256 is None and previous_status_sha256 is None,
                    'Predecessor configuration and status pins must be paired')
            require(not status.exists() and not status.is_symlink() and not status.is_junction(),
                    'Existing acquisition schedule state requires explicit operator handoff')
        else:
            previous,_=scheduler.predecessor(previous_schedule,state,
                            config_sha256=previous_sha256,status_sha256=previous_status_sha256)
            require(previous['inventory_sha256']==inventory_sha256,
                    'Predecessor inventory differs from registration inventory')
        require(type(interval_seconds) is int and 900<=interval_seconds<=86400
                and type(timeout_seconds) is int and 60<=timeout_seconds<=28800,
                'Invalid acquisition schedule limits')
    else:
        require(not acknowledge and previous_schedule is None and previous_sha256 is None
                and previous_status_sha256 is None,
                'Source terms acknowledgement requires schedule state location')
    raw=priority.bounded_bytes(batch_root,'batch.json',priority.MAX_MANIFEST)
    require(cv.sha(raw)==pending.pin(batch_sha256),'Exact reader batch digest differs')
    batch=json.loads(raw,object_pairs_hook=priority.discovery.unique)
    require(isinstance(batch,dict) and set(batch)=={
        'schema','inventory_sha256','scan_sha256','ranking_sha256','max_pages','count_per_plan',
        'plans','proposed_sources','skipped_registered_snapshots','audio_downloaded','training_authorized'}
        and batch['schema']==READER_PLAN_BATCH and batch['inventory_sha256']==inventory_sha256
        and batch['audio_downloaded'] is False and batch['training_authorized'] is False,
        'Invalid reader batch or inventory binding')
    scan_pin=pending.pin(batch['scan_sha256'])
    count=batch['count_per_plan']
    budget=batch['max_pages']
    require(type(count) is int and 1<=count<=10 and type(budget) is int
            and 1<=budget<=MAX_READER_PLAN_PAGES and isinstance(batch['plans'],list)
            and (0 if demonstration_proposals_sha256 is not None else 1)<=len(batch['plans'])<=budget,
            'Invalid reader batch limits')
    ranking_raw=priority.bounded_bytes(batch_root,'ranking.json',priority.MAX_MANIFEST)
    require(cv.sha(ranking_raw)==pending.pin(batch['ranking_sha256']),'Ranked evidence digest differs')
    ranking=json.loads(ranking_raw,object_pairs_hook=priority.discovery.unique)
    require(isinstance(ranking,dict) and ranking.get('schema') in priority.RANKING_SCHEMAS
            and ranking.get('scan_sha256')==scan_pin
            and ranking.get('managed_inventory_sha256')==inventory_sha256
            and ranking.get('count_per_plan')==count
            and ranking.get('training_authorized') is False and ranking.get('audio_downloaded') is False
            and isinstance(ranking.get('ranked_pages'),list)
            and len(ranking['ranked_pages'])<=priority.discovery.MAX_SCAN_PAGES,
            'Invalid ranking binding')
    from . import librivox_reader_acquisition as reader
    previous_plans=[reader_plan(e) for e in entries.values() if e['kind']=='librivox-reader-source']
    existing=priority.covered_pages(previous_plans,ranking['schema'])
    original_keys={reader.original_key(row) for plan in previous_plans for row in plan['source_rows']}
    candidates=[]
    skipped=0
    for page in ranking['ranked_pages']:
        if len(candidates)>=budget:
            break
        require(isinstance(page,dict),'Invalid ranked page')
        offset,limit=page.get('offset'),page.get('limit')
        priority.discovery.query(offset,limit)
        digest=pending.pin(page.get('response_sha256'))
        if digest in existing:
            skipped+=1
            continue
        existing.add(digest)
        candidates.append(page)
    require(len(candidates)==len(batch['plans'])
            and type(batch['skipped_registered_snapshots']) is int
            and batch['skipped_registered_snapshots']==skipped,'Reader batch page sequence differs')
    proposals=[]
    all_plans=[]
    for page,row in zip(candidates,batch['plans']):
        ident=priority.source_id(scan_pin,page['offset'],ranking['schema'])
        require(ident not in entries and isinstance(row,dict),'Invalid generated source ID')
        root=canonical(batch_root/ident,directory=True)
        pin=pending.pin(row.get('plan_sha256'))
        entry={'id':ident,'kind':'librivox-reader-source','directory':root,'plan_sha256':pin}
        plan=reader_plan(entry)
        if ranking['schema'] in (priority.COMBINED_SCHEMA,priority.REVISIT_SCHEMA):
            require(plan['schema']==reader.COMBINED_PLAN,'Combined ranking requires combined acquisition plan')
            catalogue_raw=priority.bounded_bytes(root,'catalogue.json',priority.discovery.MAX_BYTES)
            _,chosen=reader.candidate_pool(catalogue_raw,page['offset'],page['limit'],count,combined=True)
            from collections import Counter
            require(page['candidate_count']==len(chosen) and page['reader_candidate_counts']==dict(Counter(r['reader_id'] for r in chosen)),
                    'Combined ranked candidate scope differs')
        else:
            require(plan['schema']!=reader.COMBINED_PLAN,'Combined plan requires combined ranking')
        if plan['schema'] in (reader.DEDUP_PLAN,reader.BACKFILL_PLAN,reader.EXPANDED_PLAN,reader.COMBINED_PLAN):
            require(plan['excluded_originals']==sorted(original_keys),
                    'Generated original exclusion history differs')
        new_keys={reader.original_key(row) for row in plan['source_rows']}
        require(not new_keys&original_keys,'Generated plan repeats a registered original')
        original_keys.update(new_keys)
        require(plan['catalogue_sha256']==page['response_sha256']
                and plan['offset']==page['offset'] and plan['limit']==page['limit']
                and plan['count']==count,'Generated plan catalogue binding differs')
        expected={'id':ident,'offset':page['offset'],'catalogue_sha256':page['response_sha256'],
                  'plan_sha256':pin,'verified_originals':len(plan['source_rows']),
                  'original_bytes':plan['original_bytes']}
        require(json.dumps(row,sort_keys=True)==json.dumps(expected,sort_keys=True),
                'Generated plan summary differs')
        all_plans.append(entry)
        if plan['source_rows']:
            require(local_status(entry)['status']=='not-provisioned',
                    'Inspect generated source before registration')
            proposals.append({**entry,'directory':str(root)})
        else:
            require(local_status(entry)['status']=='no-eligible-originals',
                    'Inspect empty generated source')
    require(proposals==batch['proposed_sources'],'Reader batch proposals differ')
    local_proposal_path=None
    if demonstration_proposals_sha256 is not None:
        from . import librivox_demonstration_registration as local
        local_proposal_path=canonical(batch_root.parent/'demonstration-plans',directory=True)
        require(not overlap(output,local_proposal_path) and not overlap(path,local_proposal_path),
                'Separate demonstration proposals from registration output and inventory')
        additions=local.entries_for_registration(local_proposal_path,entries,original_keys,
                     inventory_sha256=inventory_sha256,scan_sha256=scan_pin,
                     proposal_sha256=demonstration_proposals_sha256)
        require(not {p['id'] for p in proposals}&{p['id'] for p in additions},
                'Duplicate proposal ID')
        proposals.extend(additions)
        all_plans.extend(additions)
    require(bool(proposals),'Reader batch proposals are empty')
    source_doc=cv.read_json(path,64*1024)
    merged={**source_doc,'sources':source_doc['sources']+proposals}
    target=output/'inventory.json'
    require(len(merged['sources'])<=MAX_SOURCES and len(json.dumps(merged).encode())<64*1024,
            'New inventory exceeds capacity')
    validate_inventory(target,merged)
    def unchanged():
        require(cv.file_sha(path)==inventory_sha256
                and priority.bounded_bytes(batch_root,'batch.json',priority.MAX_MANIFEST)==raw
                and priority.bounded_bytes(batch_root,'ranking.json',priority.MAX_MANIFEST)==ranking_raw,
                'Registration evidence changed')
        for entry in all_plans:
            reader_plan(entry)
        if local_proposal_path is not None:
            require(cv.file_sha(canonical(local_proposal_path/'proposals.json'))==demonstration_proposals_sha256,
                    'Demonstration proposals changed')
            for entry in additions:
                local.verify_fixed(entry,reader_plan(entry))
    unchanged()
    output.mkdir(mode=0o700)
    write_jsonl(target,[merged])
    load(target)
    new_pin=cv.file_sha(target)
    config_pin=None
    if state is not None:
        config=output/'acquisition-schedule.json'
        schedule={'schema':scheduler.SCHEMA,'inventory':str(target),'inventory_sha256':new_pin,
                  'sources':[p['id'] for p in proposals],'acknowledge_source_terms':True,
                  'interval_seconds':interval_seconds,'timeout_seconds':timeout_seconds}
        write_jsonl(config,[schedule])
        cfg=scheduler.load(config,state)
        if previous_schedule is None:
            require(not (state/scheduler.FILENAME).exists()
                    and scheduler.read_status(state/scheduler.FILENAME,cfg)['status']=='waiting',
                    'Existing acquisition schedule state requires explicit operator handoff')
        else:
            previous,_=scheduler.predecessor(previous_schedule,state,
                            config_sha256=previous_sha256,status_sha256=previous_status_sha256)
            scheduler.validate_successor(previous,cfg)
        config_pin=cfg['config_sha256']
    unchanged()
    report={'schema':READER_REGISTRATION,'prior_inventory_sha256':inventory_sha256,
            'batch_sha256':batch_sha256,'inventory_sha256':new_pin,
            'registered_sources':len(proposals),'schedule_sha256':config_pin,
            'schedule_activated':False,'training_authorized':False}
    if demonstration_proposals_sha256 is not None:
        report['demonstration_proposals_sha256']=demonstration_proposals_sha256
        report['local_demonstration_sources']=len(additions)
    write_jsonl(output/'registration.json',[report])
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('list')
    p=sub.add_parser('status')
    p.add_argument('inventory',type=Path)
    p=sub.add_parser('rank-reader-pages')
    p.add_argument('inventory',type=Path)
    p.add_argument('scan',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--inventory-sha256',required=True)
    p.add_argument('--scan-sha256',required=True)
    p.add_argument('--combined',action='store_true',help='Revisit retained pages with both reader registries')
    p.add_argument('--count',type=int,default=10)
    p.add_argument('--workspace',type=Path)
    p.add_argument('--acoustic-history',type=Path)
    p.add_argument('--acoustic-history-sha256')
    p.add_argument('--review-history',type=Path)
    p.add_argument('--review-history-sha256')
    p=sub.add_parser('plan-reader-pages')
    p.add_argument('inventory',type=Path)
    p.add_argument('scan',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--inventory-sha256',required=True)
    p.add_argument('--scan-sha256',required=True)
    p.add_argument('--combined',action='store_true',help='Revisit retained pages with both reader registries')
    p.add_argument('--count',type=int,default=10)
    p.add_argument('--max-pages',type=int,default=MAX_READER_PLAN_PAGES)
    p.add_argument('--workspace',type=Path)
    p.add_argument('--acoustic-history',type=Path)
    p.add_argument('--acoustic-history-sha256')
    p.add_argument('--review-history',type=Path)
    p.add_argument('--review-history-sha256')
    p=sub.add_parser('register-reader-plans')
    p.add_argument('inventory',type=Path)
    p.add_argument('batch',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--inventory-sha256',required=True)
    p.add_argument('--batch-sha256',required=True)
    p.add_argument('--demonstration-proposals-sha256',help='Include pinned local demonstration proposals beside the legacy batch')
    p.add_argument('--schedule-state',type=Path)
    p.add_argument('--acknowledge-source-terms',action='store_true')
    p.add_argument('--interval-seconds',type=int,default=900)
    p.add_argument('--timeout-seconds',type=int,default=3600)
    p.add_argument('--previous-schedule',type=Path)
    p.add_argument('--previous-sha256')
    p.add_argument('--previous-status-sha256')
    for command in ('succeed-acquisition-schedule','queue-acquisition-successor'):
        p=sub.add_parser(command)
        p.add_argument('state',type=Path)
        p.add_argument('previous',type=Path)
        p.add_argument('successor',type=Path)
        p.add_argument('--previous-sha256',required=True)
        p.add_argument('--previous-status-sha256',required=True)
        p.add_argument('--successor-sha256',required=True)
    for command in ('verify','acquire','plan','prepare'):
        p=sub.add_parser(command)
        p.add_argument('inventory',type=Path)
        p.add_argument('source')
        if command in ('acquire','prepare'):
            p.add_argument('--acknowledge-source-terms',action='store_true')
        if command in ('plan','prepare'):
            if command=='prepare':
                p.add_argument('manifest',type=Path)
                p.add_argument('--speech-config',type=Path,required=True)
                p.add_argument('--model-fingerprint',required=True)
            else:
                p.add_argument('--count',type=int,default=8)
            p.add_argument('output',type=Path)
            p.add_argument('--workspace',type=Path)
    args=parser.parse_args(argv)
    progress=lambda message:print(message,file=sys.stderr,flush=True)
    if args.command=='list':
        result=catalogue()
    elif args.command=='rank-reader-pages':
        result=rank_reader_pages(args.inventory,args.scan,args.output,
                    inventory_sha256=args.inventory_sha256,scan_sha256=args.scan_sha256,
                    count=args.count,workspace=args.workspace,progress=progress,
                    acoustic_history_path=args.acoustic_history,acoustic_history_sha256=args.acoustic_history_sha256,
                    review_history_path=args.review_history,review_history_sha256=args.review_history_sha256,
                    combined=args.combined)
    elif args.command=='plan-reader-pages':
        result=plan_reader_pages(args.inventory,args.scan,args.output,
                    inventory_sha256=args.inventory_sha256,scan_sha256=args.scan_sha256,
                    count=args.count,max_pages=args.max_pages,workspace=args.workspace,progress=progress,
                    acoustic_history_path=args.acoustic_history,acoustic_history_sha256=args.acoustic_history_sha256,
                    review_history_path=args.review_history,review_history_sha256=args.review_history_sha256,
                    combined=args.combined)
    elif args.command=='register-reader-plans':
        result=register_reader_plans(args.inventory,args.batch,args.output,
                    inventory_sha256=args.inventory_sha256,batch_sha256=args.batch_sha256,
                    state=args.schedule_state,acknowledge=args.acknowledge_source_terms,
                    interval_seconds=args.interval_seconds,timeout_seconds=args.timeout_seconds,
                    previous_schedule=args.previous_schedule,previous_sha256=args.previous_sha256,
                    previous_status_sha256=args.previous_status_sha256,
                    demonstration_proposals_sha256=args.demonstration_proposals_sha256)
    elif args.command in ('succeed-acquisition-schedule','queue-acquisition-successor'):
        from . import licensed_acquisition_schedule as scheduler
        operation=(scheduler.succeed if args.command=='succeed-acquisition-schedule'
                   else scheduler.queue_successor)
        result=operation(args.state,args.previous,args.successor,
                    previous_sha256=args.previous_sha256,status_sha256=args.previous_status_sha256,
                    new_sha256=args.successor_sha256)
    else:
        path,entries=load(args.inventory)
        if args.command=='status':
            result=status(entries)
        else:
            if args.source not in entries:
                parser.error('Unknown source inventory ID')
            entry=entries[args.source]
            if args.command=='verify':
                result=local_status(entry,verify_bytes=True,progress=progress)
            elif args.command=='acquire':
                result=acquire(entry,acknowledge=args.acknowledge_source_terms,progress=progress)
            else:
                dispatch_intake(entry,args.command,args,path,entries)
                return
    print(json.dumps(result,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
