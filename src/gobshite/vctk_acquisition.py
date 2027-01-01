"""Resumable acquisition of the publisher's VCTK 0.92 release.

Local host action only; no model inference, training or automatic consent.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile

from . import vctk_speech_pending as vctk
from .dataset import write_jsonl

SCHEMA='gobshite.vctk-acquisition.v1'
BASE='https://datashare.ed.ac.uk/bitstreams/'
FILES={
    'README.txt':('bb7edd96-5d96-4c0e-8989-1e45597e7b72','31b61beec43565e27237dbb738566a7a',65536),
    'license_text.txt':('956a1688-0b59-428c-8a2f-10837433dde3','2946b37a07baeba80cea628909e28cae',65536),
    'VCTK-Corpus-0.92.zip':('535f4286-e54c-4038-838c-a02285e32cb2','8a6ba2946b36fcbef0212cad601f4bfa',12*2**30),
}
RESERVE=12*2**30
MAX_MEMBERS=160000
MAX_EXTRACTED=12*2**30
CHUNK=1024**2
RANGE=re.compile(r'bytes ([0-9]+)-([0-9]+)/([0-9]+)')
TEXT=re.compile(r'((?:p[0-9]{3}|s5))_[0-9]{3,5}\.txt')


def require(ok,message):
    if not ok:
        raise ValueError(message)


def official_url(url):
    p=urlsplit(url)
    allowed={f'/bitstreams/{i}/download' for i,_,_ in FILES.values()}
    allowed|={f'/server/api/core/bitstreams/{i}/content' for i,_,_ in FILES.values()}
    require(p.scheme=='https' and p.netloc=='datashare.ed.ac.uk'
            and p.path in allowed and not p.query and not p.fragment,
            'Unexpected publisher download URL')
    return url


class PublisherRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        official_url(newurl)
        require(urlsplit(newurl).path.split('/')[-2]==urlsplit(req.full_url).path.split('/')[-2],
                'Redirect changed publisher asset')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def path_ok(path):
    require(path.resolve()==path and not path.is_symlink() and not path.is_junction()
            and (not path.exists() or path.is_file()),'Require regular acquisition file')
    return path


def digests(path):
    old=hashlib.md5(usedforsecurity=False)
    sha=hashlib.sha256()
    size=0
    with path.open('rb') as stream:
        while data:=stream.read(CHUNK):
            old.update(data);sha.update(data);size+=len(data)
    return {'bytes':size,'md5':old.hexdigest(),'sha256':sha.hexdigest()}


def verify(path,md5,limit):
    require(0<path.stat().st_size<=limit,'Publisher file outside size budget')
    receipt=digests(path)
    require(receipt['md5']==md5,'Publisher checksum mismatch; inspect retained file')
    return receipt


def fetch(directory,name,*,opener=None,progress=None):
    ident,md5,limit=FILES[name]
    final=path_ok(directory/name)
    part=path_ok(directory/(name+'.part'))
    if final.exists():
        receipt=verify(final,md5,limit)
        if part.exists():
            require(final.samefile(part),'Ambiguous complete and partial asset')
            # Recover the owned hard-link publication window after a crash.
            part.unlink()
        return receipt
    offset=part.stat().st_size if part.exists() else 0
    require(0<=offset<=limit,'Partial download outside budget')
    # A complete partial file may remain after a crash immediately before publish.
    if offset and digests(part)['md5']==md5:
        receipt=verify(part,md5,limit)
    else:
        url=official_url(BASE+ident+'/download')
        headers={'Accept-Encoding':'identity','User-Agent':'Gobshite licensed corpus acquisition'}
        if offset:
            headers['Range']=f'bytes={offset}-'
        opener=opener or build_opener(PublisherRedirect())
        req=Request(url,headers=headers)
        with opener.open(req,timeout=60) as response:
            resolved=official_url(response.geturl())
            require(urlsplit(resolved).path.split('/')[-2]==ident,'Publisher asset changed')
            require(response.headers.get('Content-Encoding','identity').lower()=='identity',
                    'Encoded publisher response cannot be resumed')
            length=response.headers.get('Content-Length','')
            require(length.isascii() and length.isdigit(),'Require bounded Content-Length')
            length=int(length)
            if offset:
                match=RANGE.fullmatch(response.headers.get('Content-Range',''))
                require(response.status==206 and match is not None,
                        'Publisher did not confirm resume; partial file retained')
                start,end,total=map(int,match.groups())
                require(start==offset and end==total-1 and length==total-offset,
                        'Publisher returned a different byte range')
            else:
                require(response.status==200 and response.headers.get('Content-Range') is None,
                        'Unexpected initial download status')
                total=length
            require(0<length and offset+length==total<=limit,'Publisher response exceeds budget')
            require(shutil.disk_usage(directory).free>=length+RESERVE,'Insufficient free disk for download')
            received=0
            last=time.monotonic()
            with part.open('ab' if offset else 'xb') as dest:
                while received<length:
                    data=response.read(min(CHUNK,length-received))
                    if not data:
                        raise OSError('Interrupted publisher download; partial file retained')
                    dest.write(data)
                    received+=len(data)
                    if time.monotonic()-last>=10:
                        require(shutil.disk_usage(directory).free>=length-received+RESERVE,
                                'Concurrent disk use reduced download reserve; partial file retained')
                        if progress is not None:
                            progress(f'{name}: {offset+received}/{total} bytes')
                        last=time.monotonic()
                dest.flush();os.fsync(dest.fileno())
            require(part.stat().st_size==total,'Partial size differs from publisher response')
        receipt=verify(part,md5,limit)
    # Link publication refuses to overwrite an existing destination.
    os.link(part,final)
    part.unlink()
    if progress is not None:
        progress(f'{name}: checksum verified ({receipt["bytes"]} bytes)')
    return receipt


def members(archive):
    """Inspect every member; select only the intake adapter's supported files."""
    infos=archive.infolist()
    require(0<len(infos)<=MAX_MEMBERS,'Archive member budget exceeded')
    selected=[]
    names=set()
    selected_names=set()
    roots=set()
    total=0
    for info in infos:
        name=info.filename
        parts=PurePosixPath(name).parts
        require(name and '\\' not in name and ':' not in name and not name.startswith('/')
                and not any(p in ('..','.','') for p in name.rstrip('/').split('/'))
                and info.orig_filename==name and '\x00' not in info.orig_filename and parts,
                'Unsafe archive path')
        key='/'.join(parts).casefold()
        require(key not in names,'Duplicate archive path')
        names.add(key)
        mode=info.external_attr>>16
        kind=stat.S_IFMT(mode)
        require(kind in (0,stat.S_IFREG,stat.S_IFDIR)
                and not (info.flag_bits&1),'Unsupported archive member type')
        if info.is_dir():
            continue
        require(kind!=stat.S_IFDIR,'Archive file marked as directory')
        relative=parts[1:] if parts[0]=='VCTK-Corpus-0.92' else parts
        root=parts[0] if relative!=parts else ''
        if relative==('speaker-info.txt',):
            limit=65536
        elif (len(relative)==3 and relative[0]=='txt'
              and vctk.SPEAKER.fullmatch(relative[1])
              and (m:=TEXT.fullmatch(relative[2])) and m[1]==relative[1]):
            limit=16384
        elif (len(relative)==3 and relative[0]=='wav48_silence_trimmed'
              and vctk.SPEAKER.fullmatch(relative[1])
              and (m:=vctk.CLIP.fullmatch(relative[2])) and m[1]==relative[1]):
            limit=vctk.MAX_AUDIO
        else:
            continue
        require(0<info.file_size<=limit,'Selected archive member exceeds size budget')
        normalized='/'.join(relative)
        require(normalized.casefold() not in selected_names,'Conflicting normalized archive member')
        selected_names.add(normalized.casefold())
        roots.add(root)
        total+=info.file_size
        require(total<=MAX_EXTRACTED,'Selected extraction exceeds size budget')
        selected.append((info,relative))
    require(len(roots)==1 and 'speaker-info.txt' in selected_names
            and any(r[0]=='txt' for _,r in selected)
            and any(r[0]=='wav48_silence_trimmed' for _,r in selected),
            'Archive missing supported VCTK layout or mixes roots')
    return selected,total


def extract(directory,archive_path,*,progress=None):
    dest=directory/'corpus'
    require(not dest.exists() and not dest.is_symlink() and not dest.is_junction(),
            'Corpus already exists; no replacement')
    with zipfile.ZipFile(archive_path) as archive:
        selected,total=members(archive)
        require(shutil.disk_usage(directory).free>=total+RESERVE,'Insufficient free disk for extraction')
        with tempfile.TemporaryDirectory(prefix='.vctk-extract-',dir=directory) as scratch:
            stage=Path(scratch)/'corpus'
            stage.mkdir(mode=0o700)
            for name in ('README.txt','license_text.txt'):
                shutil.copyfile(directory/name,stage/name)
            remaining_total=total
            last=time.monotonic()
            for i,(info,relative) in enumerate(selected,1):
                output=stage.joinpath(*relative)
                output.parent.mkdir(parents=True,exist_ok=True)
                with archive.open(info) as stream,output.open('xb') as out:
                    remaining=info.file_size
                    while remaining:
                        data=stream.read(min(CHUNK,remaining))
                        require(bool(data),'Truncated selected archive member')
                        out.write(data);remaining-=len(data)
                        remaining_total-=len(data)
                        if time.monotonic()-last>=10:
                            require(shutil.disk_usage(directory).free>=remaining_total+RESERVE,
                                    'Concurrent disk use reduced extraction reserve')
                            last=time.monotonic()
                    require(not stream.read(1),'Archive member exceeds declared size')
                if progress is not None and i%1000==0:
                    progress(f'Extracted {i}/{len(selected)} selected files')
            require(shutil.disk_usage(directory).free>=RESERVE,
                    'Insufficient disk reserve at corpus publication')
            # Validate the adapter's exact README and metadata contract before publication.
            vctk.metadata(stage)
            require(not dest.exists() and not dest.is_symlink() and not dest.is_junction(),
                    'Corpus destination appeared')
            stage.rename(dest)
    return {'selected_members':len(selected),'selected_bytes':total}


def acquire(directory,*,acknowledge=False,progress=None):
    if not acknowledge:
        raise PermissionError('Explicit VCTK CC BY 4.0 source terms acknowledgement required')
    from .daemon import Lease
    directory=Path(directory)
    require(directory.is_absolute() and directory.resolve()==directory and directory.parent.is_dir()
            and not directory.is_symlink() and not directory.is_junction(),
            'Choose canonical private acquisition directory')
    directory.mkdir(mode=0o700,exist_ok=True)
    require(directory.is_dir(),'Invalid acquisition directory')
    lock=path_ok(directory/'acquisition.lock')
    with Lease(lock):
        receipt_path=path_ok(directory/'acquisition.json')
        corpus=directory/'corpus'
        require(not receipt_path.exists() and not corpus.exists() and not corpus.is_symlink()
                and not corpus.is_junction(),
                'Completed or uncertain extraction exists; inspect before reusing')
        assets={name:fetch(directory,name,progress=progress) for name in FILES}
        extracted=extract(directory,directory/'VCTK-Corpus-0.92.zip',progress=progress)
        receipt={'schema':SCHEMA,'release':'0.92','source_url':vctk.DOI,
                 'attribution':vctk.ATTRIBUTION,
                 'license_url':'https://creativecommons.org/licenses/by/4.0/',
                 'assets':assets,**extracted,'training_eligible':False}
        write_jsonl(receipt_path,[receipt])
        return receipt


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--acknowledge-source-terms',action='store_true')
    args=parser.parse_args(argv)
    result=acquire(args.directory,acknowledge=args.acknowledge_source_terms,
                   progress=lambda message:print(message,file=sys.stderr,flush=True))
    print(json.dumps(result,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
