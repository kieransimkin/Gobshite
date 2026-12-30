"""Acquire explicitly selected, version/hash-pinned official SAA files.

Only the two publisher-linked public OSF projects, read-only HTTPS GET,
no redirects, credentials, demographic scraping or implicit training rights.
"""
import argparse
from collections import Counter
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import re
import shutil
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import synthesis_saa_batch as batch
from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

SCHEMA='gobshite.saa-osf-acquisition.v1'
REPORT='gobshite.saa-osf-acquisition-report.v1'
PROJECTS={'flac':'e2j5y','mp3':'yh23d','txt':'yh23d'}
FILE_ID=re.compile(r'[0-9a-f]{24}')
MAX_BYTES=512*1024**2
TIMEOUT=15
DEADLINE=120


class Rejected(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        raise Rejected('redirect-refused')


def file_spec(spec,formats):
    if (not isinstance(spec,dict) or set(spec)!={'format','project','file_id','version','size','sha256'}
            or spec['format'] not in formats or spec['project']!=PROJECTS[spec['format']]
            or not isinstance(spec['file_id'],str) or not FILE_ID.fullmatch(spec['file_id'])
            or type(spec['version']) is not int or not 1<=spec['version']<=1000000):
        raise ValueError('Require official project, storage file ID and explicit version')
    cap=saa.MAX_TRANSCRIPT if spec['format']=='txt' else saa.MAX_AUDIO
    if type(spec['size']) is not int or not 1<=spec['size']<=cap:
        raise ValueError('Declared file size outside byte budget')
    q.sha(spec['sha256'])
    return spec


def validate(doc):
    if (not isinstance(doc,dict) or set(doc)!={'schema','rights_acknowledgement','items'}
            or doc['schema']!=SCHEMA):
        raise ValueError('Require a frozen official OSF selection')
    q.attested(doc['rights_acknowledgement'])
    rows=doc['items']
    if not isinstance(rows,list) or not 1<=len(rows)<=batch.MAX_CANDIDATES:
        raise ValueError('Require 1–128 selected recording candidates')
    ids=set()
    total=0
    for row in rows:
        if (not isinstance(row,dict) or set(row)!={'id','source_group_sha256','audio','transcription'}
                or not isinstance(row['id'],str) or not saa.IDENT.fullmatch(row['id'])
                or row['id'] in ids):
            raise ValueError('Invalid or duplicate selected recording ID')
        ids.add(row['id'])
        q.sha(row['source_group_sha256'])
        total+=file_spec(row['audio'],('flac','mp3'))['size']
        if row['transcription'] is not None:
            total+=file_spec(row['transcription'],('txt',))['size']
    if total>MAX_BYTES:
        raise ValueError('Declared acquisition exceeds 512 MiB')
    return rows


def url(spec):
    file_spec(spec,tuple(PROJECTS))
    return ('https://files.osf.io/v1/resources/'+spec['project']+'/providers/osfstorage/'
            +spec['file_id']+'?version='+str(spec['version'])+'&direct')


def download(spec,destination,*,opener=None):
    """Stream to a new file; verify size and digest before accepting bytes."""
    location=url(spec)
    opener=opener or build_opener(NoRedirect())
    request=Request(location,headers={'User-Agent':'Gobshite-reference-research/1',
                                     'Accept-Encoding':'identity'},method='GET')
    started=time.monotonic()
    h=hashlib.sha256()
    count=0
    created=False
    try:
        with opener.open(request,timeout=TIMEOUT) as response:
            if response.status!=200 or response.geturl()!=location:
                raise Rejected('unexpected-response')
            encoding=response.headers.get('Content-Encoding','identity')
            length=response.headers.get('Content-Length')
            if encoding.lower()!='identity' or (length is not None and length!=str(spec['size'])):
                raise Rejected('response-size-or-encoding-mismatch')
            with destination.open('xb') as stream:
                created=True
                while True:
                    if time.monotonic()-started>DEADLINE:
                        raise Rejected('download-deadline')
                    chunk=response.read1(min(65536,spec['size']-count+1))
                    if not chunk:
                        break
                    count+=len(chunk)
                    if count>spec['size']:
                        raise Rejected('size-mismatch')
                    stream.write(chunk)
                    h.update(chunk)
        if count!=spec['size']:
            raise Rejected('size-mismatch')
        if h.hexdigest()!=spec['sha256']:
            raise Rejected('sha256-mismatch')
        return {'project':spec['project'],'file_id':spec['file_id'],'version':spec['version'],
                'format':spec['format'],'url':location,'size':count,'sha256':h.hexdigest()}
    except BaseException as exc:
        if created:
            destination.unlink(missing_ok=True)
        if isinstance(exc,HTTPError):
            raise Rejected('http-error') from exc
        if isinstance(exc,(URLError,TimeoutError,ConnectionError,HTTPException)):
            raise Rejected('network-error') from exc
        raise


def validate_receipt(spec,receipt):
    expected={**spec,'url':url(spec)}
    if (not isinstance(receipt,dict) or receipt!=expected
            or type(receipt['version']) is not int or type(receipt['size']) is not int):
        raise Rejected('receipt-mismatch')
    return receipt


def acquire(doc,destination,*,limit=saa.MAX_ITEMS,fetch=download,prepare=batch.build):
    """Acquire bounded files, then use ordinary local batch preparation."""
    rows=validate(doc)
    if type(limit) is not int or not 1<=limit<=saa.MAX_ITEMS:
        raise ValueError('Bound prepared batch to 1–32 recordings')
    destination=Path(destination)
    if (not destination.is_absolute() or destination.resolve()!=destination
            or destination.exists() or destination.is_symlink()
            or not destination.parent.is_dir()):
        raise ValueError('Require a new private acquisition directory')
    destination.mkdir(mode=0o700)
    try:
        root=destination/'downloads'
        root.mkdir(mode=0o700)
        candidates=[]
        outcomes=[]
        for row in rows:
            ident=row['id']
            folder=root/ident
            folder.mkdir(mode=0o700)
            try:
                audio=folder/('original.'+row['audio']['format'])
                receipt=validate_receipt(row['audio'],fetch(row['audio'],audio))
                receipts=[receipt]
                transcript=None
                if row['transcription'] is not None:
                    transcript=folder/'transcription.txt'
                    receipts.append(validate_receipt(row['transcription'],fetch(row['transcription'],transcript)))
                # Independent file check, including injected test fetchers.
                for spec,path in ((row['audio'],audio),(row['transcription'],transcript)):
                    if spec is None:
                        continue
                    try:
                        raw=saa.read(saa.local(path),spec['size'])
                    except (ValueError,FileNotFoundError) as exc:
                        raise Rejected('stored-file-mismatch') from exc
                    if len(raw)!=spec['size'] or saa.digest(raw)!=spec['sha256']:
                        raise Rejected('stored-file-mismatch')
                candidates.append({'id':ident,'source_audio':audio.relative_to(root).as_posix(),
                                   'transcription':transcript.relative_to(root).as_posix() if transcript else None,
                                   'source_group_sha256':row['source_group_sha256']})
                outcomes.append({'id':ident,'status':'acquired','files':receipts})
            except Rejected as exc:
                shutil.rmtree(folder)
                outcomes.append({'id':ident,'status':str(exc)})
        local_doc={'schema':batch.SCHEMA,'rights_acknowledgement':doc['rights_acknowledgement'],
                   'items':candidates}
        saa.write_new(destination/'acquisition.json',doc)
        prepared=prepare(root,local_doc,destination/'reference-bundle',limit=limit) if candidates else None
        report={'schema':REPORT,'selection_sha256':q.digest(doc),'candidate_count':len(rows),
                'acquired_count':len(candidates),'selected_count':prepared['selected_count'] if prepared else 0,
                'status_counts':dict(Counter(x['status'] for x in outcomes)),
                'private_outcomes':outcomes,'preparation_report_sha256':q.digest(prepared) if prepared else None,
                'source_group_independence_verified':False,'training_authorized':False}
        saa.write_new(destination/'report.json',report)
        return report
    except BaseException:
        shutil.rmtree(destination)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--selection',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--limit',type=int,default=saa.MAX_ITEMS)
    args=parser.parse_args()
    report=acquire(qual.local_json(args.selection),args.output,limit=args.limit)
    print(json.dumps({k:v for k,v in report.items() if k!='private_outcomes'},sort_keys=True))
    return 0 if report['selected_count'] else 2


if __name__=='__main__':
    raise SystemExit(main())
