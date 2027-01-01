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


def command(executable, channel):
    if not audio.CHANNEL.fullmatch(channel):
        raise ValueError('Require exact channel ID')
    return [executable,'--ignore-config','--no-plugin-dirs','--no-remote-components',
            '--no-cookies','--no-cookies-from-browser','--no-netrc','--no-cache-dir',
            '--no-mark-watched','--no-write-comments','--no-progress','--proxy','',
            '--socket-timeout','15','--retries','1','--extractor-retries','1',
            '--flat-playlist','--skip-download','--simulate','--playlist-items',f'1:{MAX_ENTRIES}',
            '--dump-single-json','--','https://www.youtube.com/channel/'+channel+'/videos']


def parse(doc, channel):
    """Channel-tab membership is a lead, not proof of each video's ownership."""
    if (not isinstance(doc,dict) or doc.get('_type')!='playlist'
            or doc.get('channel_id')!=channel or doc.get('id')!=channel
            or not isinstance(doc.get('entries'),list) or len(doc['entries'])>MAX_ENTRIES):
        raise ValueError('Unbound or oversized channel catalogue')
    result={}
    for position, row in enumerate(doc['entries'],1):
        if not isinstance(row,dict):
            continue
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


def scan(channel,state,guard,*,runner=audio.run,resolve_tool=audio.tool):
    """Only flat metadata, temporary bounded JSON; no media or per-video calls."""
    guard()
    if shutil.disk_usage(state).free<2*BUDGET:
        raise OSError('Insufficient catalogue scratch space')
    with tempfile.TemporaryDirectory(prefix='youtube-catalogue-',dir=state) as name:
        scratch=Path(name).resolve()
        target=scratch/'catalogue.json'
        runner(command(resolve_tool('yt-dlp'),channel),scratch,guard=guard,budget=BUDGET,
               stdout=target,timeout=120)
        if {p.name for p in scratch.iterdir()}!={target.name}:
            raise ValueError('Unexpected catalogue artifacts')
        result=parse(audio.load_json(target,BUDGET),channel)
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
            db.execute('''INSERT INTO regional_archive_scans(watch_id,last_attempt,next_due,result)
                VALUES(?,?,?,'running') ON CONFLICT(watch_id) DO UPDATE SET
                last_attempt=excluded.last_attempt,next_due=excluded.next_due,result='running' ''',
                (row[0],stamp,stamp+INTERVAL))
            return row[0],channel,stamp
    return None


def tick(pipeline,*,collect=scan):
    if pipeline.stop_event.is_set() or pipeline.s.stopping:
        return {'status':'stopping'}
    reservation=reserve(pipeline)
    if reservation is None:
        return {'status':'idle'}
    ident,channel,attempt=reservation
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
    print('gobshite: scanning approved historical YouTube metadata',file=sys.stderr,flush=True)
    try:
        scanned,rows=collect(channel,pipeline.s.state,guard)
        guard()
        from .geezers import now
        with pipeline.r.transaction() as db:
            if (pipeline.stop_event.is_set() or pipeline.s.stopping
                    or binding(pipeline._watch(db,ident),pipeline.sources)!=channel):
                raise PermissionError('Catalogue permission changed')
            total=db.execute('SELECT count(*) FROM regional_archive_titles WHERE watch_id<>?',(ident,)).fetchone()[0]
            if total+len(rows)>MAX_STORED:
                raise ValueError('Catalogue metadata storage cap reached')
            db.execute('DELETE FROM regional_archive_titles WHERE watch_id=?',(ident,))
            observed=now()
            db.executemany('INSERT INTO regional_archive_titles VALUES(?,?,?,?,?,?)',
                           [(ident,*r,observed) for r in rows])
            db.execute('UPDATE regional_archive_scans SET result=?,scanned=?,retained=? WHERE watch_id=? AND last_attempt=?',
                       ('ok',scanned,len(rows),ident,attempt))
        print(f'gobshite: catalogue scan retained {len(rows)}/{scanned} metadata leads',file=sys.stderr,flush=True)
        return {'status':'archive-scanned','scanned':scanned,'retained':len(rows)}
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
            SELECT w.source_id,a.video_id,a.channel_id,a.title,
                a.position AS catalogue_position,a.observed_utc
            FROM regional_archive_titles a JOIN regional_watches w ON w.id=a.watch_id
            JOIN approved p ON p.watch_id=a.watch_id AND p.channel_id=a.channel_id
            WHERE w.enabled=1
            ORDER BY a.position,a.watch_id,a.video_id LIMIT ?''',(*params,limit))
        return [{**dict(r),'url':'https://www.youtube.com/watch?v='+r['video_id'],
                 'published':None,'metadata_source':'channel-catalogue'} for r in result]
