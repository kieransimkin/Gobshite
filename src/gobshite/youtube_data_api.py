"""Explicit, read-only YouTube Data API uploads metadata; no media or search requests."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import time
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from . import provider_backoff
from .geezer_media import PinnedHTTPS
from .geezer_intake import CHANNEL, date
from .street_interview_worklist import title
from .youtube_audio import VIDEO

HOST = 'www.googleapis.com'
ENV = 'GOBSHITE_YOUTUBE_API_KEY'
PROVIDER = 'youtube-data-api'
MAX_BODY = 1024 * 1024
MAX_RESULTS = 50
MAX_CACHED = 5000
TTL = 29 * 86400
DAILY_UNITS = 300
REQUEST_UNITS = 3


def failure(code, retry=None):
    from .regional_pipeline import FeedFailure
    return FeedFailure(code, retry)


def key():
    value = os.environ.get(ENV, '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{20,200}', value):
        raise failure('youtube-api-key-missing-or-invalid')
    return value


def quota_day(stamp):
    zone = ZoneInfo('America/Los_Angeles')
    now = datetime.fromtimestamp(stamp, zone)
    tomorrow = datetime.combine(now.date()+timedelta(days=1), datetime.min.time(), tzinfo=zone)
    return now.date().isoformat(), tomorrow.timestamp()


def json_body(raw):
    def unique(pairs):
        result = {}
        for k,v in pairs:
            if k in result:
                raise ValueError('Duplicate API response key')
            result[k] = v
        return result
    def invalid(_):
        raise ValueError('Non-finite API response')
    value = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)
    if not isinstance(value, dict):
        raise ValueError('Invalid API response')
    return value


def request(method, params, credential):
    if method not in ('channels','playlistItems','videos'):
        raise ValueError('Unsupported API endpoint')
    ips = sorted({x[4][0] for x in socket.getaddrinfo(HOST,443,type=socket.SOCK_STREAM)})
    if not ips or any(not ipaddress.ip_address(x).is_global or ipaddress.ip_address(x).is_multicast for x in ips):
        raise PermissionError('API host must resolve to public unicast')
    conn = PinnedHTTPS(HOST,ips[0])
    try:
        # Credential is in the documented header, never a URL/query or receipt.
        conn.request('GET','/youtube/v3/'+method+'?'+urlencode(params),headers={
            'X-Goog-Api-Key':credential,'Accept':'application/json','Accept-Encoding':'identity',
            'User-Agent':'Gobshite-youtube-public-metadata/1'})
        resp=conn.getresponse()
        stamp=time.time()
        retry=provider_backoff.retry_after(resp.getheader('Retry-After'),stamp)
        if resp.status in (429,503):
            raise failure(f'http-{resp.status}',retry)
        if resp.getheader('Content-Encoding','identity').lower()!='identity':
            raise failure('youtube-api-invalid-encoding')
        if resp.status not in (200,403):
            raise failure('youtube-api-authentication' if resp.status==401 else f'youtube-api-http-{resp.status}')
        data=bytearray();deadline=time.monotonic()+25
        while len(data)<=MAX_BODY:
            if time.monotonic()>deadline:
                raise TimeoutError('API reply deadline exceeded')
            chunk=resp.read1(min(65536,MAX_BODY+1-len(data)))
            if not chunk: break
            data.extend(chunk)
        if len(data)>MAX_BODY:
            raise failure('youtube-api-oversized-response')
        try:
            doc=json_body(bytes(data))
        except (ValueError,UnicodeError):
            raise failure('youtube-api-invalid-response') from None
        if resp.status==403:
            errors=doc.get('error',{})
            errors=errors.get('errors',[]) if isinstance(errors,dict) else []
            reasons={e.get('reason') for e in errors if isinstance(e,dict) and isinstance(e.get('reason'),str)}
            if reasons & {'quotaExceeded','dailyLimitExceeded','dailyLimitExceededUnreg','rateLimitExceeded','userRateLimitExceeded'}:
                _,reset=quota_day(stamp)
                raise failure('youtube-api-quota-exhausted',max(retry or 0,int(reset-stamp)+1))
            raise failure('youtube-api-authentication')
        kind=resp.getheader('Content-Type','').split(';')[0].strip().lower()
        if kind!='application/json':
            raise failure('youtube-api-invalid-response')
        return doc
    finally:
        conn.close()


def items(doc,kind,limit):
    rows=doc.get('items')
    if doc.get('kind')!=kind or not isinstance(rows,list) or len(rows)>limit or not all(isinstance(r,dict) for r in rows):
        raise failure('youtube-api-invalid-response')
    return rows


def discover(channel,cache,*,requester=None):
    """One channel, one uploads page, one batched public video metadata verification."""
    if not isinstance(channel,str) or not CHANNEL.fullmatch(channel):
        raise ValueError('Require exact approved YouTube channel ID')
    credential=key()
    cache.reserve(time.time())  # Pessimistic reservation is durable before any request.
    fetch=requester or request
    try:
        rows=items(fetch('channels',{'part':'contentDetails','id':channel,
            'fields':'kind,items(id,contentDetails/relatedPlaylists/uploads)'},credential),
            'youtube#channelListResponse',1)
        if len(rows)!=1 or rows[0].get('id')!=channel:
            raise failure('youtube-api-channel-mismatch')
        uploads=rows[0]['contentDetails']['relatedPlaylists']['uploads']
        if not isinstance(uploads,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',uploads):
            raise failure('youtube-api-invalid-uploads')
        entries=items(fetch('playlistItems',{'part':'contentDetails','playlistId':uploads,'maxResults':MAX_RESULTS,
            'fields':'kind,items(contentDetails/videoId)'},credential),'youtube#playlistItemListResponse',MAX_RESULTS)
        ids=[]
        for row in entries:
            video=row['contentDetails']['videoId']
            if not isinstance(video,str) or not VIDEO.fullmatch(video):
                raise failure('youtube-api-invalid-video-id')
            if video not in ids: ids.append(video)
        if not ids: return [],0
        videos=items(fetch('videos',{'part':'snippet,status','id':','.join(ids),
            'fields':'kind,items(id,snippet(channelId,title,publishedAt,liveBroadcastContent),status/privacyStatus)'},credential),
            'youtube#videoListResponse',MAX_RESULTS)
        results=[]; seen=set()
        for row in videos:
            video=row['id']; snippet=row['snippet']
            if video not in ids or video in seen or snippet['channelId']!=channel:
                raise failure('youtube-api-video-identity-mismatch')
            seen.add(video)
            if row['status']['privacyStatus']!='public' or snippet['liveBroadcastContent']!='none':
                continue
            name=title(snippet['title'])
            if name is None: continue
            results.append({'video_id':video,'channel_id':channel,'title':name,
                            'published':date(snippet['publishedAt'])})
        return results,len(ids)-len(results)
    except (KeyError,TypeError,AttributeError,ValueError) as exc:
        raise failure('youtube-api-invalid-response') from None


class Cache:
    """Separate expiring cache, not an episode/corpus database; no credentials."""
    def __init__(self,state):
        self.path=Path(state)/'youtube-data-api-cache.sqlite'
        if self.path.is_symlink() or (self.path.exists() and not self.path.is_file()):
            raise ValueError('Unsafe API cache path')
        with self.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS metadata (
                watch_id TEXT,source_id TEXT,channel_id TEXT,video_id TEXT,title TEXT,
                published TEXT,observed REAL,expires REAL,PRIMARY KEY(watch_id,video_id))''')
            db.execute('''CREATE TABLE IF NOT EXISTS budget (day TEXT PRIMARY KEY,units INTEGER NOT NULL)''')
            db.execute('DELETE FROM metadata WHERE expires<=?',(time.time(),))
        if os.name!='nt': self.path.chmod(0o600)

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path)) as db,db:
            db.row_factory=sqlite3.Row
            db.execute('PRAGMA secure_delete=ON')
            db.execute('BEGIN IMMEDIATE')
            yield db

    def reserve(self,stamp):
        day,reset=quota_day(stamp)
        with self.transaction() as db:
            db.execute('DELETE FROM budget WHERE day<>?',(day,))
            row=db.execute('SELECT units FROM budget WHERE day=?',(day,)).fetchone()
            used=row[0] if row else 0
            if used+REQUEST_UNITS>DAILY_UNITS:
                raise failure('youtube-api-local-budget',int(reset-stamp)+1)
            db.execute('INSERT INTO budget VALUES(?,?) ON CONFLICT(day) DO UPDATE SET units=excluded.units',
                       (day,used+REQUEST_UNITS))

    def store(self,watch_id,source_id,rows,stamp):
        with self.transaction() as db:
            db.execute('DELETE FROM metadata WHERE expires<=?',(stamp,))
            new=0
            for row in rows:
                if db.execute('SELECT 1 FROM metadata WHERE watch_id=? AND video_id=?',(watch_id,row['video_id'])).fetchone() is None:
                    new+=1
                db.execute('''INSERT INTO metadata VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(watch_id,video_id) DO UPDATE SET
                    source_id=excluded.source_id,channel_id=excluded.channel_id,title=excluded.title,
                    published=excluded.published,observed=excluded.observed,expires=excluded.expires''',
                    (watch_id,source_id,row['channel_id'],row['video_id'],row['title'],row['published'],stamp,stamp+TTL))
            db.execute('DELETE FROM metadata WHERE rowid IN (SELECT rowid FROM metadata ORDER BY observed DESC,rowid DESC LIMIT -1 OFFSET ?)',(MAX_CACHED,))
        return new

    def rows(self,allowed,stamp,limit=100):
        with self.transaction() as db:
            db.execute('DELETE FROM metadata WHERE expires<=?',(stamp,))
            rows=[dict(r) for r in db.execute('SELECT * FROM metadata ORDER BY published DESC,video_id')]
            # A disabled, changed or revoked provider binding removes cached metadata.
            for row in rows:
                if allowed.get(row['watch_id'])!=(row['source_id'],row['channel_id']):
                    db.execute('DELETE FROM metadata WHERE watch_id=? AND video_id=?',(row['watch_id'],row['video_id']))
            rows=[r for r in rows if allowed.get(r['watch_id'])==(r['source_id'],r['channel_id'])]
            day,reset=quota_day(stamp)
            budget=db.execute('SELECT units FROM budget WHERE day=?',(day,)).fetchone()
        return {'rows':rows[:limit],'count':len(rows),'truncated':len(rows)>limit,
                'quota_reserved_units':budget[0] if budget else 0,'quota_daily_cap':DAILY_UNITS,
                'quota_reset_epoch':reset,'scope':'metadata-only','recording_authorized':False,'training_authorized':False}
