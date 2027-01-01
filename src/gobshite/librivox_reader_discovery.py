"""Bounded metadata-only regional narrator leads from LibriVox.

Self-described accent leads are not verified accent or voice identities.
Never download audio or grant rights from this catalogue.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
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
MAX_SCAN_PAGES=16
SCAN_SCHEMA='gobshite.librivox-reader-scan.v1'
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


def inspect(raw,*,offset=0,limit=MAX_PAGE,expanded=False,combined=False):
    require(type(expanded) is bool and type(combined) is bool and not (expanded and combined),
            'Invalid reader policy')
    readers_registry,evidence=READERS,EVIDENCE
    if expanded or combined:
        from . import librivox_expanded_readers as extra
        readers_registry=({**READERS,**extra.READERS} if combined else extra.READERS)
        evidence=extra.EVIDENCE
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
            if reader not in readers_registry or not isinstance(file,str) or not FILENAME.fullmatch(file):
                continue
            candidate={'project_id':project,'section_id':ident,'reader_id':reader,
                'reader_catalogue':reader_url(reader),'accent_lead':readers_registry[reader],
                'accent_evidence':EVIDENCE if combined and reader in READERS else evidence,'publisher_source':pub,'archive_item':archive,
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


def scan(root,*,offset=0,limit=MAX_PAGE,pages=MAX_SCAN_PAGES,progress=None):
    """Retain bounded exact pages for existing single-page acquisition plans."""
    query(offset,limit)
    require(type(pages) is int and 1<=pages<=MAX_SCAN_PAGES,'Invalid catalogue scan page budget')
    root=Path(root)
    require(root.is_absolute() and root.resolve()==root and root.parent.is_dir()
            and not root.exists() and not root.is_symlink() and not root.is_junction(),
            'Choose a fresh private scan directory')
    require(shutil.disk_usage(root.parent).free>=pages*MAX_BYTES+2*1024**2,
            'Insufficient catalogue scan disk space')
    root.mkdir(mode=0o700)
    start=offset
    seen_projects=set()
    seen_sections=set()
    summaries=[]
    all_readers=set()
    while len(summaries)<pages:
        if progress:
            progress(f'Checking catalogue page {len(summaries)+1}/{pages} (offset {offset})')
        raw=fetch(offset,limit)
        report=inspect(raw,offset=offset,limit=limit)
        # Offset pagination is unstable. Reject visible overlap rather than
        # silently interpreting it as more source coverage.
        books=json.loads(raw,object_pairs_hook=unique)['books']
        projects={numeric(book['id']) for book in books}
        sections={numeric(row['section_id']) for row in report['source_rows']}
        require(not (seen_projects & projects or seen_sections & sections),
                'Overlapping catalogue pages; inspect partial scan')
        seen_projects.update(projects)
        seen_sections.update(sections)
        name=f'catalogue-{offset:07d}.json'
        with (root/name).open('xb') as stream:
            stream.write(raw)
        counts={}
        for row in report['source_rows']:
            ident=row['reader_id']
            counts[ident]=counts.get(ident,0)+1
        all_readers.update(counts)
        summaries.append({'offset':offset,'limit':limit,'snapshot':name,
                          'response_sha256':report['response_sha256'],
                          'projects_examined':report['projects_examined'],
                          'sections_examined':report['sections_examined'],
                          'leads':len(report['source_rows']),
                          'reader_lead_counts':counts})
        offset=report['next_offset']
        if offset is None:
            break
    result={'schema':SCAN_SCHEMA,'start_offset':start,'limit':limit,'page_budget':pages,
            'pages':summaries,'next_offset':offset,
            'stop_reason':'page-budget' if offset is not None else 'no-continuation',
            'projects_examined':sum(p['projects_examined'] for p in summaries),
            'sections_examined':sum(p['sections_examined'] for p in summaries),
            'leads':sum(p['leads'] for p in summaries),
            'distinct_reader_leads':len(all_readers),
            'audio_downloaded':False,'training_authorized':False}
    write_jsonl(root/'scan.json',[result])
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--offset',type=int,default=0)
    parser.add_argument('--limit',type=int,default=MAX_PAGE)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--snapshot',type=Path,help='Inspect a retained local API response without network')
    modes.add_argument('--scan-pages',type=int,help='Scan 1–16 pages into a fresh private directory')
    args=parser.parse_args(argv)
    output=args.output
    if args.scan_pages is not None:
        result=scan(output,offset=args.offset,limit=args.limit,pages=args.scan_pages,
                    progress=lambda m:print(m,file=sys.stderr,flush=True))
        summary={key:result[key] for key in ('projects_examined','sections_examined','leads',
                    'distinct_reader_leads','next_offset','stop_reason','training_authorized')}
        summary['pages_examined']=len(result['pages'])
        print(json.dumps(summary,sort_keys=True))
        return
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
