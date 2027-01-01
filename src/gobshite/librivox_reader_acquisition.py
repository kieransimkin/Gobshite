"""Verify catalogue leads against retained archive metadata, then acquire a pinned plan.

Metadata attribution is a lead, not independent accent or identity confirmation.
This separate source receipt does not authorize preparation or training.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import sys

from . import librivox_acquisition as lv
from . import librivox_reader_discovery as reader
from . import licensed_speech_pending as cv
from . import publisher_speech_pending as publisher
from .dataset import write_jsonl

PLAN='gobshite.librivox-reader-acquisition-plan.v1'
DEDUP_PLAN='gobshite.librivox-reader-acquisition-plan.v2'
MAX_EXCLUDED_ORIGINALS=360
RECEIPT='gobshite.librivox-reader-acquisition-receipt.v1'
MAX_LEADS=10
MAX_CHECKED_LEADS=2*MAX_LEADS
BACKFILL_PLAN='gobshite.librivox-reader-acquisition-plan.v3'
DEMONSTRATION_PLAN='gobshite.librivox-reader-acquisition-plan.v4'
MAX_PLAN=2*1024**2
RESERVED=re.compile(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])',re.I)
require=lv.require


def scope(rows):
    result={}
    for row in rows:
        result.setdefault(row['archive_item'],set()).add(row['catalogue_filename'])
    return result


def candidates(raw,offset,limit,count):
    require(type(count) is int and 1<=count<=MAX_LEADS,'Bound plan to 1–10 catalogue leads')
    return candidate_pool(raw,offset,limit,count)


def candidate_pool(raw,offset,limit,count):
    require(type(count) is int and 1<=count<=MAX_CHECKED_LEADS,'Invalid candidate pool budget')
    report=reader.inspect(raw,offset=offset,limit=limit)
    buckets={}
    for row in report['source_rows']:
        buckets.setdefault(row['reader_id'],[]).append(row)
    chosen=[]
    used=set()
    # One round per reader, then another, until the bounded metadata budget.
    while len(chosen)<count and any(buckets.values()):
        for rows in buckets.values():
            while rows:
                row=rows.pop(0)
                name=row['catalogue_filename']
                key=name.casefold()
                if key in used or RESERVED.fullmatch(name.split('.')[0]):
                    continue
                chosen.append(row)
                used.add(key)
                break
            if len(chosen)==count:
                break
    return report,chosen


def snapshot_name(item):
    return 'archive-'+cv.sha(item.encode())+'.json'


def original(row,raw):
    require(isinstance(raw,bytes) and 0<len(raw)<=lv.MAX_METADATA,'Invalid bounded archive metadata')
    doc=json.loads(raw,object_pairs_hook=lv.unique)
    require(isinstance(doc,dict) and isinstance(doc.get('metadata'),dict)
            and doc['metadata'].get('identifier')==row['archive_item']
            and isinstance(doc.get('files'),list) and len(doc['files'])<=4096,
            'Archive item metadata differs')
    matches=[]
    for file in doc['files']:
        require(isinstance(file,dict) and isinstance(file.get('name'),str),'Invalid archive file record')
        if file['name']==row['catalogue_filename']:
            matches.append(file)
    require(len(matches)<=1,'Repeated archive file record')
    if not matches:
        return None,'missing-original'
    file=matches[0]
    if file.get('source')!='original':
        return None,'not-original'
    size=file.get('size')
    require(isinstance(size,str) and size.isascii() and size.isdigit() and len(size)<=10,
            'Invalid original byte count')
    if not 0<int(size)<=lv.MAX_FILE:
        return None,'outside-file-budget'
    md5,sha1=file.get('md5'),file.get('sha1')
    require(isinstance(md5,str) and re.fullmatch(r'[a-f0-9]{32}',md5)
            and isinstance(sha1,str) and re.fullmatch(r'[a-f0-9]{40}',sha1),
            'Missing archive integrity digests')
    name=row['catalogue_filename']
    return {**row,'id':cv.row_hash([row['archive_item'],name,md5,sha1])[:24],
            'file':name,'url':lv.BASE+row['archive_item']+'/'+name,
            'size':int(size),'published_md5':md5,'published_sha1':sha1,
            'archive_metadata_sha256':cv.sha(raw),'original_verified':True},None


def original_key(row):
    """Early duplicate signal, not an independently verified audio hash."""
    return cv.row_hash([row['published_md5'],row['published_sha1'],row['size']])


def exclusion_keys(values):
    require(isinstance(values,list) and len(values)<=MAX_EXCLUDED_ORIGINALS
            and all(isinstance(pin,str) and cv.HEX.fullmatch(pin) for pin in values)
            and values==sorted(set(values)),'Invalid original exclusion keys')
    return set(values)


def build(raw,snapshots,*,offset,limit,count,excluded_originals=None):
    excluded=set() if excluded_originals is None else exclusion_keys(excluded_originals)
    report,chosen=candidates(raw,offset,limit,count)
    require(set(snapshots)==set(scope(chosen)),'Archive snapshot scope differs')
    rows=[]
    omitted={}
    used=set()
    total=0
    for lead in chosen:
        row,reason=original(lead,snapshots[lead['archive_item']])
        if row is not None:
            # Published digests are only an early duplicate signal.
            pair=(row['published_md5'],row['published_sha1'])
            if original_key(row) in excluded:
                reason='duplicate-registered-original'
            elif pair in used:
                reason='duplicate-published-digests'
            elif total+row['size']>lv.MAX_TOTAL:
                reason='outside-total-budget'
            else:
                used.add(pair)
                total+=row['size']
                rows.append(row)
        if reason:
            omitted[reason]=omitted.get(reason,0)+1
    result={'schema':PLAN if excluded_originals is None else DEDUP_PLAN,
            'offset':offset,'limit':limit,'count':count,
            'catalogue_sha256':report['response_sha256'],
            'archive_metadata_sha256':{item:cv.sha(data) for item,data in snapshots.items()},
            'catalogue_leads':len(report['source_rows']),'checked_leads':len(chosen),
            'omitted':omitted,'source_rows':rows,'original_bytes':total,
            'training_authorized':False,'audio_downloaded':False}
    if excluded_originals is not None:
        result['excluded_originals']=excluded_originals
    return result


def backfill(raw,metadata,*,offset,limit,count,excluded_originals):
    """Replay an accepted-original target with a bounded, deterministic reserve."""
    require(type(count) is int and 1<=count<=MAX_LEADS,'Bound plan to 1–10 catalogue leads')
    excluded=exclusion_keys(excluded_originals)
    report,pool=candidate_pool(raw,offset,limit,2*count)
    authorized=scope(pool)
    snapshots={}
    rows=[]
    omitted={}
    used=set()
    checked=0
    total=0
    for lead in pool:
        if len(rows)==count:
            break
        item=lead['archive_item']
        if item not in snapshots:
            snapshots[item]=metadata(item,authorized=authorized)
        checked+=1
        row,reason=original(lead,snapshots[item])
        if row is not None:
            pair=(row['published_md5'],row['published_sha1'])
            if original_key(row) in excluded:
                reason='duplicate-registered-original'
            elif pair in used:
                reason='duplicate-published-digests'
            elif total+row['size']>lv.MAX_TOTAL:
                reason='outside-total-budget'
            else:
                used.add(pair)
                total+=row['size']
                rows.append(row)
        if reason:
            omitted[reason]=omitted.get(reason,0)+1
    return {'schema':BACKFILL_PLAN,'offset':offset,'limit':limit,'count':count,
            'catalogue_sha256':report['response_sha256'],
            'archive_metadata_sha256':{item:cv.sha(data) for item,data in snapshots.items()},
            'catalogue_leads':len(report['source_rows']),'checked_leads':checked,
            'candidate_budget':2*count,'omitted':omitted,'source_rows':rows,
            'original_bytes':total,'excluded_originals':excluded_originals,
            'training_authorized':False,'audio_downloaded':False}


def create_plan(root,raw,*,offset=0,limit=reader.MAX_PAGE,count=MAX_LEADS,progress=None,
                excluded_originals=None,backfill_candidates=False,demonstrations=False):
    require(type(demonstrations) is bool and (not demonstrations or
            (not backfill_candidates and excluded_originals is None)),
            'Demonstration policy is separate from legacy backfill')
    if excluded_originals is not None:
        exclusion_keys(excluded_originals)
    require(type(backfill_candidates) is bool and (not backfill_candidates or excluded_originals is not None),
            'Backfill requires explicit original exclusions')
    root=Path(root)
    require(root.is_absolute() and root.resolve()==root and root.parent.is_dir()
            and not root.exists() and not root.is_symlink() and not root.is_junction(),
            'Choose a fresh private plan directory')
    from . import librivox_demonstration_acquisition as demo
    _,chosen=(demo.candidates(raw,offset,limit,count) if demonstrations else candidates(raw,offset,limit,count))
    authorized=scope(chosen)
    metadata_budget=MAX_CHECKED_LEADS if backfill_candidates else MAX_LEADS
    require(shutil.disk_usage(root.parent).free>=lv.RESERVE+reader.MAX_BYTES+metadata_budget*lv.MAX_METADATA+MAX_PLAN,
            'Insufficient metadata disk reserve')
    root.mkdir(mode=0o700)
    with (root/'catalogue.json').open('xb') as stream:
        stream.write(raw)
    def fetch(item,*,authorized):
        if progress:
            progress('Checking archive original-file metadata')
        data=lv.fetch_metadata(item,authorized=authorized)
        require(0<len(data)<=lv.MAX_METADATA,'Archive metadata outside budget')
        with (root/snapshot_name(item)).open('xb') as stream:
            stream.write(data)
        return data
    if demonstrations:
        snapshots={item:fetch(item,authorized=authorized) for item in authorized}
        plan=demo.build(raw,snapshots,offset=offset,limit=limit,count=count)
    elif backfill_candidates:
        plan=backfill(raw,fetch,offset=offset,limit=limit,count=count,
                      excluded_originals=excluded_originals)
    else:
        snapshots={item:fetch(item,authorized=authorized) for item in authorized}
        plan=build(raw,snapshots,offset=offset,limit=limit,count=count,
                   excluded_originals=excluded_originals)
    write_jsonl(root/'plan.json',[plan])
    return plan


def read_plan(root):
    root=cv.canonical_dir(root)
    path=publisher.child(root,'plan.json',MAX_PLAN)
    plan=cv.read_json(path,MAX_PLAN)
    require(isinstance(plan,dict) and plan.get('schema') in (PLAN,DEDUP_PLAN,BACKFILL_PLAN,DEMONSTRATION_PLAN),
            'Wrong reader acquisition plan')
    excluded=plan.get('excluded_originals') if plan['schema'] in (DEDUP_PLAN,BACKFILL_PLAN) else None
    if plan['schema'] in (DEDUP_PLAN,BACKFILL_PLAN):
        exclusion_keys(excluded)
    raw=publisher.child(root,'catalogue.json',reader.MAX_BYTES).read_bytes()
    if plan['schema']==DEMONSTRATION_PLAN:
        from . import librivox_demonstration_acquisition as demo
        _,chosen=demo.candidates(raw,plan['offset'],plan['limit'],plan['count'])
        snapshots={item:publisher.child(root,snapshot_name(item),lv.MAX_METADATA).read_bytes()
                   for item in scope(chosen)}
        expected=demo.build(raw,snapshots,offset=plan['offset'],limit=plan['limit'],count=plan['count'])
        require(json.dumps(expected,sort_keys=True)==json.dumps(plan,sort_keys=True),
                'Demonstration acquisition plan or metadata differs')
        return plan
    if plan['schema']==BACKFILL_PLAN:
        def retained(item,*,authorized):
            return publisher.child(root,snapshot_name(item),lv.MAX_METADATA).read_bytes()
        expected=backfill(raw,retained,offset=plan['offset'],limit=plan['limit'],
                          count=plan['count'],excluded_originals=excluded)
        require(json.dumps(expected,sort_keys=True)==json.dumps(plan,sort_keys=True),
                'Reader acquisition plan or metadata differs')
        return plan
    _,chosen=candidates(raw,plan['offset'],plan['limit'],plan['count'])
    snapshots={item:publisher.child(root,snapshot_name(item),lv.MAX_METADATA).read_bytes()
               for item in scope(chosen)}
    require(build(raw,snapshots,offset=plan['offset'],limit=plan['limit'],count=plan['count'],
                  excluded_originals=excluded)==plan,
            'Reader acquisition plan or metadata differs')
    return plan


def recorded_source(root,*,plan_sha256):
    """Validate plan and receipt without requiring every original chapter copy."""
    root=cv.canonical_dir(root)
    plan=read_plan(root)
    require(isinstance(plan_sha256,str) and cv.HEX.fullmatch(plan_sha256)
            and cv.file_sha(root/'plan.json')==plan_sha256,'Exact plan authorization differs')
    doc=cv.read_json(publisher.child(root,'acquisition.json',MAX_PLAN),MAX_PLAN)
    require(isinstance(doc,dict) and set(doc)=={'schema','plan_sha256','rows','training_eligible'}
            and doc['schema']==RECEIPT and doc['plan_sha256']==plan_sha256
            and doc['training_eligible'] is False and isinstance(doc['rows'],list)
            and len(doc['rows'])==len(plan['source_rows'])>0,'Invalid reader acquisition receipt')
    for row,record in zip(plan['source_rows'],doc['rows']):
        pin=record.get('actual_sha256')
        require(isinstance(pin,str) and cv.HEX.fullmatch(pin) and record=={**row,'actual_sha256':pin},
                'Reader original receipt differs')
    return doc


def receipt(root,*,plan_sha256,verify_bytes=False):
    root=cv.canonical_dir(root)
    doc=recorded_source(root,plan_sha256=plan_sha256)
    for row in doc['rows']:
        pin=row['actual_sha256']
        file=publisher.child(root,row['file'],lv.MAX_FILE)
        part=root/(row['file']+'.part')
        require(file.stat().st_size==row['size'] and not part.exists()
                and not part.is_symlink() and not part.is_junction(),'Missing or ambiguous original file')
        if verify_bytes:
            require(cv.file_sha(file)==pin and publisher.digest(file,'md5')==row['published_md5']
                    and publisher.digest(file,'sha1')==row['published_sha1'],'Retained original checksum differs')
    return doc


def acquire(root,*,plan_sha256,acknowledge=False,progress=None):
    if not acknowledge:
        raise PermissionError('Confirm applicable local rights for exact reader acquisition plan')
    from .daemon import Lease
    root=cv.canonical_dir(root)
    with Lease(lv.path_ok(root/'acquisition.lock')):
        plan=read_plan(root)
        require(isinstance(plan_sha256,str) and cv.HEX.fullmatch(plan_sha256)
                and cv.file_sha(root/'plan.json')==plan_sha256,'Exact plan authorization differs')
        if (root/'acquisition.json').exists():
            return receipt(root,plan_sha256=plan_sha256,verify_bytes=True)
        rows=plan['source_rows']
        require(bool(rows),'No verified original chapter eligible')
        expected={'catalogue.json','plan.json','acquisition.lock',
                  *(snapshot_name(item) for item in plan['archive_metadata_sha256'])}
        require({p.name for p in root.iterdir()}==expected,
                'Inspect incomplete reader acquisition; do not replay')
        require(shutil.disk_usage(root).free>=lv.RESERVE+plan['original_bytes']+MAX_PLAN,
                'Insufficient original retention reserve')
        authorized=scope(rows)
        results=[]
        for row in rows:
            require(read_plan(root)==plan and cv.file_sha(root/'plan.json')==plan_sha256,
                    'Reader plan changed during acquisition')
            results.append(lv.fetch_original(root,row,authorized=authorized,progress=progress))
        require(read_plan(root)==plan and cv.file_sha(root/'plan.json')==plan_sha256,
                'Reader plan changed before publication')
        doc={'schema':RECEIPT,'plan_sha256':plan_sha256,'rows':results,'training_eligible':False}
        write_jsonl(root/'acquisition.json',[doc])
        return receipt(root,plan_sha256=plan_sha256,verify_bytes=True)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('plan')
    p.add_argument('directory',type=Path)
    p.add_argument('--offset',type=int,default=0)
    p.add_argument('--limit',type=int,default=reader.MAX_PAGE)
    p.add_argument('--count',type=int,default=MAX_LEADS)
    p.add_argument('--snapshot',type=Path)
    p.add_argument('--demonstrations',action='store_true',help='Use exact publisher-linked demonstration recordings')
    for cmd in ('acquire','verify'):
        p=sub.add_parser(cmd)
        p.add_argument('directory',type=Path)
        p.add_argument('--plan-sha256',required=True)
        if cmd=='acquire':
            p.add_argument('--acknowledge-source-terms',action='store_true')
    args=parser.parse_args(argv)
    progress=lambda m:print(m,file=sys.stderr,flush=True)
    if args.command=='plan':
        if args.snapshot is None:
            raw=reader.fetch(args.offset,args.limit)
        else:
            path=args.snapshot
            require(path.is_absolute() and path.resolve()==path and path.is_file()
                    and 0<path.stat().st_size<=reader.MAX_BYTES,'Invalid catalogue snapshot')
            raw=path.read_bytes()
        plan=create_plan(args.directory,raw,offset=args.offset,limit=args.limit,
                         count=args.count,progress=progress,demonstrations=args.demonstrations)
        result={'plan_sha256':cv.file_sha(args.directory/'plan.json'),
                'verified_original_leads':len(plan['source_rows']),
                'original_bytes':plan['original_bytes'],'training_eligible':False}
    else:
        doc=(acquire(args.directory,plan_sha256=args.plan_sha256,
                     acknowledge=args.acknowledge_source_terms,progress=progress)
             if args.command=='acquire' else receipt(args.directory,plan_sha256=args.plan_sha256,
                                                      verify_bytes=True))
        result={'original_files':len(doc['rows']),'original_bytes':sum(r['size'] for r in doc['rows']),
                'training_eligible':False}
    print(json.dumps(result,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
