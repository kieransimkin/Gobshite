"""Public publication discovery and attributed, rights-checked speech intake.

Discovery retains publication references, not a person's private activity or
post contents. No browser scraping, login, media download or voice recognition.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import http.client
from importlib.resources import files
import json
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4
import xml.etree.ElementTree as ET

from .daemon_ops import workspace_path
from .geezers import canonical, key, now, text
from .style import Style
from .social_connectors import DID, X_ID, bluesky_items, x_items
from .social_extended import MODES, FETCHERS, check_binding

MAX_FEED = 512 * 1024
MAX_ITEMS = 500
HOSTS = {
    'youtube': {'www.youtube.com', 'youtube.com'},
    'instagram': {'www.instagram.com', 'instagram.com'},
    'facebook': {'www.facebook.com', 'facebook.com'},
    'x': {'x.com', 'www.x.com', 'twitter.com', 'www.twitter.com'},
    'tiktok': {'www.tiktok.com', 'tiktok.com'},
    'threads': {'www.threads.net', 'threads.net', 'www.threads.com', 'threads.com'},
    'bluesky': {'bsky.app'},
}
ATOM = '{http://www.w3.org/2005/Atom}'
YT = '{http://www.youtube.com/xml/schemas/2015}'
CHANNEL = re.compile(r'UC[A-Za-z0-9_-]{22}')
VIDEO = re.compile(r'[A-Za-z0-9_-]{11}')


def profile_leads():
    return json.loads(files('gobshite.data').joinpath('geezer-social-profiles.json').read_text(encoding='utf-8'))


def profile_coverage():
    """One audit row per nomination; no inferred account or assertion of absence."""
    from .geezers import nominations
    leads=profile_leads()
    research=json.loads(files('gobshite.data').joinpath('geezer-source-research.json').read_text(encoding='utf-8'))
    rows=[]
    for person in nominations():
        matches=[p for p in leads if p['speaker']==person['id']]
        exact=sum(bool(p['account_id'] and p['profile_url']) for p in matches)
        rows.append({'speaker':person['id'],'name':person['name'],'dialects':person['dialects'],
                     'status':'exact-lead' if exact else 'platform-lead' if matches else 'unresolved',
                     'exact_links':exact,'profile_references':len(matches),
                     'nomination_evidence':person['evidence'],'references':person['references'],
                     'nomination_kind':person['kind'],'research_note':research.get(person['id'])})
    return {'nominees':len(rows),'with_profile_leads':sum(x['profile_references']>0 for x in rows),
            'with_exact_links':sum(x['exact_links']>0 for x in rows),'profiles':len(leads),
            'exact_links':sum(x['exact_links'] for x in rows),'rows':rows}


def date(value):
    d = datetime.fromisoformat(text(value, 'publication date', 80).replace('Z', '+00:00'))
    if d.tzinfo is None:
        raise ValueError('Publication date must include timezone')
    return d.astimezone(timezone.utc).isoformat()


def url(value, platform):
    value = text(value, 'public URL', 2048)
    u = urlsplit(value)
    if (platform not in HOSTS or u.scheme != 'https' or u.netloc not in HOSTS[platform]
            or not u.path or u.path == '/' or u.fragment or any(c.isspace() or ord(c)<32 for c in value)):
        raise ValueError('Use an exact HTTPS URL on the selected public platform')
    # Prevent storage of tracking tokens or access credentials in query strings.
    if u.query and not (platform == 'youtube' and u.path == '/watch' and re.fullmatch(r'v=[A-Za-z0-9_-]{11}', u.query)):
        raise ValueError('Use a canonical public link without tracking parameters')
    return value


def yt_items(channel, data, *, include_title=False):
    if len(data) > MAX_FEED or re.search(rb'<!\s*(?:DOCTYPE|ENTITY)', data, re.I) or b'\0' in data:
        raise ValueError('Unsafe or oversized feed')
    root = ET.fromstring(data.decode('utf-8'))
    # YouTube sometimes omits the UC prefix in the feed-level ID,
    # while individual entries still carry the full channel ID.
    if not CHANNEL.fullmatch(channel):
        raise ValueError('Invalid requested channel ID')
    if root.tag != ATOM+'feed' or root.findtext(YT+'channelId') not in (channel, channel[2:]):
        raise ValueError('Feed channel identity mismatch')
    rows = []
    for entry in root.findall(ATOM+'entry'):
        if entry.findtext(YT+'channelId') != channel:
            raise ValueError('Unexpected entry channel')
        video = entry.findtext(YT+'videoId', '')
        if not VIDEO.fullmatch(video):
            raise ValueError('Invalid video ID')
        rows.append({'id':video, 'url':'https://www.youtube.com/watch?v='+video,
                     'published':entry.findtext(ATOM+'published'), 'public':True})
        if include_title:
            rows[-1]['title']=entry.findtext(ATOM+'title')
    return rows


def fetch_youtube(channel):
    """Only the fixed public YouTube publication feed; no redirect or arbitrary host."""
    if not CHANNEL.fullmatch(channel):
        raise ValueError('A stable YouTube channel ID is required')
    conn = http.client.HTTPSConnection('www.youtube.com', timeout=8)
    try:
        conn.request('GET', '/feeds/videos.xml?channel_id='+channel,
                     headers={'User-Agent':'Gobshite-public-feed/0.1', 'Accept':'application/atom+xml'})
        r = conn.getresponse()
        if r.status != 200:
            raise RuntimeError('Public feed unavailable: HTTP '+str(r.status))
        data = r.read(MAX_FEED+1)
        return yt_items(channel, data)
    finally:
        conn.close()


class Intake:
    def __init__(self, registry, root, *, fetch=fetch_youtube, fetch_bluesky=bluesky_items, fetch_x=x_items):
        self.r, self.root, self.fetch = registry, Path(root).resolve(), fetch
        self.fetch_bluesky, self.fetch_x = fetch_bluesky, fetch_x
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread = None
        with self.r.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS social_watches (
                id TEXT PRIMARY KEY, speaker TEXT NOT NULL, platform TEXT NOT NULL, account_id TEXT NOT NULL,
                record TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0, next_due REAL NOT NULL DEFAULT 0,
                last_scan TEXT, last_result TEXT, UNIQUE(speaker,platform,account_id))''')
            db.execute('''CREATE TABLE IF NOT EXISTS social_items (
                id TEXT PRIMARY KEY, watch_id TEXT NOT NULL REFERENCES social_watches(id), external_id TEXT NOT NULL,
                url TEXT NOT NULL, published TEXT NOT NULL, discovered TEXT NOT NULL, removed INTEGER NOT NULL DEFAULT 0,
                UNIQUE(watch_id,external_id))''')

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name='gobshite-public-feed-monitor', daemon=False)
            self.thread.start()

    def stop(self):
        self.stop_event.set()

    def close(self):
        self.stop()
        if self.thread is not None:
            self.thread.join()

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                with closing(self.r.connect()) as db:
                    due = db.execute('SELECT id FROM social_watches WHERE enabled=1 AND next_due<=? ORDER BY next_due LIMIT 1',(time.time(),)).fetchone()
                if due and not self.stop_event.is_set():
                    self.poll(due[0], due_only=True)
            except Exception:
                # A bad feed must not kill the daemon. poll records safe errors.
                pass
            self.stop_event.wait(2)

    @staticmethod
    def _watch(db, watch_id):
        row = db.execute('SELECT * FROM social_watches WHERE id=?',(key(watch_id),)).fetchone()
        if row is None:
            raise FileNotFoundError('Unknown watch')
        return row

    @staticmethod
    def _public(row):
        out = {k:row[k] for k in ('id','speaker','platform','account_id','last_scan','last_result','next_due')}
        return {**out, **json.loads(row['record']), 'enabled':bool(row['enabled'])}

    def create(self, *, speaker, platform, account_id, profile_url, ownership_evidence, access_basis,
               official_public, mode='manifest', manifest_path=None, interval_seconds=900, account_handle=None):
        if official_public is not True:
            raise PermissionError('Only verified official public publication profiles are eligible')
        if type(interval_seconds) is not int or not 300<=interval_seconds<=86400:
            raise ValueError('Interval must be 300–86400 seconds')
        account_id = key(account_id)
        profile_url = url(profile_url, platform)
        if mode=='youtube-feed':
            if platform!='youtube' or not CHANNEL.fullmatch(account_id) or manifest_path is not None or urlsplit(profile_url).path!='/channel/'+account_id:
                raise ValueError('YouTube feed needs the matching stable channel URL')
        elif mode=='bluesky-api':
            if platform!='bluesky' or not DID.fullmatch(account_id) or manifest_path is not None or urlsplit(profile_url).path!='/profile/'+account_id:
                raise ValueError('Bluesky API needs matching stable DID profile URL')
        elif mode=='x-api':
            if interval_seconds<3600:
                raise ValueError('X API watches require at least an hourly cadence')
            if platform!='x' or not X_ID.fullmatch(account_id) or manifest_path is not None or urlsplit(profile_url).path!='/i/user/'+account_id:
                raise ValueError('X API needs matching numeric account profile URL')
        elif mode in MODES:
            if platform!=MODES[mode] or manifest_path is not None or interval_seconds<3600:
                raise ValueError('Native platform watches require matching platform and at least hourly cadence')
            check_binding(mode,account_id,account_handle,profile_url)
        elif mode=='manifest':
            workspace_path(self.root, manifest_path)
        else:
            raise ValueError('Unknown access mode')
        record={'profile_url':profile_url,'ownership_evidence':text(ownership_evidence,'ownership evidence',4096),
                'access_basis':text(access_basis,'approved public access method',4096),'mode':mode,
                'manifest_path':manifest_path,'interval_seconds':interval_seconds}
        if mode in MODES:
            record['account_handle']=account_handle
        with self.r.transaction() as db:
            self.r._nominee(db,speaker)
            if db.execute('SELECT 1 FROM social_watches WHERE speaker=? AND platform=? AND account_id=?',(speaker,platform,account_id)).fetchone():
                raise FileExistsError('Watch already registered')
            watch_id=uuid4().hex
            db.execute('INSERT INTO social_watches(id,speaker,platform,account_id,record) VALUES (?,?,?,?,?)',
                       (watch_id,speaker,platform,account_id,canonical(record)))
            return self._public(self._watch(db,watch_id))

    def watches(self, speaker=None):
        with closing(self.r.connect()) as db:
            return [self._public(r) for r in db.execute('SELECT * FROM social_watches WHERE (? IS NULL OR speaker=?) ORDER BY id LIMIT 1000',(speaker,speaker))]

    def enable(self, watch_id, *, enabled):
        if type(enabled) is not bool:
            raise ValueError('enabled must be boolean')
        with self.r.transaction() as db:
            self._watch(db,watch_id)
            db.execute('UPDATE social_watches SET enabled=?,next_due=0 WHERE id=?',(int(enabled),watch_id))
            return self._public(self._watch(db,watch_id))

    def _manifest(self, w):
        path=workspace_path(self.root,w['manifest_path'])
        with path.open('rb') as f:
            raw=f.read(MAX_FEED+1)
        if len(raw)>MAX_FEED:
            raise ValueError('Manifest too large')
        obj=json.loads(raw)
        if not isinstance(obj,dict) or set(obj)!={'account_id','items'} or obj['account_id']!=w['account_id']:
            raise ValueError('Manifest account identity mismatch')
        return obj['items']

    @staticmethod
    def _clean_items(w, rows):
        if not isinstance(rows,list) or len(rows)>MAX_ITEMS:
            raise ValueError('Expected a bounded publication list')
        clean=[]; seen=set()
        for row in rows:
            if not isinstance(row,dict) or set(row)!={'id','url','published','public'} or row['public'] is not True:
                raise ValueError('Only public publication metadata is accepted')
            external=key(row['id'])
            link=url(row['url'],w['platform'])
            if w['platform']=='youtube' and (not VIDEO.fullmatch(external) or link!='https://www.youtube.com/watch?v='+external):
                raise ValueError('YouTube item identity mismatch')
            if w['mode']=='bluesky-api' and link!='https://bsky.app/profile/'+w['account_id']+'/post/'+external:
                raise ValueError('Bluesky item identity mismatch')
            if w['mode']=='x-api' and link!='https://x.com/i/web/status/'+external:
                raise ValueError('X item identity mismatch')
            if external in seen:
                raise ValueError('Duplicate item in manifest')
            seen.add(external)
            identity=[w['speaker'],w['platform'],external]
            if w['platform']=='bluesky':
                identity.insert(2,w['account_id'])
            item_id='social-'+hashlib.sha256(canonical(identity).encode()).hexdigest()
            clean.append((item_id,w['id'],external,link,date(row['published']),now()))
        return clean

    def poll(self, watch_id, *, due_only=False):
        # One bounded poll at a time; update schedule before I/O, and never retry
        # automatically before the configured cadence. No post body is retained.
        with self.lock:
            with self.r.transaction() as db:
                w=self._public(self._watch(db,watch_id))
                if not w['enabled']:
                    if due_only: return {'status':'disabled'}
                    raise PermissionError('Watch is disabled')
                if w['next_due']>time.time():
                    return {'status':'not-due','next_due':w['next_due']}
                db.execute('UPDATE social_watches SET next_due=? WHERE id=?',(time.time()+w['interval_seconds'],watch_id))
            try:
                fetcher={'youtube-feed':self.fetch,'bluesky-api':self.fetch_bluesky,'x-api':self.fetch_x}.get(w['mode'])
                if w['mode'] in FETCHERS:
                    rows=FETCHERS[w['mode']](w['account_id'],w.get('account_handle'))
                else:
                    rows=fetcher(w['account_id']) if fetcher else self._manifest(w)
                clean=self._clean_items(w,rows)
                with self.r.transaction() as db:
                    if not self._watch(db,watch_id)['enabled']:
                        return {'status':'disabled'}
                    added=0
                    for record in clean:
                        added+=db.execute('INSERT OR IGNORE INTO social_items(id,watch_id,external_id,url,published,discovered) VALUES (?,?,?,?,?,?)',record).rowcount
                    db.execute('UPDATE social_watches SET last_scan=?,last_result=? WHERE id=?',(now(),'ok',watch_id))
                return {'status':'ok','found':len(clean),'added':added}
            except Exception as exc:
                # Don't write feed content, credentials or raw exception messages to logs.
                result='error:'+type(exc).__name__
                with self.r.transaction() as db:
                    db.execute('UPDATE social_watches SET last_scan=?,last_result=? WHERE id=?',(now(),result,watch_id))
                return {'status':'error','reason':type(exc).__name__}

    def items(self, *, speaker=None, watch_id=None, after=0, limit=100):
        if type(after) is not int or not 0<=after<2**63 or type(limit) is not int or not 1<=limit<=100:
            raise ValueError('Invalid pagination')
        with closing(self.r.connect()) as db:
            rows=db.execute('''SELECT i.rowid AS cursor,i.*,w.speaker,w.platform FROM social_items i JOIN social_watches w ON i.watch_id=w.id
                WHERE i.rowid>? AND i.removed=0 AND (? IS NULL OR w.speaker=?) AND (? IS NULL OR w.id=?) ORDER BY i.rowid LIMIT ?''',
                (after,speaker,speaker,watch_id,watch_id,limit+1)).fetchall()
        return {'items':[{k:r[k] for k in ('id','watch_id','external_id','url','published','discovered','speaker','platform')} for r in rows[:limit]],
                'next_after':rows[limit-1]['cursor'] if len(rows)>limit else None}

    def _item(self, db, item_id):
        row=db.execute('''SELECT i.*,w.speaker,w.platform,w.enabled FROM social_items i JOIN social_watches w ON i.watch_id=w.id
            WHERE i.id=? AND i.removed=0''',(key(item_id),)).fetchone()
        if row is None:
            raise FileNotFoundError('Unknown publication')
        return row

    def prepare_segment(self, item_id, *, grant_id, dialect, segment_id, era, register, material_kind,
                        attribution_evidence, speaker_confirmed, year=None, context=''):
        if speaker_confirmed is not True:
            raise PermissionError('Explicit segment-level speaker attribution required')
        evidence=text(attribution_evidence,'speaker attribution evidence',900)
        key(segment_id)
        Style(era=era,year=year,dialect=dialect,register=register)
        if material_kind not in ('conversation','interview','performance','literary','reconstruction','social-post'):
            raise ValueError('Unknown material kind')
        with closing(self.r.connect()) as db:
            item=self._item(db,item_id)
            if not item['enabled']:
                raise PermissionError('Watch is disabled')
            self.r._grant(db,key(grant_id),item['speaker'],item_id)
            if not db.execute('SELECT 1 FROM certifications WHERE speaker=? AND dialect=? AND withdrawn IS NULL',(item['speaker'],dialect)).fetchone():
                raise PermissionError('Speaker not certified for this dialect')
            provenance=f"Public publication {item['url']} ({item['published']}); attribution: {evidence}"
            if context:
                provenance+='; '+text(context,'context',300)
            text(provenance,'source context',2048)
            return dict(speaker=item['speaker'],dialect=dialect,grant_id=grant_id,source_key=item_id,segment_id=segment_id,
                        era=era,register=register,material_kind=material_kind,context=provenance,year=year)

    def ingest(self, item_id, *, transcript, **metadata):
        return self.r.ingest(transcript=transcript,**self.prepare_segment(item_id,**metadata))

    def ingest_many(self, rows):
        """Bounded, resumable connector intake; per-segment outcomes, no raw text in response."""
        if not isinstance(rows,list) or not 1<=len(rows)<=100 or any(not isinstance(row,dict) for row in rows):
            raise ValueError('Expected 1–100 attributed segments')
        results=[]
        for index,row in enumerate(rows):
            try:
                values=dict(row); item_id=values.pop('item_id')
                result=self.ingest(item_id,**values)
                results.append({'index':index,'status':'pending-or-existing','sample_id':result['id'],'review_status':result['status']})
            except (ValueError, TypeError, KeyError, PermissionError, FileNotFoundError, FileExistsError) as exc:
                results.append({'index':index,'status':'blocked','reason':type(exc).__name__})
        return {'results':results,'accepted':sum(row['status']!='blocked' for row in results)}

    def suggestions(self, dialect, *, limit=30):
        """Frequency-based collocation leads, never automatic dialect attestations."""
        from collections import Counter, defaultdict
        from .style import DIALECTS
        if dialect not in DIALECTS or type(limit) is not int or not 1<=limit<=100:
            raise ValueError('Invalid dialect or limit')
        counts=Counter(); speakers=defaultdict(set)
        with closing(self.r.connect()) as db:
            for row in db.execute("SELECT * FROM samples WHERE status='approved' AND dialect=? ORDER BY created LIMIT 10000",(dialect,)):
                try:
                    self.r._eligible(db,row)
                except PermissionError:
                    continue
                rec=json.loads(row['record'])
                # Only natural-speech or explicitly authored posts, not reconstruction.
                if rec['material_kind'] not in ('conversation','interview','social-post'):
                    continue
                tokens=re.findall(r"[a-z]+(?:'[a-z]+)?",rec['transcript'].casefold())
                for n in (2,3,4):
                    for i in range(len(tokens)-n+1):
                        phrase=' '.join(tokens[i:i+n]); counts[phrase]+=1; speakers[phrase].add(row['speaker'])
        candidates=sorted((p for p in counts if len(speakers[p])>=2),key=lambda p:(-len(speakers[p]),-counts[p],p))[:limit]
        return [{'expression':p,'occurrences':counts[p],'speakers':len(speakers[p]),'status':'review-lead'} for p in candidates]
