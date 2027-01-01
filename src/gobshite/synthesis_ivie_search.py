"""Bounded acquisition from the official IViE individual-file search.

No bulk registration workaround, authentication, or invented asset URLs.
Downloaded source material remains private and unqualified.
"""
import argparse
from collections import Counter
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import wave

from . import synthesis_ivie_catalogue as cat
from . import synthesis_prominence_benchmark as bench

BASE='https://www.phon.ox.ac.uk/files/apps/IViE/'
SEARCH=BASE+'results.php'
SCHEMA='gobshite.ivie-search-acquisition.v1'
TIERS=('pms','transcript','f0','wf0','tbeg','tns','tgs','bgp','syn','utype')
MAX_TOTAL=128*1024**2
MAX_AUDIO=64*1024**2
MAX_LABEL=2*1024**2
NOTICE=("Conditions of use: The IViE corpus and the associated documentation are copyright information. "
        "The speech data and the documentation cannot be copied or distributed in any format unless this paragraph is included. "
        "The speech data are available to any interested user, but only for non-commercial use.\n"
        "The UK ESRC and the University of Oxford make no warranty whatsoever in relation to the materials including as to accuracy, "
        "quality or fitness for any particular purpose, and accept no liability in relation to the use of the materials or anything associated with such use.\n"
        "Copyright ©2007 J. Coleman, E.Grabe and G. Kochanski.\n")


class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hrefs=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            self.hrefs.extend(v for k,v in attrs if k=='href' and v is not None)


def asset_key(url):
    p=urlsplit(url)
    if (p.scheme!='https' or p.netloc!='www.phon.ox.ac.uk' or p.query or p.fragment):
        return None
    m=re.fullmatch(r'/files/apps/IViE/(audio|labels)/([A-Za-z0-9][A-Za-z0-9_-]{0,127})\.([a-z0-9]+)',p.path)
    if not m:
        return None
    folder,ident,ext=m.groups()
    if (folder=='audio' and ext=='wav') or (folder=='labels' and ext in TIERS):
        return ident.casefold(),ext
    return None


def discover(raw):
    rows=cat.catalogue(raw)
    parser=Links()
    parser.feed(raw.decode('utf-8-sig'))
    parser.close()
    links={}
    for href in parser.hrefs:
        url=urljoin(SEARCH,href)
        key=asset_key(url)
        if key:
            if key in links and links[key]!=url:
                raise ValueError('Ambiguous published asset URL')
            links[key]=url
    return [{**row,'assets':{ext:links[row['recording_id'].casefold(),ext]
                for ext in ('wav',*TIERS) if (row['recording_id'].casefold(),ext) in links}}
            for row in rows]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def fetch(url,limit):
    if url!=SEARCH and asset_key(url) is None:
        raise ValueError('Refuse non-IViE URL')
    # Deliberately no cookies, credentials, redirect following or retries.
    with build_opener(NoRedirect()).open(Request(url,headers={
            'User-Agent':'Gobshite/0.1 IViE non-commercial research',
            'Accept-Encoding':'identity'}),timeout=20) as response:
        if response.status!=200 or response.geturl()!=url:
            raise ValueError('Unexpected response')
        if response.headers.get('Content-Encoding','identity')!='identity':
            raise ValueError('Unexpected transfer encoding')
        if response.headers.get_content_type()=='text/html' and url!=SEARCH:
            raise ValueError('Asset request returned HTML')
        length=response.headers.get('Content-Length')
        if length is not None and not 0<int(length)<=limit:
            raise ValueError('Published response exceeds byte budget')
        data=response.read(limit+1)
        if not data or len(data)>limit or length is not None and len(data)!=int(length):
            raise ValueError('Empty, oversized or incomplete response')
        return data


def validate(ext,data):
    if ext=='wav':
        with wave.open(io.BytesIO(data),'rb') as stream:
            n,c,w,r=stream.getnframes(),stream.getnchannels(),stream.getsampwidth(),stream.getframerate()
            if not 16000<=r<=96000 or c not in (1,2) or w!=2 or n<=0:
                raise ValueError('Unsupported native WAV')
            if len(stream.readframes(n))!=n*c*w:
                raise ValueError('Truncated WAV')
        return dict(rate=r,channels=c,frames=n)
    if not data.strip() or data.lstrip().lower().startswith((b'<html',b'<!doctype',b'<?xml')):
        raise ValueError('Unexpected label response')
    return {}


def store(path,data):
    if path.is_symlink() or path.is_junction():
        raise ValueError('Refuse linked output')
    if path.exists():
        if not path.is_file() or path.stat().st_size!=len(data) or path.read_bytes()!=data:
            raise ValueError('Refuse overwriting existing different asset')
        return
    with path.open('xb') as stream:
        stream.write(data)


def acquire(root,*,rights_evidence,terms_acknowledged,max_recordings=8,offset=0,catalogue_sha256=None,
            regions=(),styles=(),read=fetch,pause=time.sleep):
    root=Path(root)
    if not root.is_absolute() or root.resolve()!=root or not root.is_dir():
        raise ValueError('Require canonical private local output directory')
    if terms_acknowledged is not True:
        raise ValueError('Acknowledge publisher terms before acquisition')
    bench.attested(rights_evidence)
    if (type(max_recordings) is not int or not 1<=max_recordings<=32
            or type(offset) is not int or not 0<=offset<=10000):
        raise ValueError('Bound recording count and offset')
    if not set(regions)<=set(cat.ivie.REGIONS) or not set(styles)<=set(cat.ivie.STYLES):
        raise ValueError('Unknown region or style filter')
    if offset and catalogue_sha256 is None:
        raise ValueError('Require original catalogue pin when resuming')
    raw=read(SEARCH,cat.MAX_HTML)
    if not isinstance(raw,bytes) or len(raw)>cat.MAX_HTML:
        raise ValueError('Invalid catalogue response')
    snapshot=hashlib.sha256(raw).hexdigest()
    if catalogue_sha256 is not None and snapshot!=bench.pin(catalogue_sha256):
        raise ValueError('Catalogue changed; inspect before resuming')
    rows=discover(raw)
    store(root/('catalogue-'+snapshot+'.html'),raw)
    store(root/'IVIE-TERMS.txt',NOTICE.encode('utf-8'))
    eligible=[r for r in rows if {'wav','pms'}<=set(r['assets'])
              and (not regions or r['region'] in regions) and (not styles or r['style'] in styles)]
    results=[]
    used=len(raw)
    stop=None
    for row in eligible[offset:offset+max_recordings]:
        ident=row['recording_id']
        result={**{k:v for k,v in row.items() if k!='assets'},'assets':{},
                'status':'needs-independent-timed-orthography','training_authorized':False}
        results.append(result)
        for ext,url in row['assets'].items():
            remaining=MAX_TOTAL-used
            if remaining<=0:
                stop='byte-budget'
                break
            limit=min(remaining,MAX_AUDIO if ext=='wav' else MAX_LABEL)
            try:
                pause(1)
                data=read(url,limit)
                if not data or len(data)>limit:
                    raise ValueError('Response outside byte budget')
                used+=len(data)
                meta=validate(ext,data)
                name=ident+'.'+ext
                store(root/name,data)
                result['assets'][ext]=dict(path=name,url=url,sha256=hashlib.sha256(data).hexdigest(),
                                            bytes=len(data),**meta)
            except (OSError,ValueError,wave.Error,EOFError) as exc:
                # Stop the batch rather than hammer an unavailable or denied server.
                stop=type(exc).__name__
                break
        if stop:
            result['status']='incomplete'
            break
    report=dict(schema=SCHEMA,catalogue_url=SEARCH,catalogue_sha256=snapshot,
        catalogue_recordings=len(rows),eligible_recordings=len(eligible),offset=offset,
        next_offset=offset+sum(r['status']!='incomplete' for r in results),
        records=results,bytes_read=used,stopped=stop,rights_evidence=rights_evidence,
        terms_url=BASE+'download1.php',terms_notice='IVIE-TERMS.txt',
        status_counts=dict(Counter(r['status'] for r in results)),
        training_authorized=False)
    receipt=json.dumps(report,sort_keys=True,ensure_ascii=False,allow_nan=False).encode('utf-8')
    store(root/('acquisition-'+hashlib.sha256(receipt).hexdigest()+'.json'),receipt)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root')
    parser.add_argument('--rights-evidence',required=True)
    parser.add_argument('--acknowledge-terms',action='store_true')
    parser.add_argument('--max-recordings',type=int,default=8)
    parser.add_argument('--offset',type=int,default=0)
    parser.add_argument('--catalogue-sha256')
    parser.add_argument('--region',action='append',default=[])
    parser.add_argument('--style',action='append',default=[])
    args=parser.parse_args()
    report=acquire(args.root,rights_evidence=args.rights_evidence,
        terms_acknowledged=args.acknowledge_terms,max_recordings=args.max_recordings,
        offset=args.offset,catalogue_sha256=args.catalogue_sha256,regions=args.region,styles=args.style)
    print(json.dumps(report,indent=2,sort_keys=True,ensure_ascii=False,allow_nan=False))
    return 2 if report['stopped'] else 0


if __name__=='__main__':
    raise SystemExit(main())
