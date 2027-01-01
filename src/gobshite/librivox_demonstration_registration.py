"""Validate explicitly selected local demonstration proposals for registration.

No audio reads or network calls. Actual byte verification remains in acquisition.
"""
import json
from pathlib import Path

from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from . import librivox_acquisition as lv
from . import librivox_reader_acquisition as reader
from . import librivox_reader_priority as priority
from . import librivox_demonstration_proposals as proposals

require=manager.require


def verify_fixed(entry,plan):
    source=manager.canonical(entry['fixed_source_directory'],directory=True)
    pin=manager.pending.pin(entry['fixed_receipt_sha256'])
    raw=priority.bounded_bytes(source,'acquisition.json',lv.MAX_METADATA)
    require(cv.sha(raw)==pin,'Fixed source receipt digest differs')
    receipt=lv.recorded_source(source)
    require(json.loads(raw,object_pairs_hook=lv.unique)==receipt,'Fixed receipt changed')
    fixed_raw=priority.bounded_bytes(source,'discovery.json',lv.MAX_METADATA)
    require(cv.sha(fixed_raw)==receipt['discovery_sha256'],'Fixed discovery digest differs')
    discovery=json.loads(fixed_raw,object_pairs_hook=lv.unique)
    require(plan['schema']==reader.DEMONSTRATION_PLAN and bool(plan['source_rows']),
            'Local reuse requires a nonempty demonstration plan')
    require(all(discovery['metadata_sha256'].get(item)==digest
                for item,digest in plan['archive_metadata_sha256'].items()),
            'Fixed metadata does not match demonstration plan')
    records={(row['archive_item'],row['file']):row for row in receipt['rows']}
    for row in plan['source_rows']:
        original=records.get((row['archive_item'],row['file']))
        require(original is not None and all(original[k]==row[k] for k in
                ('id','publisher_source','size','published_md5','published_sha1')),
                'No exact fixed original for demonstration plan')
    require(cv.file_sha(source/'acquisition.json')==pin,'Fixed source receipt changed')


def entries_for_registration(root,entries,original_keys,*,inventory_sha256,scan_sha256,proposal_sha256):
    root=manager.canonical(root,directory=True)
    raw=priority.bounded_bytes(root,'proposals.json',priority.MAX_MANIFEST)
    require(cv.sha(raw)==manager.pending.pin(proposal_sha256),'Exact demonstration proposal digest differs')
    report=json.loads(raw,object_pairs_hook=lv.unique)
    require(isinstance(report,dict) and report.get('schema')==proposals.SCHEMA
            and report.get('inventory_sha256')==inventory_sha256
            and report.get('scan_sha256')==scan_sha256 and report.get('new_scan') is True
            and report.get('audio_downloaded') is False and report.get('training_authorized') is False
            and isinstance(report.get('proposals'),list)
            and 0<len(report['proposals'])<=proposals.MAX_PAGES,
            'Invalid local demonstration proposal binding')
    manager.pending.pin(report['targets_sha256'])
    count=report['candidate_count']
    require(type(count) is int and 1<=count<=reader.MAX_LEADS,'Invalid local proposal candidate count')
    used=set(original_keys)
    additions=[]
    seen=set(entries)
    for proposal in report['proposals']:
        require(isinstance(proposal,dict) and set(proposal)=={
                'id','kind','directory','plan_sha256','fixed_source_id',
                'fixed_receipt_sha256','originals','original_bytes'}
                and proposal['kind']=='librivox-reader-source','Invalid local proposal entry')
        ident=proposal['id']
        require(isinstance(ident,str) and ident not in seen,'Duplicate local proposal ID')
        directory=manager.canonical(proposal['directory'],directory=True)
        require(directory.parent==root and directory.name==ident,'Local proposal directory differs')
        fixed=entries.get(proposal['fixed_source_id'])
        require(fixed is not None and fixed['kind']=='librivox-source','Unknown fixed source')
        entry={'id':ident,'kind':'librivox-reader-source','directory':str(directory),
               'plan_sha256':manager.pending.pin(proposal['plan_sha256']),
               'fixed_source_directory':str(fixed['directory']),
               'fixed_receipt_sha256':manager.pending.pin(proposal['fixed_receipt_sha256'])}
        plan=manager.reader_plan(entry)
        require(ident==f"demo-{scan_sha256[:16]}-{plan['offset']:07d}"
                and plan['count']<=count and plan['catalogue_leads']==plan['count']
                and len(plan['source_rows'])==plan['count']
                and type(proposal['originals']) is int and proposal['originals']==len(plan['source_rows'])
                and type(proposal['original_bytes']) is int and proposal['original_bytes']==plan['original_bytes'],
                'Local proposal plan binding differs')
        verify_fixed(entry,plan)
        keys={reader.original_key(row) for row in plan['source_rows']}
        require(not keys&used,'Generated plan repeats a registered original')
        used.update(keys)
        require(manager.local_status({**entry,'directory':directory})['status']=='not-provisioned',
                'Inspect local proposal before registration')
        additions.append(entry)
        seen.add(ident)
    require(cv.file_sha(root/'proposals.json')==proposal_sha256,'Local proposal changed')
    return additions
