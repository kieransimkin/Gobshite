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
from . import provider_backoff
from . import youtube_catalogue_capacity as capacity
from . import youtube_catalogue_yield as discovery_yield

MAX_ENTRIES=500
WINDOW_STRIDE=450
MAX_POSITION=5000
MAX_STORED=10000
MAX_WATCHES=1000
INTERVAL=86400
MIN_INTERVAL=900
BUDGET=8*1024**2


def ensure_schema(db):
    provider_backoff.ensure_schema(db)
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


    db.execute('''CREATE TABLE IF NOT EXISTS regional_archive_cursor (
        watch_id TEXT PRIMARY KEY REFERENCES regional_watches(id),
        channel_id TEXT NOT NULL, next_start INTEGER NOT NULL)''')


    db.execute('''CREATE TABLE IF NOT EXISTS regional_archive_traversal (
        watch_id TEXT PRIMARY KEY REFERENCES regional_watches(id),
        channel_id TEXT NOT NULL, last_start INTEGER NOT NULL,
        last_end INTEGER NOT NULL, completed_cycles INTEGER NOT NULL)''')


    db.execute('''CREATE TABLE IF NOT EXISTS regional_archive_capacity_policy (
        watch_id TEXT PRIMARY KEY REFERENCES regional_watches(id),
        attempted REAL NOT NULL, coverage_status TEXT NOT NULL,
        coverage_sha256 TEXT)''')


    db.execute('''CREATE TABLE IF NOT EXISTS regional_archive_yield (
        watch_id TEXT PRIMARY KEY REFERENCES regional_watches(id),
        channel_id TEXT NOT NULL, samples INTEGER NOT NULL,
        score_milli INTEGER NOT NULL, last_success REAL NOT NULL,
        last_new_located INTEGER NOT NULL)''')


    db.execute('''CREATE TABLE IF NOT EXISTS regional_archive_selection (
        watch_id TEXT PRIMARY KEY REFERENCES regional_watches(id),
        attempted REAL NOT NULL, channel_id TEXT NOT NULL,
        feedback_status TEXT NOT NULL, feedback_sha256 TEXT,
        applied_bonus INTEGER NOT NULL)''')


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


def window_end(start):
    if type(start) is not int or not 1<=start<=MAX_POSITION-MAX_ENTRIES+1:
        raise ValueError('Invalid catalogue window')
    if (start-1)%WINDOW_STRIDE:
        raise ValueError('Invalid catalogue stride')
    return start+MAX_ENTRIES-1


def command(executable, channel, start=1):
    if not audio.CHANNEL.fullmatch(channel):
        raise ValueError('Require exact channel ID')
    return [executable,'--ignore-config','--no-plugin-dirs','--no-remote-components',
            '--no-cookies','--no-cookies-from-browser','--no-netrc','--no-cache-dir',
            '--no-mark-watched','--no-write-comments','--no-progress','--proxy','',
            '--socket-timeout','15','--retries','1','--extractor-retries','1',
            '--flat-playlist','--skip-download','--simulate','--playlist-items',f'{start}:{window_end(start)}',
            '--dump-single-json','--','https://www.youtube.com/channel/'+channel+'/videos']


def parse(doc, channel, start=1):
    """Channel-tab membership is a lead, not proof of each video's ownership."""
    window_end(start)
    if (not isinstance(doc,dict) or doc.get('_type')!='playlist'
            or doc.get('channel_id')!=channel or doc.get('id')!=channel
            or not isinstance(doc.get('entries'),list) or len(doc['entries'])>MAX_ENTRIES):
        raise ValueError('Unbound or oversized channel catalogue')
    result={}
    previous=start-1
    for ordinal, row in enumerate(doc['entries'],start):
        if not isinstance(row,dict):
            continue
        position=row.get('playlist_index')
        if position is None and start==1:
            position=ordinal
        if type(position) is not int or not previous<position<=window_end(start):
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
        if provider_backoff.blocked_until(db, 'www.youtube.com', stamp) is not None:
            return None
        latest=db.execute('SELECT max(last_attempt) FROM regional_archive_scans').fetchone()[0]
        if latest is not None and stamp<latest+MIN_INTERVAL:
            return None
        watches=db.execute('''SELECT w.id,a.last_attempt,a.next_due,
                   y.channel_id,y.samples,y.score_milli,y.last_success
            FROM regional_watches w
            LEFT JOIN regional_archive_scans a ON a.watch_id=w.id
            LEFT JOIN regional_archive_yield y ON y.watch_id=w.id
            WHERE w.enabled=1 AND (a.next_due IS NULL OR a.next_due<=?)
            ORDER BY coalesce(a.last_attempt,0),w.id LIMIT ?''',(stamp,MAX_WATCHES)).fetchall()
        bonuses,pin,feedback_status=work.automatic_coverage(pipeline.s.state,pipeline.root,publishers=True)
        eligible=[]
        for row in watches:
            watch=pipeline._watch(db,row[0])
            channel=binding(watch,pipeline.sources)
            if channel is None:
                continue
            history=tuple(row[4:7]) if row[3]==channel else None
            rank=discovery_yield.priority(row[0],row[1],row[2],stamp,history,
                                          approved_bonus=bonuses.get(channel,0))
            eligible.append((rank,row[0],channel))
        if eligible:
            rank,ident,channel=min(eligible)
            db.execute('''INSERT INTO regional_archive_selection VALUES(?,?,?,?,?,?)
                ON CONFLICT(watch_id) DO UPDATE SET attempted=excluded.attempted,
                channel_id=excluded.channel_id,feedback_status=excluded.feedback_status,
                feedback_sha256=excluded.feedback_sha256,applied_bonus=excluded.applied_bonus''',
                (ident,stamp,channel,feedback_status,pin,bonuses.get(channel,0) if rank[0]==2 else 0))
            db.execute('''INSERT INTO regional_archive_scans(watch_id,last_attempt,next_due,result)
                VALUES(?,?,?,'running') ON CONFLICT(watch_id) DO UPDATE SET
                last_attempt=excluded.last_attempt,next_due=excluded.next_due,result='running' ''',
                (ident,stamp,stamp+INTERVAL))
            cursor=db.execute('SELECT channel_id,next_start FROM regional_archive_cursor WHERE watch_id=?',
                              (ident,)).fetchone()
            start=cursor[1] if cursor is not None and cursor[0]==channel else 1
            try:
                window_end(start)
            except ValueError:
                start=1
            return ident,channel,stamp,start
    return None


def tick(pipeline,*,collect=scan):
    if pipeline.stop_event.is_set() or pipeline.s.stopping:
        return {'status':'stopping'}
    reservation=reserve(pipeline)
    if reservation is None:
        return {'status':'idle'}
    ident,channel,attempt,start=reservation
    started=time.monotonic()
    last=started
    def guard():
        nonlocal last
        if pipeline.stop_event.is_set() or pipeline.s.stopping:
            raise InterruptedError('Catalogue discovery stopping')
        with closing(pipeline.r.connect()) as db:
            if binding(pipeline._watch(db,ident),pipeline.sources)!=channel:
                raise PermissionError('Catalogue permission changed')
            if provider_backoff.blocked_until(db,'www.youtube.com',time.time()) is not None:
                raise PermissionError('Provider cooldown active')
        current=time.monotonic()
        if current-last>=10:
            print(f'gobshite: catalogue metadata scan elapsed {current-started:.0f}s',file=sys.stderr,flush=True)
            last=current
    print('gobshite: scanning approved historical YouTube metadata',file=sys.stderr,flush=True)
    try:
        scanned,rows=collect(channel,pipeline.s.state,guard,start=start)
        guard()
        from .geezers import now
        with pipeline.r.transaction() as db:
            if (pipeline.stop_event.is_set() or pipeline.s.stopping
                    or binding(pipeline._watch(db,ident),pipeline.sources)!=channel):
                raise PermissionError('Catalogue permission changed')
            if (type(scanned) is not int or not 0<=scanned<=MAX_ENTRIES
                    or len(rows)>scanned):
                raise ValueError('Invalid catalogue scan size')
            next_start=start+WINDOW_STRIDE
            if scanned<MAX_ENTRIES or next_start+MAX_ENTRIES-1>MAX_POSITION:
                next_start=1
            # Preserve earlier observations, but do not mix old channel
            # metadata into a watch whose approved channel has changed.
            db.execute('DELETE FROM regional_archive_titles WHERE watch_id=? AND channel_id<>?',
                       (ident,channel))
            existing={(r[0],r[1]):tuple(r) for r in db.execute(
                'SELECT watch_id,video_id,channel_id,title FROM regional_archive_titles ORDER BY rowid')}
            # Measure new-to-inventory geographic leads before capacity
            # selection, across all watches of this exact channel. This is
            # a metadata proxy, not independently verified speech yield.
            known_ids={r[1] for r in existing.values() if r[2]==channel}
            located_ids={video for video,owner,title,position in rows
                         if owner==channel and video not in known_ids
                         and work.REGIONS.get(work.street.title_place(title)) is not None}
            previous=db.execute('SELECT channel_id,samples,score_milli FROM regional_archive_yield WHERE watch_id=?',
                                (ident,)).fetchone()
            history=tuple(previous[1:3]) if previous is not None and previous[0]==channel else None
            samples,score=discovery_yield.update(history,len(located_ids))
            candidates=dict(existing)
            for video,owner,title,position in rows:
                candidates[(ident,video)]=(ident,video,owner,title)
            approved={}
            gaps,pin,coverage_status={},None,'not-needed'
            if len(candidates)>MAX_STORED:
                watches=db.execute('SELECT id FROM regional_watches WHERE enabled=1 ORDER BY id LIMIT ?',
                                   (MAX_WATCHES+1,)).fetchall()
                if len(watches)>MAX_WATCHES:
                    raise ValueError('Too many watches for bounded capacity selection')
                for watch in watches:
                    bound=binding(pipeline._watch(db,watch[0]),pipeline.sources)
                    if bound:
                        approved[watch[0]]=bound
                if approved.get(ident)!=channel:
                    raise PermissionError('Catalogue permission changed')
                gaps,pin,coverage_status=work.coverage_policy(pipeline.root,state=pipeline.s.state)
                if coverage_status!='available' or not pin:
                    gaps,pin={},None
            retained_keys=capacity.select(list(candidates.values()),approved,MAX_STORED,
                                          lambda title:work.REGIONS.get(work.street.title_place(title)),
                                          shortfalls=gaps)
            evicted=existing.keys()-retained_keys
            skipped=sum((ident,video) not in retained_keys for video,_,_,_ in rows)
            db.executemany('DELETE FROM regional_archive_titles WHERE watch_id=? AND video_id=?',
                           sorted(evicted))
            observed=now()
            for video,owner,title,position in rows:
                if (ident,video) not in retained_keys:
                    continue
                db.execute('''INSERT INTO regional_archive_titles VALUES(?,?,?,?,?,?)
                    ON CONFLICT(watch_id,video_id) DO UPDATE SET
                    title=excluded.title,position=excluded.position,observed_utc=excluded.observed_utc''',
                    (ident,video,owner,title,position,observed))
            for affected in sorted({watch for watch,_ in evicted}-{ident}):
                db.execute('''UPDATE regional_archive_scans SET retained=(
                    SELECT count(*) FROM regional_archive_titles WHERE watch_id=?)
                    WHERE watch_id=?''',(affected,affected))
            db.execute('''INSERT INTO regional_archive_yield VALUES(?,?,?,?,?,?)
                ON CONFLICT(watch_id) DO UPDATE SET channel_id=excluded.channel_id,
                samples=excluded.samples,score_milli=excluded.score_milli,
                last_success=excluded.last_success,last_new_located=excluded.last_new_located''',
                (ident,channel,samples,score,attempt,len(located_ids)))
            db.execute('''INSERT INTO regional_archive_capacity_policy VALUES(?,?,?,?)
                ON CONFLICT(watch_id) DO UPDATE SET attempted=excluded.attempted,
                coverage_status=excluded.coverage_status,coverage_sha256=excluded.coverage_sha256''',
                (ident,attempt,coverage_status,pin))
            db.execute('''INSERT INTO regional_archive_cursor VALUES(?,?,?)
                ON CONFLICT(watch_id) DO UPDATE SET channel_id=excluded.channel_id,
                next_start=excluded.next_start''',(ident,channel,next_start))
            db.execute('''INSERT INTO regional_archive_traversal VALUES(?,?,?,?,?)
                ON CONFLICT(watch_id) DO UPDATE SET
                completed_cycles=CASE WHEN channel_id=excluded.channel_id
                    THEN completed_cycles+excluded.completed_cycles ELSE excluded.completed_cycles END,
                channel_id=excluded.channel_id,last_start=excluded.last_start,last_end=excluded.last_end''',
                (ident,channel,start,window_end(start),int(next_start==1)))
            retained=db.execute('SELECT count(*) FROM regional_archive_titles WHERE watch_id=? AND channel_id=?',
                                (ident,channel)).fetchone()[0]
            db.execute('UPDATE regional_archive_scans SET result=?,scanned=?,retained=? WHERE watch_id=? AND last_attempt=?',
                       ('ok:capacity' if skipped or evicted else 'ok',scanned,retained,ident,attempt))
        print(f'gobshite: catalogue scan window {start}:{window_end(start)} scanned {scanned} entries; {retained} stored leads; {skipped} scan leads omitted and {len(evicted)} stored leads displaced at capacity; coverage {coverage_status}; {len(located_ids)} new geographic leads',file=sys.stderr,flush=True)
        return {'status':'archive-scanned','scanned':scanned,'retained':retained,
                'capacity_skipped':skipped,'capacity_evicted':len(evicted)}
    except Exception as exc:
        with pipeline.r.transaction() as db:
            reason = exc.code if isinstance(exc,audio.ToolFailure) else type(exc).__name__
            provider_backoff.fail(db,'www.youtube.com',reason,None,time.time())
            db.execute('UPDATE regional_archive_scans SET result=? WHERE watch_id=? AND last_attempt=?',
                       ('error:'+reason,ident,attempt))
        return {'status':'archive-error','reason':reason}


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
