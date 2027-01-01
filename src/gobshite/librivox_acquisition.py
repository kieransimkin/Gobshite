"""Acquire a fixed publisher-listed LibriVox regional speech collection.

Discovery is metadata only; acquisition requires separate source terms consent.
Original chapters are retained, not automatically approved or excerpted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import licensed_speech_pending as cv
from .dataset import write_jsonl
from .vctk_acquisition import path_ok

SCHEMA='gobshite.librivox-regional-source-acquisition.v1'
DISCOVERY='gobshite.librivox-regional-discovery.v1'
LICENSE='https://librivox.org/pages/public-domain/'
BASE='https://www.archive.org/download/'
METADATA='https://archive.org/metadata/'
MAX_METADATA=2*1024**2
MAX_FILE=16*1024**2
MAX_TOTAL=128*1024**2
RESERVE=12*2**30
CHUNK=1024**2
WORKS={
    'dialect_accent_0909_librivox':(
        'https://librivox.org/celebration-of-dialects-and-accents-vol-1/',
        {
            'dialectaccent_vol_01_02poh.mp3':(2,'Irish English'),
            'dialectaccent_vol_01_04rg.mp3':(4,'Received Pronunciation'),
            'dialectaccent_vol_01_09py.mp3':(9,'South-East London'),
            'dialectaccent_vol_01_11djc1.mp3':(11,'Black Country (qualified publisher label)'),
            'dialectaccent_vol_01_26sjb.mp3':(26,'Southern English'),
            'dialectaccent_vol_01_31db.mp3':(31,'Northern Ireland'),
        }),
    'celebration_dialects_accents_vol2_1312_librivox':(
        'https://librivox.org/celebration-of-dialects-and-accents-vol-2-by-aesop/',
        {
            'dialectaccent_vol02_jcm_128kb.mp3':(8,'Lancashire'),
            'dialectaccent_vol02_njb_128kb.mp3':(13,'Mid-Atlantic British (mixed lead)'),
            'dialectaccent_vol02_se_128kb.mp3':(18,'Received Pronunciation'),
            'dialectaccent_vol02_sl_128kb.mp3':(20,'Mid-England'),
        }),
}


def require(ok,message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    obj={}
    for k,v in pairs:
        require(k not in obj,'Duplicate archive metadata key')
        obj[k]=v
    return obj


def destination(url,item=None,file=None):
    """Allow only HTTPS Archive.org or numbered storage hosts and exact object."""
    p=urlsplit(url)
    if p.scheme!='https' or p.username or p.password or p.port not in (None,443) or p.query or p.fragment:
        return False
    if item is None:
        return False
    if file is None:
        return p.hostname in ('archive.org','www.archive.org') and p.path=='/metadata/'+item
    if p.hostname in ('archive.org','www.archive.org'):
        return p.path==f'/download/{item}/{file}'
    if not re.fullmatch(r'ia[0-9]+\.us\.archive\.org',p.hostname or ''):
        return False
    return bool(re.fullmatch(r'/[0-9]+/items/'+re.escape(item+'/'+file),p.path))


class RestrictedRedirect(HTTPRedirectHandler):
    def __init__(self,item,file=None):
        self.item=item
        self.file=file

    def redirect_request(self,req,fp,code,msg,headers,newurl):
        require(destination(newurl,self.item,self.file),'Unexpected Archive.org redirect')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def response(item,file=None,*,opener=None,authorized=None):
    url=METADATA+item if file is None else BASE+item+'/'+file
    if authorized is None:
        require(item in WORKS and (file is None or file in WORKS[item][1]),'Unknown publisher object')
    else:
        # Dynamic callers must supply their validated, bounded plan scope.
        require(isinstance(item,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,199}',item)
                and item in authorized and (file is None or
                    (isinstance(file,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,199}\.mp3',file)
                     and file in authorized[item])),'Unknown authorized publisher object')
    opener=opener or build_opener(RestrictedRedirect(item,file))
    return opener.open(Request(url,headers={'Accept-Encoding':'identity',
                     'User-Agent':'Gobshite licensed speech research'}),timeout=60)


def checked_response(stream,item,file=None):
    require(stream.status==200 and destination(stream.geturl(),item,file)
            and stream.headers.get('Content-Encoding','identity').lower()=='identity'
            and stream.headers.get('Content-Range') is None,'Unexpected Archive.org response')


def fetch_metadata(item,*,opener=None,authorized=None):
    with response(item,opener=opener,**({} if authorized is None else {'authorized':authorized})) as stream:
        checked_response(stream,item)
        raw=stream.read(MAX_METADATA+1)
    require(0<len(raw)<=MAX_METADATA,'Archive metadata outside budget')
    return raw


def parse_metadata(item,raw):
    require(item in WORKS and 0<len(raw)<=MAX_METADATA,'Unknown or oversized archive metadata')
    obj=json.loads(raw,object_pairs_hook=unique)
    require(isinstance(obj,dict) and isinstance(obj.get('metadata'),dict)
            and obj['metadata'].get('identifier')==item
            and isinstance(obj.get('files'),list) and len(obj['files'])<=4096,
            'Invalid publisher archive metadata')
    files={}
    for record in obj['files']:
        require(isinstance(record,dict) and isinstance(record.get('name'),str),'Invalid file record')
        name=record['name']
        if name in WORKS[item][1]:
            require(name not in files,'Repeated publisher file')
            files[name]=record
    publisher,leads=WORKS[item]
    rows=[]
    for name,(chapter,lead) in leads.items():
        record=files.get(name)
        # Publisher-linked derivatives must not be relabelled as originals.
        if not record or record.get('source')!='original':
            continue
        size=record.get('size')
        require(isinstance(size,str) and size.isascii() and size.isdigit()
                and 0<int(size)<=MAX_FILE,'Invalid publisher original size')
        md5,sha1=record.get('md5'),record.get('sha1')
        require(isinstance(md5,str) and re.fullmatch('[a-f0-9]{32}',md5)
                and isinstance(sha1,str) and re.fullmatch('[a-f0-9]{40}',sha1),
                'Missing archive integrity digests')
        rows.append({'id':cv.row_hash([item,name,md5,sha1])[:24],
                     'archive_item':item,'file':name,'chapter':chapter,'dialect_lead':lead,
                     'publisher_source':publisher,'url':BASE+item+'/'+name,
                     'size':int(size),'published_md5':md5,'published_sha1':sha1,
                     'accent_confirmed':False,'training_eligible':False})
    return rows


def discover(snapshots):
    require(set(snapshots)==set(WORKS),'Require both publisher metadata snapshots')
    rows=[row for item in WORKS for row in parse_metadata(item,snapshots[item])]
    require(len(rows)<=10 and sum(r['size'] for r in rows)<=MAX_TOTAL,'Discovery exceeds quota')
    return {'schema':DISCOVERY,'publisher':'LibriVox Volunteers','license_reference':LICENSE,
            'material_kind':'scripted-read-speech','source_rows':rows,
            'metadata_sha256':{i:cv.sha(raw) for i,raw in snapshots.items()},
            'publisher_leads':sum(len(v[1]) for v in WORKS.values()),
            'training_eligible':False}


def fetch_original(root,row,*,opener=None,progress=None,authorized=None):
    name=row['file']
    target=path_ok(root/name)
    part=path_ok(root/(name+'.part'))
    require(not target.exists() and not part.exists(),'Inspect existing publisher original')
    require(shutil.disk_usage(root).free>=RESERVE+row['size'],'Insufficient disk reserve')
    hashes=[hashlib.new(a,usedforsecurity=False) for a in ('md5','sha1','sha256')]
    with response(row['archive_item'],name,opener=opener,
                  **({} if authorized is None else {'authorized':authorized})) as stream:
        checked_response(stream,row['archive_item'],name)
        require(stream.headers.get('Content-Length')==str(row['size']),'Publisher content length differs')
        remaining=row['size']
        last=time.monotonic()
        with part.open('xb') as out:
            while remaining:
                block=stream.read(min(CHUNK,remaining))
                if not block:
                    raise OSError('Interrupted publisher transfer; partial retained')
                out.write(block)
                for h in hashes:
                    h.update(block)
                remaining-=len(block)
                if time.monotonic()-last>=10:
                    require(shutil.disk_usage(root).free>=RESERVE+remaining,'Concurrent disk pressure')
                    if progress:
                        progress(f'Publisher chapter: {row["size"]-remaining}/{row["size"]} bytes')
                    last=time.monotonic()
            out.flush();os.fsync(out.fileno())
        require(not stream.read(1),'Unexpected extra publisher bytes')
    md5,sha1,sha256=(h.hexdigest() for h in hashes)
    require((md5,sha1)==(row['published_md5'],row['published_sha1']),'Publisher checksum differs')
    require(shutil.disk_usage(root).free>=RESERVE,'Insufficient disk reserve at publication')
    os.link(part,target);part.unlink()
    return {**row,'actual_sha256':sha256}


def snapshot_path(root,item):
    return root/(item+'.metadata.json')


def recorded_source(root):
    """Validate the source metadata and receipt without requiring every MP3 copy."""
    root=cv.canonical_dir(root)
    doc=cv.read_json(path_ok(root/'acquisition.json'),MAX_METADATA)
    snapshots={}
    for item in WORKS:
        p=path_ok(snapshot_path(root,item))
        require(p.is_file() and 0<p.stat().st_size<=MAX_METADATA,'Missing bounded metadata snapshot')
        snapshots[item]=p.read_bytes()
    plan=discover(snapshots)
    require(plan['source_rows'] and cv.read_json(path_ok(root/'discovery.json'),MAX_METADATA)==plan,
            'Discovery evidence changed')
    require(isinstance(doc,dict) and set(doc)=={'schema','discovery_sha256','rows','training_eligible'}
            and doc['schema']==SCHEMA and doc['training_eligible'] is False
            and doc['discovery_sha256']==cv.file_sha(root/'discovery.json')
            and isinstance(doc['rows'],list) and len(doc['rows'])==len(plan['source_rows']),
            'Invalid acquisition receipt')
    for row,record in zip(plan['source_rows'],doc['rows']):
        pin=record.get('actual_sha256')
        require(isinstance(pin,str) and cv.HEX.fullmatch(pin) and record=={**row,'actual_sha256':pin},
                'Publisher receipt differs')
    return doc


def receipt(root,*,verify_bytes=False,progress=None):
    root=cv.canonical_dir(root)
    doc=recorded_source(root)
    for row in doc['rows']:
        pin=row['actual_sha256']
        file=path_ok(root/row['file'])
        part=root/(row['file']+'.part')
        require(file.is_file() and file.stat().st_size==row['size']
                and not part.exists() and not part.is_symlink() and not part.is_junction(),
                'Missing or ambiguous original file')
        if verify_bytes:
            if progress:
                progress('Verifying retained publisher original')
            from .publisher_speech_pending import digest
            require(cv.file_sha(file)==pin and digest(file,'md5')==row['published_md5']
                    and digest(file,'sha1')==row['published_sha1'],'Retained original checksum differs')
    return doc


def acquire(root,*,acknowledge=False,progress=None):
    if not acknowledge:
        raise PermissionError('Confirm applicable local rights before publisher acquisition')
    from .daemon import Lease
    root=Path(root)
    require(root.is_absolute() and root.resolve()==root and root.parent.is_dir()
            and not root.is_symlink() and not root.is_junction(),'Require canonical acquisition directory')
    root.mkdir(mode=0o700,exist_ok=True)
    with Lease(path_ok(root/'acquisition.lock')):
        if (root/'acquisition.json').exists():
            return receipt(root,verify_bytes=True,progress=progress)
        require({p.name for p in root.iterdir()}=={'acquisition.lock'},
                'Inspect incomplete acquisition; use a fresh destination')
        require(shutil.disk_usage(root).free>=RESERVE+MAX_TOTAL+2*MAX_METADATA,'Insufficient disk reserve')
        snapshots={}
        for item in WORKS:
            if progress:
                progress('Fetching publisher archive metadata')
            raw=fetch_metadata(item)
            parse_metadata(item,raw)
            snapshots[item]=raw
            with snapshot_path(root,item).open('xb') as out:
                out.write(raw);out.flush();os.fsync(out.fileno())
        plan=discover(snapshots)
        require(bool(plan['source_rows']),'No publisher-linked original MP3 verified')
        write_jsonl(root/'discovery.json',[plan])
        rows=[fetch_original(root,row,progress=progress) for row in plan['source_rows']]
        doc={'schema':SCHEMA,'discovery_sha256':cv.file_sha(root/'discovery.json'),
             'rows':rows,'training_eligible':False}
        write_jsonl(root/'acquisition.json',[doc])
        return receipt(root,verify_bytes=True)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('discover')
    p=sub.add_parser('acquire')
    p.add_argument('directory',type=Path)
    p.add_argument('--acknowledge-source-terms',action='store_true')
    p=sub.add_parser('verify')
    p.add_argument('directory',type=Path)
    args=parser.parse_args(argv)
    progress=lambda m:print(m,file=sys.stderr,flush=True)
    if args.command=='discover':
        result=discover({item:fetch_metadata(item) for item in WORKS})
        result={'schema':DISCOVERY,'publisher_leads':result['publisher_leads'],
                'verified_original_leads':len(result['source_rows']),
                'leads':result['source_rows'],'training_eligible':False}
    else:
        doc=(acquire(args.directory,acknowledge=args.acknowledge_source_terms,progress=progress)
             if args.command=='acquire' else receipt(args.directory,verify_bytes=True,progress=progress))
        result={'schema':SCHEMA,'original_files':len(doc['rows']),
                'original_bytes':sum(r['size'] for r in doc['rows']),'training_eligible':False}
    print(json.dumps(result,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
