"""Automatic bounded refresh of explicitly identified public publisher feeds.

The feed locator identifies a source-specific public metadata input, never
an audio collection grant. No arbitrary URL discovery, redirects or crawling.
"""
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.parse import urlsplit
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import tempfile
import time
import xml.etree.ElementTree as ET

from . import synthesis_programme_schedule as ps
from . import synthesis_qualification as q

MAX_BYTES = 512*1024
REFRESH = timedelta(hours=6)
FRESHNESS = timedelta(hours=24)
MAX_NODES = 12000
ADAPTERS = ('xmltv','json-ld','shmu-weekly','bolton-daily','erewash-weekly','brum-weekly')


def default_binding(source_id):
    """Only bundled publisher references for the exact source; never crawl."""
    from importlib.resources import files
    data=json.loads(files('gobshite.data').joinpath('publisher-schedules.json').read_text(encoding='utf-8'))
    if data.get('schema')!='gobshite.publisher-schedule-catalogue.v1':
        raise ValueError('Unknown publisher schedule catalogue')
    row=data['sources'].get(source_id)
    if row is None or row.get('status')!='adapter-candidate':
        return None
    result=binding(row['feed'])
    if result['url']!=row['reference'] or result['channel']!=source_id:
        raise ValueError('Publisher catalogue source binding differs')
    return result


def binding(value):
    if not isinstance(value,dict) or set(value)!={'url','adapter','channel'}:
        raise ValueError('Expected publisher feed URL, adapter and channel')
    url=value['url']
    if not ps.short(url,1000) or any(c.isspace() for c in url):
        raise ValueError('Invalid publisher feed URL')
    u=urlsplit(url)
    if (u.scheme!='https' or not u.hostname or u.username is not None
            or u.password is not None or u.port not in (None,443)
            or u.query or u.fragment or not u.path):
        raise ValueError('Expected direct credential-free publisher HTTPS feed')
    if value['adapter'] not in ADAPTERS or not ps.short(value['channel'],300):
        raise ValueError('Require supported adapter and exact channel identifier')
    return value


def fetch(url, *, guard):
    from .geezer_media import PinnedHTTPS
    u=urlsplit(url)
    guard()
    ips=sorted({r[4][0] for r in socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM)})
    if not ips or any(not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast for ip in ips):
        raise PermissionError('Publisher feed must resolve to public unicast addresses')
    deadline=time.monotonic()+20
    conn=PinnedHTTPS(u.hostname,ips[0])
    try:
        guard()
        conn.request('GET',u.path,headers={'Accept':'application/xml,text/xml,text/html,application/ld+json,application/json',
            'Accept-Encoding':'identity','User-Agent':'Gobshite-programme-metadata/1'})
        response=conn.getresponse()
        if response.status!=200 or response.getheader('Content-Encoding','identity').lower()!='identity':
            raise ValueError('Publisher feed unavailable; redirects and compression are unsupported')
        data=bytearray()
        while True:
            guard()
            if time.monotonic()>deadline:
                raise TimeoutError('Publisher feed deadline')
            chunk=response.read1(min(16384,MAX_BYTES+1-len(data)))
            if not chunk:
                break
            data.extend(chunk)
            if len(data)>MAX_BYTES:
                raise ValueError('Publisher feed exceeds byte budget')
        guard()
        return bytes(data)
    finally:
        conn.close()


def _programme(title, start, end, category=None):
    if not ps.short(title,300):
        raise ValueError('Invalid programme title')
    a,b=ps.stamp(start),ps.stamp(end)
    if not a<b<=a+timedelta(days=1):
        raise ValueError('Invalid programme interval')
    category=category.strip().casefold() if isinstance(category,str) else None
    return {'title':title,'start_utc':a.isoformat(),'end_utc':b.isoformat(),
            'format':category if category in ps.FORMATS else None}


def _xml_stamp(value):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{14} [+-][0-9]{4}',value):
        raise ValueError('XMLTV timestamp requires explicit numeric offset')
    return datetime.strptime(value,'%Y%m%d%H%M%S %z').isoformat()


def xmltv(raw, channel):
    # Decode first so UTF-16 or another encoding cannot bypass declaration checks.
    text=raw.decode('utf-8-sig')
    if '<!' in text:
        raise ValueError('XML declarations, entities and DTDs are not accepted')
    root=ET.fromstring(text)
    if root.tag!='tv':
        raise ValueError('Expected XMLTV tv root')
    rows=[]
    for n,node in enumerate(root.iter()):
        if n>=MAX_NODES:
            raise ValueError('Publisher XML node budget exceeded')
        if node.tag!='programme' or node.get('channel')!=channel:
            continue
        title=node.findtext('title')
        category=node.findtext('category')
        rows.append(_programme(title,_xml_stamp(node.get('start')),_xml_stamp(node.get('stop')),category))
        if len(rows)>ps.MAX_ENTRIES:
            raise ValueError('Publisher programme inventory exceeds limit')
    return rows


class _LD(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.active=False
        self.parts=[]
        self.scripts=[]
    def handle_starttag(self,tag,attrs):
        if tag=='script':
            self.active=(dict(attrs).get('type') or '').lower()=='application/ld+json'
            self.parts=[]
    def handle_data(self,data):
        if self.active:
            self.parts.append(data)
    def handle_endtag(self,tag):
        if tag=='script' and self.active:
            self.scripts.append(''.join(self.parts))
            if len(self.scripts)>64:
                raise ValueError('Too many structured data scripts')
            self.active=False


def json_ld(raw,channel):
    text=raw.decode('utf-8-sig')
    if text.lstrip().startswith(('{','[')):
        documents=[json.loads(text)]
    else:
        parser=_LD()
        parser.feed(text)
        parser.close()
        documents=[json.loads(s) for s in parser.scripts]
    rows=[]
    stack=list(documents)
    visited=0
    while stack:
        item=stack.pop()
        visited+=1
        if visited>MAX_NODES:
            raise ValueError('Publisher structured-data node budget exceeded')
        if isinstance(item,list):
            stack.extend(item)
        elif isinstance(item,dict):
            typ=item.get('@type')
            if typ=='BroadcastEvent' or isinstance(typ,list) and 'BroadcastEvent' in typ:
                service=item.get('publishedOn')
                ident=service.get('@id') if isinstance(service,dict) else service
                if ident==channel:
                    work=item.get('workPerformed')
                    if not isinstance(work,dict):
                        work={}
                    rows.append(_programme(item.get('name') or work.get('name'),
                        item.get('startDate'),item.get('endDate'),item.get('genre') or work.get('genre')))
                    if len(rows)>ps.MAX_ENTRIES:
                        raise ValueError('Publisher programme inventory exceeds limit')
            stack.extend(v for v in item.values() if isinstance(v,(dict,list)))
    return rows


def normalize(raw, source_id, feed, now):
    feed=binding(feed)
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BYTES:
        raise ValueError('Bound publisher feed bytes')
    adapter=feed['adapter']
    weekly=adapter in ('shmu-weekly','erewash-weekly','brum-weekly')
    if adapter=='shmu-weekly':
        if (source_id,feed['channel'],feed['url'])!=('shmu-fm','shmu-fm','https://www.shmu.org.uk/fm/schedule'):
            raise ValueError('Weekly adapter requires exact publisher binding')
        from .synthesis_shmu_schedule import rows as weekly_rows
        rows=weekly_rows(raw,now)
    elif adapter in ('bolton-daily','erewash-weekly','brum-weekly'):
        expected = {'bolton-daily':('bolton-fm','https://www.boltonfm.com/schedule/today'),
                    'erewash-weekly':('erewash-sound','https://www.erewashsound.com/schedule/'),
                    'brum-weekly':('brum-radio','https://brumradio.com/schedule/')}[adapter]
        if (source_id,feed['url'])!=expected or feed['channel']!=source_id:
            raise ValueError('Page adapter requires exact publisher binding')
        from . import synthesis_publisher_schedule_pages as pages
        rows={'bolton-daily':pages.bolton,'erewash-weekly':pages.erewash,
              'brum-weekly':pages.brum}[adapter](raw,now)
    else:
        rows=(xmltv if adapter=='xmltv' else json_ld)(raw,feed['channel'])
    # Retain only programmes relevant to the next day; no inferred formats.
    rows=[r for r in rows if ps.stamp(r['end_utc'])>now and ps.stamp(r['start_utc'])<now+FRESHNESS]
    rows.sort(key=lambda r:(r['start_utc'],r['end_utc'],r['title']))
    if not rows:
        raise ValueError('No current programme rows for configured channel')
    snapshot={'schema':ps.SCHEMA,'source_id':source_id,
        'published_reference':feed['url'],'retrieved_utc':now.isoformat(),
        'valid_until_utc':(now+FRESHNESS).isoformat(),'programmes':rows}
    if weekly:
        snapshot['schedule_basis']='recurring-weekly-template'
    elif adapter=='bolton-daily':
        snapshot['schedule_basis']='publisher-day-heading'
        snapshot['valid_until_utc']=min(now+FRESHNESS,pages.local_day_end(now)).isoformat()
    return ps.validate(snapshot,source_id)


def refresh(cache_root,source_id,feed,*,guard,now=None,fetcher=fetch):
    """Reuse current snapshots, refresh every six hours, fall back only while fresh."""
    feed=binding(feed)
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError('Expected timezone-aware refresh clock')
    now=now.astimezone(timezone.utc)
    guard()
    root=Path(cache_root)
    if not root.is_absolute() or root.resolve()!=root or root.is_symlink() or root.is_junction():
        raise ValueError('Invalid programme cache directory')
    root.mkdir(mode=0o700,exist_ok=True)
    if not root.is_dir() or root.is_symlink() or root.is_junction():
        raise ValueError('Invalid programme cache directory')
    path=root/(q.digest({'source':source_id,'feed':feed})+'.json')
    old=None
    if path.is_symlink() or path.is_junction():
        raise ValueError('Programme cache cannot be a link')
    if path.exists():
        try:
            if not path.is_file():
                raise ValueError('Invalid cache file')
            with path.open('rb') as stream:
                raw=stream.read(MAX_BYTES+1)
            if len(raw)>MAX_BYTES:
                raise ValueError('Programme cache exceeds byte budget')
            envelope=json.loads(raw)
            obj=ps.validate(envelope['snapshot'],source_id)
            if (envelope['snapshot_sha256']==q.digest(obj) and obj['published_reference']==feed['url']
                    and ps.stamp(obj['retrieved_utc'])<=now<ps.stamp(obj['valid_until_utc'])):
                old=obj
        except (OSError,ValueError,KeyError,TypeError):
            pass
    guard()
    if old is not None and now-ps.stamp(old['retrieved_utc'])<REFRESH:
        return old
    try:
        raw=fetcher(feed['url'],guard=guard)
        obj=normalize(raw,source_id,feed,now)
    except (OSError,ValueError,ET.ParseError,RecursionError,HTTPException,TypeError,KeyError,OverflowError):
        guard()
        return old
    guard()
    payload=json.dumps({'snapshot':obj,'snapshot_sha256':q.digest(obj)},ensure_ascii=True,
                       sort_keys=True,separators=(',',':')).encode()
    if len(payload)>MAX_BYTES:
        raise ValueError('Normalized publisher cache exceeds byte budget')
    fd,tmp=tempfile.mkstemp(prefix='.publisher-',dir=root)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return obj
