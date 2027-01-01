"""Bounded acquisition of the eleven published OpenSLR 83 archives."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import time
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile

from . import licensed_speech_pending as cv
from .dataset import write_jsonl
from .vctk_acquisition import path_ok

SCHEMA='gobshite.openslr83-local-source-acquisition/1'
BASE='https://openslr.trmal.net/resources/83/'
ARCHIVE='midlands_english_female.zip'
LIMITS={'about.html':65536,'publisher-LICENSE':65536,
        'line_index_all.csv':4*1024**2,ARCHIVE:128*1024**2}
REMOTE={name:('LICENSE' if name=='publisher-LICENSE' else name) for name in LIMITS}
RESERVE=12*2**30
MAX_EXPANDED=256*1024**2
MAX_MEMBERS=1024
CHUNK=1024**2
# Fixed publisher archive names, broad dialect label, archive utterance prefix,
# published line count. Prefixes not illustrated in the paper are checked
# against the actual archive/master index during preparation.
ARCHIVES={
    'irish_english_male.zip':('Irish English','irm',450),
    ARCHIVE:('Midlands English','mif',246),
    'midlands_english_male.zip':('Midlands English','mim',450),
    'northern_english_female.zip':('Northern English','nof',750),
    'northern_english_male.zip':('Northern English','nom',2097),
    'scottish_english_female.zip':('Scottish English','scf',894),
    'scottish_english_male.zip':('Scottish English','scm',1649),
    'southern_english_female.zip':('Southern English','sof',4161),
    'southern_english_male.zip':('Southern English','som',4331),
    'welsh_english_female.zip':('Welsh English','wef',1199),
    'welsh_english_male.zip':('Welsh English','wem',1650),
}


def limits(archive):
    require(isinstance(archive,str) and archive in ARCHIVES,'Unknown OpenSLR archive')
    return LIMITS if archive==ARCHIVE else {
        **{k:v for k,v in LIMITS.items() if k!=ARCHIVE},archive:2*2**30}


def budgets(archive):
    limits(archive)
    return (MAX_MEMBERS,MAX_EXPANDED) if archive==ARCHIVE else (10000,4*2**30)


def remote(name):
    return 'LICENSE' if name=='publisher-LICENSE' else name


def archive_name(doc):
    url=doc['archive']['url']
    require(isinstance(url,str) and url.startswith(BASE),'Invalid OpenSLR archive URL')
    archive=url[len(BASE):]
    limits(archive)
    return archive


def require(ok,message):
    if not ok:
        raise ValueError(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError('Unexpected OpenSLR publisher redirect')


def fetch(root,name,*,opener=None,progress=None):
    """One sequential HTTPS transfer. Never append unauthenticated partial bytes."""
    target=path_ok(root/name)
    part=path_ok(root/(name+'.part'))
    require(not target.exists() and not part.exists(),'Inspect existing OpenSLR acquisition bytes')
    require(name in LIMITS or name in ARCHIVES,'Unknown OpenSLR asset')
    url=BASE+remote(name)
    opener=opener or build_opener(NoRedirect())
    request=Request(url,headers={'Accept-Encoding':'identity','User-Agent':'Gobshite licensed corpus acquisition'})
    with opener.open(request,timeout=60) as response:
        require(response.geturl()==url and response.status==200
                and response.headers.get('Content-Encoding','identity').lower()=='identity'
                and response.headers.get('Content-Range') is None,'Unexpected OpenSLR response')
        length=response.headers.get('Content-Length','')
        require(length.isascii() and length.isdigit(),'Require bounded publisher content length')
        size=int(length)
        require(0<size<=limits(name if name in ARCHIVES else ARCHIVE)[name],'OpenSLR asset exceeds byte budget')
        require(shutil.disk_usage(root).free>=size+RESERVE,'Insufficient disk reserve')
        received=0
        last=time.monotonic()
        with part.open('xb') as out:
            while received<size:
                data=response.read(min(CHUNK,size-received))
                if not data:
                    raise OSError('Interrupted OpenSLR transfer; partial retained')
                out.write(data)
                received+=len(data)
                if time.monotonic()-last>=10:
                    require(shutil.disk_usage(root).free>=size-received+RESERVE,
                            'Concurrent disk pressure; partial retained')
                    if progress:
                        progress(f'{name}: {received}/{size} bytes')
                    last=time.monotonic()
            out.flush();os.fsync(out.fileno())
        require(part.stat().st_size==size,'Publisher response length differs')
    require(shutil.disk_usage(root).free>=RESERVE,'Insufficient disk reserve at publication')
    pin=cv.file_sha(part)
    os.link(part,target)
    part.unlink()
    if progress:
        progress(f'{name}: received and locally hashed ({size} bytes)')
    return {'url':url,'bytes':size,'sha256':pin}


def license_ok(raw):
    require(b'Attribution-ShareAlike 4.0 International' in raw[:4096],
            'Unexpected OpenSLR licence text')


def inspect_archive(path,*,archive_name=ARCHIVE):
    """Read bounded flat members and verify CRC; do not extract source audio."""
    max_members,max_expanded=budgets(archive_name)
    with zipfile.ZipFile(path) as archive:
        infos=archive.infolist()
        require(3<=len(infos)<=max_members,'OpenSLR member count outside budget')
        names=set()
        expanded=0
        for info in infos:
            name=info.filename
            require(name and name not in ('.','..') and '/' not in name
                    and '\\' not in name and ':' not in name and info.orig_filename==name and '\x00' not in info.orig_filename
                    and name.casefold() not in names and not info.is_dir()
                    and stat.S_IFMT(info.external_attr>>16) in (0,stat.S_IFREG)
                    and not info.flag_bits&1,'Unsafe or repeated OpenSLR member')
            names.add(name.casefold())
            limit=65536 if name=='LICENSE' else 4*1024**2 if name=='line_index.csv' else 16*1024**2
            require(name in ('LICENSE','line_index.csv') or name.endswith('.wav'),
                    'Unexpected OpenSLR archive member')
            require(0<info.file_size<=limit,'OpenSLR member exceeds size budget')
            expanded+=info.file_size
            require(expanded<=max_expanded,'OpenSLR expanded archive exceeds budget')
        require({'license','line_index.csv'}<=names and any(n.endswith('.wav') for n in names),
                'Missing OpenSLR audio or metadata')
        require(archive.testzip() is None,'OpenSLR archive CRC check failed')
        license=archive.read('LICENSE')
        index=archive.read('line_index.csv')
        license_ok(license)
        require(bool(index.strip()),'Empty OpenSLR archive index')
    return license,index,len(infos),expanded


def asset(root,name):
    path=path_ok(root/name)
    require(path.is_file() and 0<path.stat().st_size<=limits(name if name in ARCHIVES else ARCHIVE)[name],'Missing or oversized OpenSLR asset')
    require(not (root/(name+'.part')).exists() and not (root/(name+'.part')).is_symlink()
            and not (root/(name+'.part')).is_junction(),'Ambiguous OpenSLR partial state')
    return path


def evidence(root,*,archive=ARCHIVE,progress=None):
    """Verify retained bytes and exact embedded metadata before issuing evidence."""
    root=cv.canonical_dir(root)
    assets={}
    for name in limits(archive):
        p=asset(root,name)
        if progress:
            progress(f'Checking retained OpenSLR asset: {name}')
        assets[name]={'url':BASE+remote(name),'bytes':p.stat().st_size,'sha256':cv.file_sha(p)}
    license_ok((root/'publisher-LICENSE').read_bytes())
    about=(root/'about.html').read_bytes()
    require(archive.removesuffix('.zip').replace('_',' ').capitalize().encode().lower() in about.lower()
            and b'line_index.csv' in about,
            'Unexpected OpenSLR publisher description')
    require(bool((root/'line_index_all.csv').read_bytes().strip()),'Empty combined index')
    license,index,count,expanded=inspect_archive(root/archive,archive_name=archive)
    return assets,license,index,count,expanded


def receipt(root,*,archive=None,verify_bytes=False,progress=None):
    root=cv.canonical_dir(root)
    path=path_ok(root/'acquisition.json')
    doc=cv.read_json(path,64*1024)
    selected=archive_name(doc)
    require(archive is None or archive==selected,'OpenSLR acquisition archive differs from authorization')
    archive=selected
    max_members,max_expanded=budgets(archive)
    fields={'schema','license','published_sha256','crc_verified','archive','archive_members',
            'expanded_bytes','license_sha256','about_sha256','archive_index_sha256',
            'combined_index_sha256','publisher_license_sha256','assets','training_eligible'}
    require(isinstance(doc,dict) and set(doc)==fields and doc['schema']==SCHEMA
            and doc['license']=='CC BY-SA 4.0' and doc['published_sha256'] is None
            and doc['crc_verified'] is True and doc['training_eligible'] is False
            and isinstance(doc['assets'],dict) and set(doc['assets'])==set(limits(archive)),
            'Invalid OpenSLR acquisition receipt')
    for name,record in doc['assets'].items():
        p=asset(root,name)
        require(isinstance(record,dict) and set(record)=={'url','bytes','sha256'}
                and record['url']==BASE+remote(name) and type(record['bytes']) is int
                and record['bytes']==p.stat().st_size
                and isinstance(record['sha256'],str) and cv.HEX.fullmatch(record['sha256']),
                'OpenSLR asset receipt differs')
        if name!=archive:
            require(cv.file_sha(p)==record['sha256'],'OpenSLR publisher metadata changed')
    require(doc['archive']==doc['assets'][archive]
            and doc['about_sha256']==doc['assets']['about.html']['sha256']
            and doc['combined_index_sha256']==doc['assets']['line_index_all.csv']['sha256']
            and doc['publisher_license_sha256']==doc['assets']['publisher-LICENSE']['sha256'],
            'OpenSLR receipt bindings differ')
    for name,key,limit in (('LICENSE','license_sha256',65536),
                           ('line_index.csv','archive_index_sha256',4*1024**2)):
        p=path_ok(root/name)
        require(p.is_file() and 0<p.stat().st_size<=limit
                and cv.file_sha(p)==doc[key],'OpenSLR extracted metadata changed')
    license_ok((root/'LICENSE').read_bytes())
    license_ok((root/'publisher-LICENSE').read_bytes())
    require(type(doc['archive_members']) is int and 3<=doc['archive_members']<=max_members
            and type(doc['expanded_bytes']) is int and 0<doc['expanded_bytes']<=max_expanded,
            'Invalid OpenSLR archive accounting')
    if verify_bytes:
        assets,license,index,count,expanded=evidence(root,archive=archive,progress=progress)
        require(assets==doc['assets'] and count==doc['archive_members']
                and expanded==doc['expanded_bytes'] and license==(root/'LICENSE').read_bytes()
                and index==(root/'line_index.csv').read_bytes(),'OpenSLR retained archive evidence changed')
    return doc


def acquire(root,*,archive=ARCHIVE,acknowledge=False,progress=None):
    if not acknowledge:
        raise PermissionError('Explicit OpenSLR CC BY-SA 4.0 acknowledgement required')
    limits(archive)
    from .daemon import Lease
    root=Path(root)
    require(root.is_absolute() and root.resolve()==root and root.parent.is_dir()
            and not root.is_symlink() and not root.is_junction(),'Require canonical acquisition directory')
    root.mkdir(mode=0o700,exist_ok=True)
    with Lease(path_ok(root/'acquisition.lock')):
        if (root/'acquisition.json').exists():
            return receipt(root,archive=archive,verify_bytes=True,progress=progress)
        require({p.name for p in root.iterdir()}=={'acquisition.lock'},
                'Incomplete OpenSLR acquisition; inspect and choose a fresh destination')
        acquired={name:fetch(root,name,progress=progress) for name in limits(archive)}
        assets,license,index,count,expanded=evidence(root,archive=archive,progress=progress)
        require(acquired==assets,'OpenSLR assets changed after transfer')
        for name,raw in (('LICENSE',license),('line_index.csv',index)):
            with (root/name).open('xb') as out:
                out.write(raw);out.flush();os.fsync(out.fileno())
        doc={'schema':SCHEMA,'license':'CC BY-SA 4.0','published_sha256':None,
             'crc_verified':True,'archive':assets[archive],'archive_members':count,
             'expanded_bytes':expanded,'license_sha256':cv.sha(license),
             'archive_index_sha256':cv.sha(index),'about_sha256':assets['about.html']['sha256'],
             'combined_index_sha256':assets['line_index_all.csv']['sha256'],
             'publisher_license_sha256':assets['publisher-LICENSE']['sha256'],
             'assets':assets,'training_eligible':False}
        write_jsonl(root/'acquisition.json',[doc])
        return receipt(root,archive=archive)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--archive',choices=sorted(ARCHIVES),default=ARCHIVE)
    parser.add_argument('--acknowledge-source-terms',action='store_true')
    args=parser.parse_args(argv)
    result=acquire(args.directory,archive=args.archive,acknowledge=args.acknowledge_source_terms,
                   progress=lambda m:print(m,file=sys.stderr,flush=True))
    print(json.dumps(result,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
