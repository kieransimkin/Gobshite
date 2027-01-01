"""Bounded metadata-only catalogue discovery for explicitly approved watches."""
from contextlib import closing
from pathlib import Path
import shutil
import sys
import tempfile
import time
from urllib.parse import urlsplit

from . import street_interview_worklist as work
from . import youtube_audio as audio

MAX_ENTRIES=500
OVERLAP=50
MAX_POSITION=5000
MAX_PER_WATCH=2000
MAX_STORED=10000
MAX_WATCHES=1000
INTERVAL=86400
MIN_INTERVAL=900
BUDGET=8*1024**2


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS regional_archive_scans (
        watch_id TEXT PRIMARY KEY REFERENCES regional_watches(id),
        last_attempt REAL NOT NULL, next_due REAL NOT NULL,
        result TEXT NOT NULL, scanned INTEGER NOT NULL DEFAULT 0,
        retained INTEGER NOT NULL DEFAULT 0)''')
    db.execute('''CREATE TABLE IF NOT EXISTS regional_archive_titles (
        watch_id TEXT NOT NULL REFERENCES regional_watches(id),
        video_id TEXT NOT NULL, channel_id TEXT NOT NULL, title TEXT NOT NULL,
        position INTEGER NOT NULL, observed_utc TEXT NOT NULL,
        PRIMARY KEY(watch_id,video_id))''')
    columns={row[1] for row in db.execute('PRAGMA table_info(regional_archive_scans)')}
    for name,definition in (('cursor_channel','TEXT'),('next_start','INTEGER NOT NULL DEFAULT 1'),
                            ('last_start','INTEGER'),('last_end','INTEGER'),
                            ('completed_cycles','INTEGER NOT NULL DEFAULT 0')):
        if name not in columns:
            db.execute(f'ALTER TABLE regional_archive_scans ADD COLUMN {name} {definition}')


def window(start):
    if type(start) is not int or not 1<=start<=MAX_POSITION:
        raise ValueError('Invalid catalogue window')
    return start,min(MAX_POSITION,start+MAX_ENTRIES-1)


def advance(start,scanned):
    _,end=window(start)
    if type(scanned) is not int or not 0<=scanned<=end-start+1:
        raise ValueError('Invalid catalogue scan count')
    if scanned<end-start+1 or end==MAX_POSITION:
        return 1,1
    return end-OVERLAP+1,0


def binding(watch, sources):
    """Require current explicit archive access on the same approved feed."""
    from .regional_pipeline import approved_feed_record
    known=work.channels(sources).get(watch['source_id'],set())
    if not watch['enabled'] or not watch.get('feed_key') or not known:
        return None
    try:
        url, archive = approved_feed_record(watch['feed_key'], watch['source_id'])
        u=urlsplit(url)
        channel=u.query[11:]
        if (archive is not True or u.netloc!='www.youtube.com'
                or u.path!='/feeds/videos.xml' or not u.query.startswith('channel_id=')
                or not audio.CHANNEL.fullmatch(channel)
                or channel not in known):
            return None
        return channel
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return None


def command(executable, channel, start=1):
    start,end=window(start)
    if not audio.CHANNEL.fullmatch(channel):
        raise ValueError('Require exact channel ID')
    return [executable,'--ignore-config','--no-plugin-dirs','--no-remote-components',
            '--no-cookies','--no-cookies-from-browser','--no-netrc','--no-cache-dir',
            '--no-mark-watched','--no-write-comments','--no-progress','--proxy','',
            '--socket-timeout','15','--retries','1','--extractor-retries','1',
            '--flat-playlist','--skip-download','--simulate','--playlist-items',f'{start}:{end}',
            '--dump-single-json','--','https://www.youtube.com/channel/'+channel+'/videos']


def parse(doc, channel, start=1):
    """Channel-tab membership is a lead, not proof of each video's ownership."""
    start,end=window(start)
    if (not isinstance(doc,dict) or doc.get('_type')!='playlist'
            or doc.get('channel_id')!=channel or doc.get('id')!=channel
            or not isinstance(doc.get('entries'),list) or len(doc['entries'])>end-start+1):
        raise ValueError('Unbound or oversized channel catalogue')
    result={}
    previous=start-1
    for ordinal,row in enumerate(doc['entries'],start):
        if not isinstance(row,dict):
            continue
        position=row.get('playlist_index')
        # For later windows require an explicit upstream index. A changed
        # extractor must not silently relabel the first page as older data.
        if position is None and start==1:
            position=ordinal
        if type(position) is not int or not previous<position<=end:
            raise ValueError('Catalogue position outside requested window')
        previous=position
        video=row.get('id')
        name=work.title(row.get('title'))
        if (row.get('_type')!='url' or row.get('ie_key')!='Youtube'
                or not isinstance(video,str) or not audio.VIDEO.fullmatch(video)
                or row.get('url')!='https://www.youtube.com/watch?v='+video
                or row.get('channel_id') not in (None,channel)
                or row.get('availability') not in (None,'public')
                or row.get('live_status') not in (None,'not_live')
                or name is None or name.casefold() in ('[private video]','[deleted video]','private video','deleted video')):
            continue
        result.setdefault(video,(video,channel,name,position))
    return len(doc['entries']),list(result.values())


def scan(channel,state,guard,*,start=1,runner=audio.run,resolve_tool=audio.tool):
    """Only flat metadata, temporary bounded JSON; no media or per-video calls."""
    guard()
    if shutil.disk_usage(state).free<2*BUDGET:
        raise OSError('Insufficient catalogue scratch space')
    with tempfile.TemporaryDirectory(prefix='youtube-catalogue-',dir=state) as name:
        scratch=Path(name).resolve()
        target=scratch/'catalogue.json'
        runner(command(resolve_tool('yt-dlp'),channel,start),scratch,guard=guard,budget=BUDGET,
               stdout=target,timeout=120)
        if {p.name for p in scratch.iterdir()}!={target.name}:
            raise ValueError('Unexpected catalogue artifacts')
        result=parse(audio.load_json(target,BUDGET),channel,start)
        guard()
        return result


def reserve(pipeline):
    """One durable reservation globally per 15 minutes, one per watch per day."""
    with pipeline.r.transaction() as db:
        stamp=time.time()
        latest=db.execute('SELECT max(last_attempt) FROM regional_archive_scans').fetchone()[0]
        if latest is not None and stamp<latest+MIN_INTERVAL:
            return None
        watches=db.execute('''SELECT w.id FROM regional_watches w
            LEFT JOIN regional_archive_scans a ON a.watch_id=w.id
            WHERE w.enabled=1 AND (a.next_due IS NULL OR a.next_due<=?)
            ORDER BY coalesce(a.last_attempt,0),w.id LIMIT ?''',(stamp,MAX_WATCHES)).fetchall()
        for row in watches:
            watch=pipeline._watch(db,row[0])
            channel=binding(watch,pipeline.sources)
            if channel is None:
                continue
            prior=db.execute('SELECT cursor_channel,next_start FROM regional_archive_scans WHERE watch_id=?',
                             (row[0],)).fetchone()
            start=prior[1] if prior and prior[0]==channel else 1
            window(start)
            db.execute('''INSERT INTO regional_archive_scans(watch_id,last_attempt,next_due,result,cursor_channel,next_start)
                VALUES(?,?,?,'running',?,?) ON CONFLICT(watch_id) DO UPDATE SET
                last_attempt=excluded.last_attempt,next_due=excluded.next_due,result='running',
                completed_cycles=CASE WHEN cursor_channel=excluded.cursor_channel THEN completed_cycles ELSE 0 END,
                last_start=CASE WHEN cursor_channel=excluded.cursor_channel THEN last_start ELSE NULL END,
                last_end=CASE WHEN cursor_channel=excluded.cursor_channel THEN last_end ELSE NULL END,
                last_start=CASE WHEN cursor_channel=excluded.cursor_channel THEN last_start ELSE NULL END,
                last_end=CASE WHEN cursor_channel=excluded.cursor_channel THEN last_end ELSE NULL END,
                cursor_channel=excluded.cursor_channel,next_start=excluded.next_start ''',
                (row[0],stamp,stamp+INTERVAL,channel,start))
            return row[0],channel,stamp,start
    return None


def tick(pipeline,*,collect=scan):
    if pipeline.stop_event.is_set() or pipeline.s.stopping:
        return {'status':'stopping'}
    reservation=reserve(pipeline)
    if reservation is None:
        return {'status':'idle'}
    ident,channel,attempt,start=reservation
    _,end=window(start)
    started=time.monotonic()
    last=started
    def guard():
        nonlocal last
        if pipeline.stop_event.is_set() or pipeline.s.stopping:
            raise InterruptedError('Catalogue discovery stopping')
        with closing(pipeline.r.connect()) as db:
            if binding(pipeline._watch(db,ident),pipeline.sources)!=channel:
                raise PermissionError('Catalogue permission changed')
        current=time.monotonic()
        if current-last>=10:
            print(f'gobshite: catalogue metadata scan elapsed {current-started:.0f}s',file=sys.stderr,flush=True)
            last=current
    print(f'gobshite: scanning approved YouTube catalogue positions {start}–{end}',file=sys.stderr,flush=True)
    try:
        scanned,rows=collect(channel,pipeline.s.state,guard,start=start)
        next_start,cycle=advance(start,scanned)
        if (len(rows)>scanned or len({r[0] for r in rows})!=len(rows)
                or any(r[1]!=channel or type(r[3]) is not int or not start<=r[3]<=end for r in rows)):
            raise ValueError('Catalogue result differs from reserved window')
        guard()
        from .geezers import now
        with pipeline.r.transaction() as db:
            if (pipeline.stop_event.is_set() or pipeline.s.stopping
                    or binding(pipeline._watch(db,ident),pipeline.sources)!=channel):
                raise PermissionError('Catalogue permission changed')
            current=db.execute('SELECT last_attempt,cursor_channel,next_start,result FROM regional_archive_scans WHERE watch_id=?',
                               (ident,)).fetchone()
            if tuple(current)!=(attempt,channel,start,'running'):
                raise PermissionError('Catalogue reservation changed')
            if len(rows)>min(MAX_PER_WATCH,MAX_STORED):
                raise ValueError('Catalogue metadata storage cap reached')
            db.execute('DELETE FROM regional_archive_titles WHERE watch_id=? AND channel_id<>?',(ident,channel))
            observed=now()
            db.executemany('''INSERT INTO regional_archive_titles VALUES(?,?,?,?,?,?)
                ON CONFLICT(watch_id,video_id) DO UPDATE SET channel_id=excluded.channel_id,
                title=excluded.title,position=excluded.position,observed_utc=excluded.observed_utc''',
                           [(ident,*r,observed) for r in rows])
            # Keep a rolling bounded history rather than replacing every page.
            # Evict the oldest observations deterministically, never corpus audio.
            count=db.execute('SELECT count(*) FROM regional_archive_titles WHERE watch_id=?',(ident,)).fetchone()[0]
            evicted=db.execute('''DELETE FROM regional_archive_titles WHERE rowid IN (
                SELECT rowid FROM regional_archive_titles WHERE watch_id=?
                ORDER BY observed_utc,video_id LIMIT ?)''',(ident,max(0,count-MAX_PER_WATCH))).rowcount
            total=db.execute('SELECT count(*) FROM regional_archive_titles').fetchone()[0]
            evicted+=db.execute('''DELETE FROM regional_archive_titles WHERE rowid IN (
                SELECT rowid FROM regional_archive_titles
                ORDER BY observed_utc,watch_id,video_id LIMIT ?)''',(max(0,total-MAX_STORED),)).rowcount
            # Global eviction can affect other watches: keep their counts current.
            db.execute('''UPDATE regional_archive_scans SET retained=(SELECT count(*)
                FROM regional_archive_titles t WHERE t.watch_id=regional_archive_scans.watch_id)''')
            retained=db.execute('SELECT retained FROM regional_archive_scans WHERE watch_id=?',(ident,)).fetchone()[0]
            db.execute('''UPDATE regional_archive_scans SET result=?,scanned=?,retained=?,last_start=?,last_end=?,
                next_start=?,completed_cycles=completed_cycles+? WHERE watch_id=? AND last_attempt=?''',
                       ('ok',scanned,retained,start,end,next_start,cycle,ident,attempt))
        print(f'gobshite: catalogue scan accepted {len(rows)}/{scanned} entries; next start {next_start}',file=sys.stderr,flush=True)
        return {'status':'archive-scanned','scanned':scanned,'retained':retained,
                'accepted':len(rows),'evicted':evicted,'window':[start,end],
                'next_start':next_start,'cycle_reset':bool(cycle)}
    except Exception as exc:
        with pipeline.r.transaction() as db:
            db.execute('UPDATE regional_archive_scans SET result=? WHERE watch_id=? AND last_attempt=?',
                       ('error:'+type(exc).__name__,ident,attempt))
        return {'status':'archive-error','reason':type(exc).__name__}


def rows(pipeline, limit):
    """Fairly interleave stored channel positions; never fabricate publication dates."""
    with closing(pipeline.r.connect()) as db:
        ids=db.execute('''SELECT a.watch_id FROM regional_archive_scans a
            JOIN regional_watches w ON w.id=a.watch_id WHERE w.enabled=1
            ORDER BY a.watch_id LIMIT ?''',(MAX_WATCHES,)).fetchall()
        approved={}
        for row in ids:
            channel=binding(pipeline._watch(db,row[0]),pipeline.sources)
            if channel:
                approved[row[0]]=channel
        if not approved:
            return []
        # Bind both the watch and channel, so stale metadata from a changed
        # host approval cannot crowd out valid catalogue rows.
        conditions=','.join('(?,?)' for _ in approved)
        params=[value for pair in approved.items() for value in pair]
        result=db.execute(f'''WITH approved(watch_id,channel_id) AS (VALUES {conditions})
            , sampled AS (SELECT w.source_id,a.video_id,a.channel_id,a.title,
                a.position AS catalogue_position,a.observed_utc,a.watch_id,
                (a.position-1)/500 AS depth_band,
                row_number() OVER (PARTITION BY a.watch_id,(a.position-1)/500
                    ORDER BY a.position,a.video_id) AS sample_rank
            FROM regional_archive_titles a JOIN regional_watches w ON w.id=a.watch_id
            JOIN approved p ON p.watch_id=a.watch_id AND p.channel_id=a.channel_id
            WHERE w.enabled=1)
            SELECT source_id,video_id,channel_id,title,catalogue_position,observed_utc
            FROM sampled ORDER BY sample_rank,watch_id,depth_band,video_id LIMIT ?''',(*params,limit))
        return [{**dict(r),'url':'https://www.youtube.com/watch?v='+r['video_id'],
                 'published':None,'metadata_source':'channel-catalogue'} for r in result]
