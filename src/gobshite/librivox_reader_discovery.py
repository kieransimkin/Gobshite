"""Bounded metadata-only regional narrator leads from LibriVox.

Self-described accent leads are not verified accent or voice identities.
Never download audio or grant rights from this catalogue.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import licensed_speech_pending as cv
from .librivox_acquisition import unique, require, LICENSE
from .dataset import write_jsonl

SCHEMA='gobshite.librivox-reader-discovery.v1'
API='https://librivox.org/api/feed/audiobooks/'
EVIDENCE='https://wiki.librivox.org/index.php/Accents_Table'
MAX_PAGE=50
MAX_BYTES=8*1024**2
MAX_SECTIONS=10000
MAX_OFFSET=1000000
# Explicit accent claims in the voluntary register, not reader locations.
# The numeric catalogue links were checked against publisher reader pages.
READERS={
    '2487':'West Country (soft)',
    '6292':'South West England',
    '4005':'South Yorkshire / RP (mixed)',
    '6248':'Northern England (broad)',
    '167':'South-East England / London (mixed)',
    '6896':'Yorkshire (qualified)',
    '2262':'Scottish / Irish influence (mixed)',
    '7315':'Welsh English (qualified)',
}
ID=re.compile(r'[1-9][0-9]{0,11}')
ITEM=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,199}')
FILENAME=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,199}\.mp3',re.ASCII)
SLUG=re.compile(r'/[a-z0-9][a-z0-9-]{0,250}/?')


def numeric(value):
    if type(value) is int:
        value=str(value)
    require(isinstance(value,str) and ID.fullmatch(value),'Invalid catalogue ID')
    return value


def reader_url(ident):
    return 'https://librivox.org/reader/'+ident


def query(offset,limit):
    require(type(offset) is int and 0<=offset<=MAX_OFFSET and type(limit) is int
            and 1<=limit<=MAX_PAGE,'Invalid bounded catalogue page')
    return API+'?'+urlencode({'format':'json','extended':1,'limit':limit,
        'offset':offset,'sort_order':'asc','fields':'id,language,url_librivox,url_iarchive,sections'})


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError('Unexpected LibriVox API redirect')


def fetch(offset,limit,*,opener=None):
    url=query(offset,limit)
    opener=opener or build_opener(NoRedirect())
    with opener.open(Request(url,headers={'Accept':'application/json',
                    'Accept-Encoding':'identity','User-Agent':'Gobshite catalogue research'}),
                    timeout=60) as response:
        require(response.status==200 and response.geturl()==url
                and response.headers.get('Content-Encoding','identity').lower()=='identity'
                and response.headers.get('Content-Range') is None,'Unexpected catalogue response')
        raw=response.read(MAX_BYTES+1)
    require(0<len(raw)<=MAX_BYTES,'Catalogue response exceeds byte budget')
    return raw


def publisher_url(value):
    if not isinstance(value,str):
        return None
    p=urlsplit(value)
    if (p.scheme in ('http','https') and p.netloc in ('librivox.org','www.librivox.org')
            and SLUG.fullmatch(p.path) and not p.query and not p.fragment):
        return 'https://librivox.org'+p.path.rstrip('/')+'/'
    return None


def archive_item(value):
    if not isinstance(value,str):
        return None
    p=urlsplit(value)
    if (p.scheme in ('http','https') and p.netloc in ('archive.org','www.archive.org')
            and not p.query and not p.fragment and p.path.startswith('/details/')):
        item=p.path.removeprefix('/details/').rstrip('/')
        if ITEM.fullmatch(item) and item not in ('.','..'):
            return item
    return None


def inspect(raw,*,offset=0,limit=MAX_PAGE):
    url=query(offset,limit)
    require(isinstance(raw,bytes) and 0<len(raw)<=MAX_BYTES,'Invalid bounded catalogue response')
    doc=json.loads(raw,object_pairs_hook=unique)
    require(isinstance(doc,dict) and isinstance(doc.get('books'),list)
            and len(doc['books'])<=limit,'Invalid catalogue page')
    projects=set()
    sections=set()
    seen=0
    candidates=[]
    # Keep at most one chapter per (project, reader) to limit concentration.
    for book in doc['books']:
        require(isinstance(book,dict),'Invalid project')
        project=numeric(book.get('id'))
        require(project not in projects,'Duplicate project ID')
        projects.add(project)
        items=book.get('sections',[])
        require(isinstance(items,list),'Invalid project sections')
        seen+=len(items)
        require(seen<=MAX_SECTIONS,'Catalogue section budget exceeded')
        pub=publisher_url(book.get('url_librivox'))
        archive=archive_item(book.get('url_iarchive'))
        if not pub or not archive or book.get('language')!='English':
            continue
        by_reader={}
        for track in items:
            require(isinstance(track,dict),'Invalid section')
            ident=numeric(track.get('id'))
            require(ident not in sections,'Duplicate section ID')
            sections.add(ident)
            readers=track.get('readers')
            if (not isinstance(readers,list) or len(readers)!=1 or
                    not isinstance(readers[0],dict) or track.get('language')!='English'):
                continue
            reader=numeric(readers[0].get('reader_id'))
            file=track.get('file_name')
            if reader not in READERS or not isinstance(file,str) or not FILENAME.fullmatch(file):
                continue
            candidate={'project_id':project,'section_id':ident,'reader_id':reader,
                'reader_catalogue':reader_url(reader),'accent_lead':READERS[reader],
                'accent_evidence':EVIDENCE,'publisher_source':pub,'archive_item':archive,
                'catalogue_filename':file,'material_kind':'scripted-read-speech',
                'license_reference':LICENSE,'accent_confirmed':False,
                'original_verified':False,'training_eligible':False}
            old=by_reader.get(reader)
            if old is None or int(ident)<int(old['section_id']):
                by_reader[reader]=candidate
        candidates.extend(by_reader.values())
    candidates.sort(key=lambda r:(int(r['project_id']),int(r['reader_id']),int(r['section_id'])))
    return {'schema':SCHEMA,'request_url':url,'offset':offset,'limit':limit,
            'response_sha256':cv.sha(raw),'projects_examined':len(projects),
            'sections_examined':seen,'source_rows':candidates,
            'next_offset':offset+len(projects) if len(projects)==limit and offset+len(projects)<=MAX_OFFSET else None,
            'training_authorized':False,'audio_downloaded':False}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--offset',type=int,default=0)
    parser.add_argument('--limit',type=int,default=MAX_PAGE)
    parser.add_argument('--snapshot',type=Path,help='Inspect a retained local API response without network')
    args=parser.parse_args(argv)
    output=args.output
    require(output.is_absolute() and output.resolve()==output and output.parent.is_dir()
            and not output.exists() and not output.is_symlink(),'Choose a fresh canonical output')
    if args.snapshot is None:
        raw=fetch(args.offset,args.limit)
    else:
        path=args.snapshot
        require(path.is_absolute() and path.resolve()==path and path.is_file()
                and 0<path.stat().st_size<=MAX_BYTES,'Invalid local catalogue snapshot')
        raw=path.read_bytes()
    report=inspect(raw,offset=args.offset,limit=args.limit)
    report['response_origin']='live-api' if args.snapshot is None else 'operator-supplied-snapshot'
    write_jsonl(output,[report])
    print(json.dumps({'projects_examined':report['projects_examined'],
        'sections_examined':report['sections_examined'],'leads':len(report['source_rows']),
        'next_offset':report['next_offset'],'training_authorized':False},sort_keys=True))


if __name__=='__main__':
    main()
