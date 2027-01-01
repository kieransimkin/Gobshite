"""Persistent, opt-in publisher intake. Discovery is not training permission.

The daemon polls explicit approved feeds and operator-maintained attributed
manifests. Only source-authorised, speaker-reviewed segments enter the existing
registry, always pending review. Model work shares the ordinary job worker.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import tempfile
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4
import xml.etree.ElementTree as ET

from .daemon_ops import workspace_path
from .geezers import canonical, key, now, text, KINDS
from .geezer_intake import CHANNEL, date, yt_items
from .geezer_media import PinnedHTTPS, file_hash, verify_wav, MAX_BYTES
from .regional_sources import catalogue
from .style import Style
from . import provider_backoff

MAX_MANIFEST = 2 * 1024 * 1024
MAX_FEED = 1024 * 1024
ATOM = '{http://www.w3.org/2005/Atom}'


def poll_delay(interval, failures):
    """Bounded exponential backoff; never poll faster than configured."""
    return min(86400, interval * (2 ** min(failures, 8)))


def productive_delay(interval, empty_polls):
    """Slow quiet feeds only, preserving the configured minimum."""
    return min(86400, interval * (2 ** min(empty_polls // 4, 3)))


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def public_url(value):
    value = text(value, 'publication URL', 2048)
    u = urlsplit(value)
    if (u.scheme != 'https' or not u.hostname or u.username is not None or u.password is not None
            or u.port not in (None, 443) or u.fragment or any(c.isspace() or ord(c) < 32 for c in value)
            or (u.query and not (u.hostname in ('youtube.com', 'www.youtube.com') and u.path == '/watch'
                                 and re.fullmatch(r'v=[A-Za-z0-9_-]{11}', u.query)))):
        raise ValueError('Expected canonical public HTTPS URL without credentials or tracking')
    return value


def source_key(source, url):
    return 'regional-' + digest([key(source), public_url(url)])


def bounded_json(path, limit=MAX_MANIFEST):
    with path.open('rb') as f:
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('Regional input exceeds size limit')
    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError('Duplicate JSON key')
            out[k] = v
        return out
    return json.loads(raw, object_pairs_hook=unique)


def parse_feed(data):
    if len(data) > MAX_FEED or b'\0' in data or re.search(rb'<!\s*(?:DOCTYPE|ENTITY)', data, re.I):
        raise ValueError('Unsafe or oversized publication feed')
    root = ET.fromstring(data.decode('utf-8'))
    if root.tag == 'rss':
        channel = root.find('channel')
        if channel is None:
            raise ValueError('Missing RSS channel')
        entries = [(i.findtext('link'), i.findtext('pubDate')) for i in channel.findall('item')]
        convert = lambda v: parsedate_to_datetime(v).astimezone(timezone.utc).isoformat() if parsedate_to_datetime(v).tzinfo else None
    elif root.tag == ATOM + 'feed':
        entries = []
        for i in root.findall(ATOM + 'entry'):
            link = next((l.get('href') for l in i.findall(ATOM+'link') if l.get('rel', 'alternate') == 'alternate'), None)
            entries.append((link, i.findtext(ATOM+'published') or i.findtext(ATOM+'updated')))
        convert = date
    else:
        raise ValueError('Expected RSS 2.0 or Atom feed')
    if len(entries) > 500:
        raise ValueError('Too many feed entries')
    result = {}
    skipped = 0
    for link, published in entries:
        try:
            link = public_url(link)
            stamp = convert(published)
            if stamp is None:
                raise ValueError('Missing timezone')
            result[link] = {'url': link, 'published': stamp}
        except (ValueError, TypeError, OverflowError, AttributeError):
            skipped += 1
    return list(result.values()), skipped


def approved_feed_binding(feed_key, source_id):
    path = Path(os.environ.get('GOBSHITE_REGIONAL_FEEDS', ''))
    if not path.is_absolute() or not path.is_file() or path.is_symlink():
        raise PermissionError('Host-approved regional feed inventory is not configured')
    data = bounded_json(path, 512*1024)
    if data.get('schema') != 'gobshite.regional-feeds.v1' or not isinstance(data.get('feeds'), dict):
        raise ValueError('Invalid regional feed inventory')
    row = data['feeds'].get(feed_key)
    if not isinstance(row, dict) or not {'source_id', 'url', 'access_evidence'} <= set(row) <= {'source_id', 'url', 'access_evidence', 'archive_metadata', 'metadata_provider'} or row['source_id'] != source_id:
        raise PermissionError('Feed is not approved for this publisher')
    text(row['access_evidence'], 'access evidence', 2000)
    archive=row.get('archive_metadata',False)
    if type(archive) is not bool:
        raise ValueError('Archive metadata permission must be boolean')
    provider=row.get('metadata_provider','rss')
    if provider not in ('rss','youtube-data-api') or provider=='youtube-data-api' and archive:
        raise ValueError('Choose explicit RSS or YouTube Data API metadata provider, not concurrent archive')
    value=row['url']
    u=urlsplit(value)
    # YouTube's official channel feed requires one nonsecret query parameter.
    if (u.scheme=='https' and u.netloc=='www.youtube.com' and u.path=='/feeds/videos.xml'
            and not u.fragment and u.query.startswith('channel_id=') and CHANNEL.fullmatch(u.query[11:])):
        return value,archive,provider
    if archive or provider!='rss':
        raise ValueError('Archive metadata applies only to exact YouTube channel feeds')
    return public_url(value),False,provider


def approved_feed_record(feed_key,source_id):
    return approved_feed_binding(feed_key,source_id)[:2]


def approved_feed(feed_key, source_id):
    return approved_feed_record(feed_key, source_id)[0]


class FeedFailure(RuntimeError):
    """Safe diagnostic code; never contains remote body, URL or secrets."""
    def __init__(self, code, retry_after_seconds=None):
        self.code = code
        self.retry_after_seconds = retry_after_seconds
        super().__init__(code)


def fetch_feed(feed_key, source_id, *, api_cache=None, expected=None):
    binding=approved_feed_binding(feed_key,source_id)
    if expected is not None and binding!=expected:
        raise PermissionError('Approved provider changed')
    u=urlsplit(binding[0])
    if binding[2]=='youtube-data-api':
        from . import youtube_data_api
        if api_cache is None:
            raise ValueError('Data API requires persistent quota reservation')
        return youtube_data_api.discover(u.query[11:],api_cache)
    ips = sorted({x[4][0] for x in socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)})
    if not ips or any(not ipaddress.ip_address(x).is_global or ipaddress.ip_address(x).is_multicast for x in ips):
        raise PermissionError('Feed must resolve exclusively to public unicast addresses')
    conn = PinnedHTTPS(u.hostname, ips[0])
    try:
        conn.request('GET', (u.path or '/') + ('?' + u.query if u.query else ''), headers={
            'Accept': 'application/rss+xml, application/atom+xml, application/xml, text/xml',
            'User-Agent': 'Gobshite-regional-publication-discovery/0.1', 'Accept-Encoding': 'identity'})
        resp = conn.getresponse()
        if resp.status != 200 or resp.getheader('Content-Encoding', 'identity') != 'identity':
            code = f'http-{resp.status}' if resp.status != 200 else 'unsupported-content-encoding'
            retry = provider_backoff.retry_after(resp.getheader('Retry-After'), time.time())
            raise FeedFailure(code, retry)
        data = bytearray(); deadline = time.monotonic() + 25
        while len(data) <= MAX_FEED:
            if time.monotonic() > deadline:
                raise TimeoutError('Feed deadline exceeded')
            chunk = resp.read1(min(65536, MAX_FEED + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        if u.netloc=='www.youtube.com' and u.path=='/feeds/videos.xml' and u.query.startswith('channel_id='):
            try:
                return [{'url':r['url'],'published':r['published'],'video_id':r['id'],
                         'channel_id':u.query[11:],'title':r['title']}
                        for r in yt_items(u.query[11:],bytes(data),include_title=True)],0
            except (ValueError, ET.ParseError) as exc:
                raise FeedFailure('youtube-feed-validation') from exc
        try:
            return parse_feed(bytes(data))
        except (ValueError, ET.ParseError) as exc:
            raise FeedFailure('rss-atom-validation') from exc
    finally:
        conn.close()


def read_manifest(root, path, source):
    obj = bounded_json(workspace_path(root, path))
    if not isinstance(obj, dict) or set(obj) != {'schema', 'source_id', 'episodes'} or obj['schema'] != 'gobshite.regional-manifest.v1' or obj['source_id'] != source:
        raise ValueError('Manifest identity mismatch')
    rows = obj['episodes']
    if not isinstance(rows, list) or len(rows) > 500:
        raise ValueError('Expected at most 500 episodes')
    seen = set(); total = 0; result = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'url', 'published', 'segments'}:
            raise ValueError('Invalid episode record')
        url = public_url(row['url']); episode = source_key(source, url)
        if episode in seen:
            raise ValueError('Duplicate episode in manifest')
        seen.add(episode)
        segments = row['segments']
        if not isinstance(segments, list) or len(segments) > 100:
            raise ValueError('Expected at most 100 segments per episode')
        total += len(segments)
        if total > 500:
            raise ValueError('Too many segments in manifest')
        ids = set()
        for seg in segments:
            validate_segment(root, seg)
            if seg['id'] in ids:
                raise ValueError('Duplicate segment identity')
            ids.add(seg['id'])
        result.append({'id': episode, 'url': url, 'published': date(row['published']), 'segments': segments})
    return result


COMMON = {'id','speaker','dialect','grant_id','era','register','material_kind','context','attribution_evidence','speaker_confirmed'}


def validate_segment(root, seg):
    if not isinstance(seg, dict) or not COMMON <= set(seg) or set(seg)-COMMON-{'transcript','audio','year'} or ('transcript' in seg) == ('audio' in seg):
        raise ValueError('Expected attributed transcript or audio segment')
    for k in ('id','speaker','grant_id'):
        key(seg[k])
    Style(dialect=seg['dialect'], era=seg['era'], register=seg['register'], year=seg.get('year'))
    if seg['material_kind'] not in KINDS or seg['speaker_confirmed'] is not True:
        raise PermissionError('Explicit reviewed speaker attribution required')
    text(seg['context'], 'source context', 500); text(seg['attribution_evidence'], 'attribution evidence', 700)
    if 'transcript' in seg:
        text(seg['transcript'], 'transcript', 16000, preserve=True)
        return
    a = seg['audio']
    required = {'path','sha256','start_ms','end_ms','asr_model'}
    if not isinstance(a, dict) or not required <= set(a) or set(a)-required-{'device','vad_mode','clip_grant_id'}:
        raise ValueError('Expected hash-pinned local audio range and local ASR model')
    workspace_path(root, a['path']); workspace_path(root, a['asr_model'])
    if 'clip_grant_id' in a:
        key(a['clip_grant_id'])
    if not isinstance(a['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', a['sha256']):
        raise ValueError('Expected exact WAV digest')
    first,last = a['start_ms'],a['end_ms']
    if type(first) is not int or type(last) is not int or not 0 <= first < last <= 86400000 or last-first > 120000:
        raise ValueError('Audio range must be at most 120 seconds')
    if a.get('device','cpu') not in ('cpu','cuda') or a.get('vad_mode','speech') not in ('speech','full'):
        raise ValueError('Invalid local speech settings')


def job_params(values):
    if set(values) != {'plan_id','fingerprint'}:
        raise ValueError('Expected immutable regional segment plan reference')
    if not isinstance(values['fingerprint'], str) or not re.fullmatch('[0-9a-f]{64}', values['fingerprint']):
        raise ValueError('Invalid regional plan fingerprint')
    return {'plan_id':key(values['plan_id']), 'fingerprint':values['fingerprint']}


class RegionalPipeline:
    def __init__(self, service, *, fetch=fetch_feed):
        self.s, self.r, self.root = service, service.geezers, service.root
        self.fetch = fetch
        self.next_clip_purge = 0.0
        self.next_archive_check = 0.0
        self.next_api_purge = 0.0
        from .youtube_data_api import Cache
        self.api_cache = Cache(self.s.state)
        self.last_cycle = None
        self.sources = {r['id']:r for r in catalogue()['sources']}
        self.lock = threading.RLock(); self.stop_event = threading.Event(); self.thread = None
        with self.r.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS regional_watches (
                  id TEXT PRIMARY KEY, source_id TEXT NOT NULL, record TEXT NOT NULL,
                  enabled INTEGER NOT NULL DEFAULT 0, next_due REAL NOT NULL DEFAULT 0,
                  last_scan TEXT, last_result TEXT);
                CREATE TABLE IF NOT EXISTS regional_episodes (
                  id TEXT PRIMARY KEY, source_id TEXT NOT NULL, url TEXT NOT NULL,
                  published TEXT NOT NULL, discovered TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS regional_youtube_titles (
                  episode_id TEXT PRIMARY KEY REFERENCES regional_episodes(id),
                  watch_id TEXT NOT NULL REFERENCES regional_watches(id),
                  video_id TEXT NOT NULL, channel_id TEXT NOT NULL,
                  title TEXT NOT NULL, observed_utc TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS regional_plans (
                  id TEXT PRIMARY KEY, watch_id TEXT NOT NULL, episode_id TEXT NOT NULL,
                  segment_id TEXT NOT NULL, fingerprint TEXT NOT NULL, state TEXT NOT NULL,
                  error TEXT, job_id TEXT, created TEXT NOT NULL, UNIQUE(episode_id,segment_id));
                CREATE TABLE IF NOT EXISTS regional_pair_jobs (
                  sample_id TEXT NOT NULL, revision INTEGER NOT NULL, job_id TEXT NOT NULL,
                  created TEXT NOT NULL, PRIMARY KEY(sample_id,revision));
                CREATE TABLE IF NOT EXISTS regional_settings (id INTEGER PRIMARY KEY CHECK(id=1), record TEXT NOT NULL);
            ''')
            from .youtube_catalogue import ensure_schema
            ensure_schema(db)
            # Upgrade existing SQLite databases without changing watch policies.
            columns = {row[1] for row in db.execute('PRAGMA table_info(regional_watches)')}
            provider_backoff.ensure_schema(db)
            if 'consecutive_failures' not in columns:
                db.execute('ALTER TABLE regional_watches ADD COLUMN consecutive_failures INTEGER NOT NULL DEFAULT 0')
            for column in ('successful_polls', 'empty_polls', 'episodes_found', 'segments_found'):
                if column not in columns:
                    db.execute(f'ALTER TABLE regional_watches ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0')
            db.execute('INSERT OR IGNORE INTO regional_settings VALUES (1,?)', (canonical({'auto_pairs':False,'max_jobs_per_day':48}),))

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name='gobshite-regional-intake', daemon=False)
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
                result=self.tick()
                self.last_cycle={'at':now(),'result':result}
                if time.monotonic() >= self.next_clip_purge:
                    self.next_clip_purge = time.monotonic() + 60
                    self.s.clips.purge()
            except Exception as exc:
                # Never retain source text, credentials or raw exception messages.
                self.last_cycle={'at':now(),'error':type(exc).__name__}
            self.stop_event.wait(5)

    def settings(self):
        with closing(self.r.connect()) as db:
            return json.loads(db.execute('SELECT record FROM regional_settings WHERE id=1').fetchone()[0])

    def configure(self, *, auto_pairs, max_jobs_per_day=48):
        if type(auto_pairs) is not bool or type(max_jobs_per_day) is not int or not 1 <= max_jobs_per_day <= 100:
            raise ValueError('Expected explicit pair-generation setting and daily job cap (1–100)')
        config = {'auto_pairs':auto_pairs,'max_jobs_per_day':max_jobs_per_day}
        with self.r.transaction() as db:
            db.execute('UPDATE regional_settings SET record=? WHERE id=1',(canonical(config),))
        return config

    def _watch(self, db, watch_id):
        row = db.execute('SELECT * FROM regional_watches WHERE id=?',(key(watch_id),)).fetchone()
        if not row:
            raise FileNotFoundError('Unknown regional watch')
        return {**dict(row), **json.loads(row['record']), 'enabled':bool(row['enabled'])}

    def create(self, *, source_id, access_evidence, manifest_path=None, feed_key=None, interval_seconds=900, auto_ingest=False):
        if source_id not in self.sources:
            raise ValueError('Choose a research catalogue source')
        if type(interval_seconds) is not int or not 300 <= interval_seconds <= 86400 or type(auto_ingest) is not bool:
            raise ValueError('Expected polling cadence 300–86400 seconds and explicit intake policy')
        if not manifest_path and not feed_key or auto_ingest and not manifest_path:
            raise ValueError('A feed or manifest is required; automatic intake needs an attributed manifest')
        if manifest_path is not None:
            workspace_path(self.root, manifest_path)
        if feed_key is not None:
            approved_feed(key(feed_key), source_id)
            if interval_seconds < 900:
                raise ValueError('Remote feed polling must be at least 15 minutes apart')
        record = dict(access_evidence=text(access_evidence,'access evidence',2000),manifest_path=manifest_path,feed_key=feed_key,
                      interval_seconds=interval_seconds,auto_ingest=auto_ingest)
        with self.r.transaction() as db:
            for old in db.execute('SELECT * FROM regional_watches WHERE source_id=?',(source_id,)):
                prev = json.loads(old['record'])
                if prev['manifest_path']==manifest_path and prev['feed_key']==feed_key:
                    raise FileExistsError('Regional watch already registered')
            ident = uuid4().hex
            db.execute('INSERT INTO regional_watches(id,source_id,record) VALUES (?,?,?)',(ident,source_id,canonical(record)))
            return self._watch(db,ident)

    def watches(self):
        with closing(self.r.connect()) as db:
            return [self._watch(db,r[0]) for r in db.execute('SELECT id FROM regional_watches ORDER BY id LIMIT 1000')]

    def enable(self, ident, *, enabled):
        if type(enabled) is not bool:
            raise ValueError('enabled must be boolean')
        with self.r.transaction() as db:
            self._watch(db,ident)
            db.execute('UPDATE regional_watches SET enabled=?,next_due=0,consecutive_failures=0,empty_polls=0 WHERE id=?',(int(enabled),ident))
            return self._watch(db,ident)

    def _eligible(self, db, episode, seg):
        self.r._nominee(db, seg['speaker'])
        self.r._grant(db, seg['grant_id'], seg['speaker'], episode)
        if not db.execute('SELECT 1 FROM certifications WHERE speaker=? AND dialect=? AND withdrawn IS NULL',
                          (seg['speaker'],seg['dialect'])).fetchone():
            raise PermissionError('Speaker dialect must be reviewed before intake')

    def poll(self, ident):
        with self.lock:
            with self.r.transaction() as db:
                w = self._watch(db,ident)
                if not w['enabled']:
                    raise PermissionError('Watch is disabled')
                if w['next_due'] > time.time():
                    return {'status':'not-due','next_due':w['next_due']}
                host = None
                binding = None
                if w['feed_key']:
                    try:
                        binding=approved_feed_binding(w['feed_key'],w['source_id'])
                        host='www.googleapis.com' if binding[2]=='youtube-data-api' else urlsplit(binding[0]).hostname
                    except (OSError, ValueError, TypeError, KeyError, AttributeError):
                        pass  # Existing fetch path records the actual grant/config failure.
                due = provider_backoff.blocked_until(db, host, time.time()) if host else None
                if due is not None:
                    db.execute('UPDATE regional_watches SET next_due=? WHERE id=?',(due,ident))
                    return {'status':'provider-backoff','next_due':due}
                db.execute('UPDATE regional_watches SET next_due=? WHERE id=?',(time.time()+w['interval_seconds'],ident))
            try:
                if w['feed_key'] and self.fetch is fetch_feed:
                    discovered,skipped=self.fetch(w['feed_key'],w['source_id'],api_cache=self.api_cache,expected=binding)
                else:
                    discovered,skipped=self.fetch(w['feed_key'],w['source_id']) if w['feed_key'] else ([],0)
                api_rows=[]
                api_added=0
                if binding and binding[2]=='youtube-data-api':
                    api_rows,discovered=discovered,[]
                manifests = read_manifest(self.root,w['manifest_path'],w['source_id']) if w['manifest_path'] else []
                added = ready = blocked = new_segments = 0
                with self.r.transaction() as db:
                    if not self._watch(db,ident)['enabled']:
                        return {'status':'disabled'}
                    if binding and binding[2]=='youtube-data-api':
                        if approved_feed_binding(w['feed_key'],w['source_id'])!=binding:
                            raise PermissionError('Approved API provider changed')
                        api_added=self.api_cache.store(ident,w['source_id'],api_rows,time.time())
                    from .street_interview_worklist import channels, remember
                    known=channels(self.sources)
                    for index,episode in enumerate([*discovered,*manifests]):
                        url=public_url(episode['url']); ep=source_key(w['source_id'],url)
                        added+=db.execute('INSERT OR IGNORE INTO regional_episodes VALUES (?,?,?,?,?)',
                                          (ep,w['source_id'],url,date(episode['published']),now())).rowcount
                        if index<len(discovered) and w['feed_key']:
                            remember(db,w['source_id'],ident,episode,ep,known,now())
                        for seg in episode.get('segments',[]) if w['auto_ingest'] else []:
                            fingerprint=digest(seg); plan='regional-'+digest([ep,seg['id']])
                            prior=db.execute('SELECT * FROM regional_plans WHERE id=?',(plan,)).fetchone()
                            # First queued version is immutable. Corrected or deleted
                            # inputs are never silently replayed under a new recipe.
                            if prior and (prior['job_id'] or prior['state']=='submitting'):
                                continue
                            state='ready'; error=None
                            try:
                                self._eligible(db,ep,seg)
                            except (PermissionError,FileNotFoundError,ValueError) as exc:
                                state='blocked'; error=type(exc).__name__
                            if state == 'ready' and (not prior or prior['state'] != 'ready' or prior['fingerprint'] != fingerprint):
                                new_segments += 1
                            if state=='ready': ready+=1
                            else: blocked+=1
                            db.execute('''INSERT INTO regional_plans VALUES (?,?,?,?,?,?,?,?,?)
                                ON CONFLICT(id) DO UPDATE SET watch_id=excluded.watch_id,fingerprint=excluded.fingerprint,
                                state=excluded.state,error=excluded.error''',
                                (plan,ident,ep,seg['id'],fingerprint,state,error,None,now()))
                    if host:
                        provider_backoff.succeed(db, host, time.time())
                    current = self._watch(db,ident)
                    empty = 0 if added or api_added or new_segments else min(current['empty_polls']+1, 12)
                    # Manifests may acquire rights or corrections at any time;
                    # never slow their configured processing cadence.
                    delay = productive_delay(w['interval_seconds'], empty) if not w['manifest_path'] else w['interval_seconds']
                    db.execute('''UPDATE regional_watches SET last_scan=?,last_result=?,consecutive_failures=0,next_due=?,
                        successful_polls=successful_polls+1,empty_polls=?,episodes_found=episodes_found+?,segments_found=segments_found+?
                        WHERE id=?''',(now(),'ok',time.time()+delay,empty,added,new_segments,ident))
                return {'status':'ok','episodes_added':added,'ready':ready,'blocked':blocked,'feed_entries_skipped':skipped,'new_ready_segments':new_segments,'next_poll_seconds':delay,
                        **({'api_metadata_added':api_added} if binding and binding[2]=='youtube-data-api' else {})}
            except Exception as exc:
                with self.r.transaction() as db:
                    current = self._watch(db,ident)
                    if not current['enabled']:
                        return {'status':'disabled'}
                    failures = min(current['consecutive_failures']+1, 8)
                    delay = poll_delay(w['interval_seconds'], failures)
                    reason = exc.code if isinstance(exc, FeedFailure) else type(exc).__name__
                    if host and isinstance(exc, FeedFailure):
                        due = provider_backoff.fail(db,host,reason,exc.retry_after_seconds,time.time())
                        if due is not None:
                            delay = max(delay, due-time.time())
                    db.execute('UPDATE regional_watches SET last_scan=?,last_result=?,consecutive_failures=?,next_due=? WHERE id=?',
                               (now(),'error:'+reason,failures,time.time()+delay,ident))
                return {'status':'error','reason':reason,'retry_in_seconds':delay}

    def episodes(self, *, source_id=None, after=0, limit=100):
        return self._page('regional_episodes','source_id',source_id,after,limit)

    def street_interviews(self, *, limit=50):
        from . import street_interview_worklist as work
        from . import youtube_collection as collection
        existing=set()
        state=self.s.state
        spool=state/'youtube-collection'
        if spool.is_symlink() or spool.is_junction():
            raise ValueError('Invalid YouTube collection spool')
        if spool.exists():
            existing.update(p.name for p in spool.iterdir()
                            if collection.audio.VIDEO.fullmatch(p.name))
        config=os.environ.get(collection.ENV)
        if config:
            # An invalid approved inventory must not be interpreted as empty.
            _,approved,_=collection.load(config,state)
            existing.update(r['video_id'] for r in approved)
        with closing(self.r.connect()) as db:
            rows=[dict(r) for r in db.execute("""SELECT e.source_id,e.url,e.published,
                    t.video_id,t.channel_id,t.title,t.observed_utc
                    FROM regional_youtube_titles t
                    JOIN regional_episodes e ON e.id=t.episode_id
                    JOIN regional_watches w ON w.id=t.watch_id
                    WHERE w.enabled=1 AND w.source_id=e.source_id
                    ORDER BY e.published DESC,t.video_id,t.episode_id LIMIT ?""",
                    (work.MAX_CANDIDATES+1,))]
        truncated=len(rows)>work.MAX_CANDIDATES
        known=work.channels(self.sources)
        rows=[r for r in rows[:work.MAX_CANDIDATES] if r['channel_id'] in known.get(r['source_id'],set())]
        from . import youtube_catalogue as archive
        # Rank the bounded historical inventory before taking the result
        # limit. Otherwise deep, underrepresented locations can starve behind
        # thousands of low-priority newer catalogue positions.
        historical=archive.rows(self,archive.MAX_STORED+1)
        truncated=truncated or len(historical)>archive.MAX_STORED
        rows+=historical[:archive.MAX_STORED]
        gaps,pin,status=work.coverage_policy(self.root,state=state)
        result=work.rank(rows,gaps,existing=existing,limit=limit,coverage_pin=pin,
                         coverage_status=status)
        result['coverage_source']=('explicit-snapshot' if os.environ.get('GOBSHITE_YOUTUBE_PRIORITY')
                                   else 'collection-feedback') if pin else None
        result['candidate_scan_truncated']=truncated
        return result

    def plans(self, *, watch_id=None, after=0, limit=100):
        out=self._page('regional_plans','watch_id',watch_id,after,limit)
        for row in out['rows']:
            if row['job_id']:
                row['job_status']=self.s.get(row['job_id'])['status']
        return out

    def _page(self, table, field, value, after, limit):
        if type(after) is not int or not 0<=after<2**63 or type(limit) is not int or not 1<=limit<=100:
            raise ValueError('Invalid pagination')
        with closing(self.r.connect()) as db:
            rows=db.execute(f'SELECT rowid,* FROM {table} WHERE rowid>? AND (? IS NULL OR {field}=?) ORDER BY rowid LIMIT ?',
                            (after,value,value,limit+1)).fetchall()
            return {'rows':[dict(r) for r in rows[:limit]],'next_after':rows[limit-1]['rowid'] if len(rows)>limit else None}

    def api_metadata(self, *, limit=100):
        if type(limit) is not int or not 1<=limit<=100:
            raise ValueError('Invalid metadata limit')
        allowed={}
        for w in self.watches():
            if not w['enabled'] or not w.get('feed_key'): continue
            try:
                url,_,provider=approved_feed_binding(w['feed_key'],w['source_id'])
                if provider=='youtube-data-api': allowed[w['id']]=(w['source_id'],urlsplit(url).query[11:])
            except (OSError,ValueError,TypeError,KeyError,AttributeError):
                continue
        result=self.api_cache.rows(allowed,time.time(),limit)
        from .youtube_data_api import key
        try:
            key();configured=True
        except FeedFailure:
            configured=False
        return {**result,'enabled_sources':len(allowed),'credential_configured':configured}

    def status(self):
        api=self.api_metadata(limit=1)
        with closing(self.r.connect()) as db:
            return {'last_cycle':self.last_cycle,'settings':self.settings(),'youtube_api_metadata_count':api['count'],'youtube_api_enabled_sources':api['enabled_sources'],'youtube_api_credential_configured':api['credential_configured'],'youtube_api_quota_reserved_units':api['quota_reserved_units'],'youtube_api_daily_cap':api['quota_daily_cap'],'provider_backoff':provider_backoff.status(db),'watch_count':db.execute('SELECT count(*) FROM regional_watches').fetchone()[0],
                    'enabled_watches':db.execute('SELECT count(*) FROM regional_watches WHERE enabled=1').fetchone()[0],
                    'episodes':db.execute('SELECT count(*) FROM regional_episodes').fetchone()[0],
                    'plans':dict(db.execute('SELECT state,count(*) FROM regional_plans GROUP BY state').fetchall()),
                    'pair_jobs':db.execute('SELECT count(*) FROM regional_pair_jobs').fetchone()[0],
                    'archive_metadata_rows':db.execute('SELECT count(*) FROM regional_archive_titles').fetchone()[0],
                    'archive_scan_counts':dict(db.execute('SELECT result,count(*) FROM regional_archive_scans GROUP BY result').fetchall()),
                    'archive_cursor_counts':dict(db.execute('SELECT next_start,count(*) FROM regional_archive_cursor GROUP BY next_start').fetchall()),
                    'archive_completed_cycles':db.execute('SELECT coalesce(sum(completed_cycles),0) FROM regional_archive_traversal').fetchone()[0],
                    'archive_deepest_requested_position':db.execute('SELECT coalesce(max(last_end),0) FROM regional_archive_traversal').fetchone()[0],
                    'archive_capacity_coverage_counts':dict(db.execute('SELECT coverage_status,count(*) FROM regional_archive_capacity_policy GROUP BY coverage_status').fetchall()),
                    'archive_yield_watch_count':db.execute('SELECT count(*) FROM regional_archive_yield').fetchone()[0],
                    'archive_yield_last_new_located':db.execute('SELECT coalesce(sum(last_new_located),0) FROM regional_archive_yield').fetchone()[0],
                    'archive_selection_feedback_counts':dict(db.execute('SELECT feedback_status,count(*) FROM regional_archive_selection GROUP BY feedback_status').fetchall())}

    def tick(self):
        if time.monotonic()>=self.next_api_purge:
            self.next_api_purge=time.monotonic()+60
            self.api_metadata(limit=1)
        with self.lock:
            # Drain a bounded batch fairly, without starving job scheduling.
            with closing(self.r.connect()) as db:
                due=db.execute('SELECT id FROM regional_watches WHERE enabled=1 AND next_due<=? ORDER BY next_due,id LIMIT 4',(time.time(),)).fetchall()
            for row in due:
                if self.stop_event.is_set():
                    break
                self.poll(row[0])
            if not self.stop_event.is_set():
                result=self.schedule()
            else:
                return {'status':'stopping'}
        # Ordinary RSS and job scheduling have priority; release the lock
        # during the bounded metadata subprocess.
        if result.get('status')=='idle' and time.monotonic()>=self.next_archive_check:
            self.next_archive_check=time.monotonic()+60
            from .youtube_catalogue import tick as archive_tick
            return archive_tick(self)
        return result

    def schedule(self):
        # Never build a backlog ahead of interactive requests. Ordinary jobs
        # and source work use the same serialized worker/lease.
        with self.lock,self.s.changed:
            if self.s.stopping or self.stop_event.is_set():
                return {'status':'stopping'}
            if any(self.s.health()['jobs'].get(s,0) for s in ('queued','running')):
                return {'status':'busy'}
            cfg=self.settings(); day=now()[:10]
            with closing(self.r.connect()) as db:
                # Recover the enqueue/receipt gap using the frozen idempotency key.
                row=db.execute('''SELECT p.* FROM regional_plans p JOIN regional_watches w ON p.watch_id=w.id
                    WHERE p.job_id IS NULL AND p.state='submitting' AND w.enabled=1 ORDER BY p.created LIMIT 1''').fetchone()
                if not row:
                    # Use actual daemon journal timestamps, not discovery time.
                    with closing(self.s.connect()) as jobs:
                        used=jobs.execute("SELECT count(*) FROM jobs WHERE (idem LIKE 'regional-ingest:%' OR idem LIKE 'regional-pair:%') AND created>=?",(day,)).fetchone()[0]
                    if used>=cfg['max_jobs_per_day']:
                        return {'status':'daily-cap'}
                    row=db.execute('''SELECT p.* FROM regional_plans p JOIN regional_watches w ON p.watch_id=w.id
                        WHERE p.state='ready' AND p.job_id IS NULL AND w.enabled=1 ORDER BY p.created,p.id LIMIT 1''').fetchone()
            if row:
                with self.r.transaction() as db:
                    db.execute("UPDATE regional_plans SET state='submitting' WHERE id=?",(row['id'],))
                params={'plan_id':row['id'],'fingerprint':row['fingerprint']}
                job=self.s.enqueue('regional-ingest',params,'regional-ingest:'+digest([row['id'],row['fingerprint']]))
                with self.r.transaction() as db:
                    db.execute("UPDATE regional_plans SET job_id=?,state='submitted' WHERE id=?",(job['id'],row['id']))
                return {'status':'submitted','job_id':job['id']}
            if cfg['auto_pairs']:
                # Skip already attempted revisions, including failed jobs; never
                # retry an interrupted generation without a new reviewed revision.
                after=0
                for _ in range(10):
                    batch=self.s.pair_proposals.queue(after=after,limit=100)
                    with closing(self.r.connect()) as db:
                        candidate=next((p for p in batch['samples'] if not db.execute('SELECT 1 FROM regional_pair_jobs WHERE sample_id=? AND revision=?',(p['id'],p['revision'])).fetchone()),None)
                    if candidate:
                        ref={k:candidate[k] for k in ('id','revision')}
                        job=self.s.enqueue('geezer-propose-pairs',{'samples':[ref]},'regional-pair:'+digest(ref))
                        with self.r.transaction() as db:
                            db.execute('INSERT OR IGNORE INTO regional_pair_jobs VALUES (?,?,?,?)',(ref['id'],ref['revision'],job['id'],now()))
                        return {'status':'submitted-pair','job_id':job['id']}
                    after=batch['next_after']
                    if after is None: break
            return {'status':'idle'}

    def process(self, values):
        params=job_params(values)
        with closing(self.r.connect()) as db:
            p=db.execute('SELECT * FROM regional_plans WHERE id=?',(params['plan_id'],)).fetchone()
            if not p or p['fingerprint']!=params['fingerprint'] or p['state'] not in ('submitted','submitting'):
                raise PermissionError('Expected a scheduled immutable regional plan')
            w=self._watch(db,p['watch_id'])
            if not w['enabled'] or not w['auto_ingest']:
                raise PermissionError('Regional intake disabled')
        episodes=read_manifest(self.root,w['manifest_path'],w['source_id'])
        ep=next((e for e in episodes if e['id']==p['episode_id']),None)
        seg=next((x for x in ep['segments'] if x['id']==p['segment_id']),None) if ep else None
        if seg is None or digest(seg)!=p['fingerprint']:
            raise ValueError('Manifest segment changed since scheduling')
        with closing(self.r.connect()) as db:
            self._eligible(db,ep['id'],seg)
        context='Regional source '+w['source_id']+'; '+ep['url']+'; '+seg['context']+'; attribution: '+seg['attribution_evidence']
        context=text(context,'source context',2048)
        fields={k:seg[k] for k in ('speaker','dialect','grant_id','era','register','material_kind')}
        fields.update(source_key=ep['id'],segment_id=seg['id'],context=context,year=seg.get('year'))
        evidence=None
        if 'transcript' in seg:
            transcript=seg['transcript']
        else:
            from .geezer_transcribe import crop
            from .stemlab_audio import analyse,timing_evidence
            a=seg['audio']; source=workspace_path(self.root,a['path']); model=workspace_path(self.root,a['asr_model'])
            if not source.is_file() or source.stat().st_size>MAX_BYTES or file_hash(source)!=a['sha256']:
                raise ValueError('Approved regional audio digest or size mismatch')
            verify_wav(source)
            self.s._release_model()
            with tempfile.TemporaryDirectory(prefix='regional-asr-',dir=self.r.path.parent) as folder:
                target=Path(folder)/'segment.wav'; rate,first,last=crop(source,target,a['start_ms'],a['end_ms'])
                report,release=analyse(target,model,a.get('device','cpu'),vad_mode=a.get('vad_mode','speech'))
                transcript,evidence=timing_evidence(report,release,rate=rate,start_frame=first,end_frame=last,audio_sha256=file_hash(target))
                evidence['source_asset_sha256']=a['sha256']
            if file_hash(source)!=a['sha256']:
                raise ValueError('Audio changed during analysis')
        # Recheck current permission, manifest and watch after potentially long inference.
        current=read_manifest(self.root,w['manifest_path'],w['source_id'])
        if not any(e['id']==ep['id'] and any(digest(x)==p['fingerprint'] for x in e['segments']) for e in current):
            raise ValueError('Regional segment withdrawn or changed during processing')
        with closing(self.r.connect()) as db:
            if not self._watch(db,w['id'])['enabled']:
                raise PermissionError('Regional intake disabled during processing')
        result=self.r.ingest(transcript=transcript,audio_analysis=evidence,**fields)
        response={'plan_id':p['id'],'sample_id':result['id'],'status':result['status']}
        if evidence is not None and 'clip_grant_id' in a:
            # Reference audio is explicitly opted in, never an implied right of
            # training the text. The already-ingested sample remains reviewable
            # if storage or the independent permission check fails.
            try:
                response.update(self.s.clips.auto(source,a['clip_grant_id'],result['id'],evidence,seg['dialect']))
            except (OSError,ValueError,RuntimeError) as exc:
                response.update(clip_status='blocked',clip_reason=type(exc).__name__)
        return response
