"""Rank exact demonstration targets from retained recurring discovery pages.

This report is advisory metadata, not an acquisition plan or rights grant.
Existing fixed receipts are replayed without reading or transferring audio.
"""
from . import librivox_demonstration_acquisition as demo
from . import librivox_reader_discovery as discovery
from . import librivox_reader_priority as priority
from . import librivox_acquisition as lv
from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from . import publisher_speech_pending as publisher

SCHEMA='gobshite.librivox-demonstration-targets.v1'
require=lv.require


def locator(row):
    return row['reader_id'],row['archive_item'],row['catalogue_filename']


def report(root,*,scan_sha256,attributed,entries,inventory_sha256):
    root=cv.canonical_dir(root)
    priority.replay(root,scan_sha256=scan_sha256,count=1)
    require(attributed['scan_sha256']==scan_sha256 and
            attributed['training_authorized'] is False,'Attribution scope differs')
    manager.pending.pin(inventory_sha256)
    registry=demo.evidence()
    weights={row['reader_id']:row['regional_weight'] for row in attributed['leads']}
    require(set(weights)=={key[0] for key in registry},'Demonstration weight scope differs')
    manifest=cv.read_json(root/'scan.json',priority.MAX_MANIFEST)
    require(cv.file_sha(root/'scan.json')==scan_sha256,'Demonstration scan digest differs')
    registered=set()
    fixed={}
    fixed_pins={}
    missing_fixed=[]
    for ident,entry in sorted(entries.items()):
        if entry['kind']=='librivox-reader-source':
            for row in manager.reader_plan(entry)['source_rows']:
                key=locator(row)
                if key in registry and demo.valid_source(row):
                    registered.add(key)
        elif entry['kind']=='librivox-source':
            source=manager.canonical(entry['directory'],directory=True,missing=True)
            path=source/'acquisition.json'
            if not path.exists() and not path.is_symlink() and not path.is_junction():
                missing_fixed.append(ident)
                continue
            path=publisher.child(source,'acquisition.json',lv.MAX_METADATA)
            pin=cv.file_sha(path)
            receipt=lv.recorded_source(source)
            require(cv.file_sha(path)==pin,'Fixed receipt changed')
            fixed_pins[ident]=pin
            for row in receipt['rows']:
                key=(row['archive_item'],row['file'],row['publisher_source'])
                fixed.setdefault(key,[]).append({'source_id':ident,'receipt_sha256':pin,
                    'original_id':row['id'],'size':row['size'],
                    'published_md5':row['published_md5'],'published_sha1':row['published_sha1'],
                    'actual_sha256':row['actual_sha256']})
    targets=[]
    seen=set()
    for page in manifest['pages']:
        raw=priority.bounded_bytes(root,page['snapshot'],discovery.MAX_BYTES)
        require(cv.sha(raw)==page['response_sha256'],'Demonstration page digest differs')
        _,rows=demo.candidates(raw,page['offset'],page['limit'],10)
        for row in rows:
            key=locator(row)
            require(key not in seen,'Repeated demonstration across catalogue pages')
            seen.add(key)
            evidence=registry[key]
            sources=fixed.get((row['archive_item'],row['catalogue_filename'],
                               row['publisher_source']),[])
            targets.append({**row,'section_ordinal':evidence['section_ordinal'],
                'regional_lead':evidence['regional_lead'],
                'regional_weight':weights[row['reader_id']],
                'offset':page['offset'],'limit':page['limit'],
                'snapshot':page['snapshot'],'page_sha256':page['response_sha256'],
                'already_registered':key in registered,'fixed_receipt_candidates':sources})
    targets.sort(key=lambda row:(row['already_registered'],row['regional_lead'] is None,
                 -row['regional_weight'],not bool(row['fixed_receipt_candidates']),
                 int(row['reader_id']),row['offset']))
    require(cv.file_sha(root/'scan.json')==scan_sha256,'Demonstration scan changed')
    for ident,pin in fixed_pins.items():
        require(cv.file_sha(entries[ident]['directory']/'acquisition.json')==pin,
                'Fixed receipt changed')
    return {'schema':SCHEMA,'registry':demo.REGISTRY,
            'registry_sha256':cv.row_hash([[list(k),v] for k,v in registry.items()]),
            'scan_sha256':scan_sha256,'inventory_sha256':inventory_sha256,
            'attribution_sha256':cv.row_hash(attributed),'fixed_receipt_pins':fixed_pins,
            'fixed_sources_without_receipt':missing_fixed,
            'targets':targets,'exact_matches':len(targets),
            'unregistered_matches':sum(not row['already_registered'] for row in targets),
            'unregistered_with_fixed_receipt':sum(not row['already_registered'] and
                bool(row['fixed_receipt_candidates']) for row in targets),
            'audio_verified':False,'audio_downloaded':False,'training_authorized':False}
