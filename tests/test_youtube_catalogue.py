"""Offline catalogue tests with real SQLite and synthetic yt-dlp metadata."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import sqlite3
import threading
from types import SimpleNamespace

import pytest

from gobshite import youtube_catalogue as archive
from gobshite import street_interview_worklist as work
from gobshite.regional_pipeline import approved_feed

CHANNEL='UCu5UrSeeXBxjh6ik7Y2SUPA'
SOURCE='fixture-interviews'
URL='https://www.youtube.com/feeds/videos.xml?channel_id='+CHANNEL


def video(key='abcdefghijk',title='Street interviews in Leeds',**changes):
    return {'_type':'url','ie_key':'Youtube','id':key,'title':title,
            'url':'https://www.youtube.com/watch?v='+key,'channel_id':CHANNEL,
            **changes}


def document(*entries,**changes):
    return {'_type':'playlist','id':CHANNEL,'channel_id':CHANNEL,'entries':list(entries),**changes}


def test_flat_metadata_is_minimized_and_deduplicated():
    entries=[video(description='discard',timestamp=123,channel_id=None),
             video(title='duplicate'),
             video('bbbbbbbbbbb',availability='private'),
             video('ccccccccccc',channel_id='UC'+'x'*22),
             video('ddddddddddd',live_status='is_live'),
             video('eeeeeeeeeee',url='https://elsewhere.invalid/'),
             video('fffffffffff',title='[Deleted video]'),
             video('ggggggggggg',_type='playlist'),
             video('hhhhhhhhhhh',title='Walking around Bristol')]
    count,rows=archive.parse(document(*entries),CHANNEL)
    assert count==9
    assert rows==[('abcdefghijk',CHANNEL,'Street interviews in Leeds',1),
                  ('hhhhhhhhhhh',CHANNEL,'Walking around Bristol',9)]


@pytest.mark.parametrize('changes',[{'id':'different'},{'channel_id':None},
    {'_type':'video'},{'entries':[None]*(archive.MAX_ENTRIES+1)}])
def test_reject_unbound_or_oversized_catalogue(changes):
    with pytest.raises(ValueError):
        archive.parse(document(**changes),CHANNEL)


def test_scan_only_uses_flat_metadata_and_cleans_scratch(tmp_path):
    calls=[]
    def runner(argv,directory,*,guard,budget,stdout,timeout):
        guard()
        calls.append(argv)
        assert budget==archive.BUDGET and timeout==120
        stdout.write_text(json.dumps(document(video())),encoding='utf-8')
    result=archive.scan(CHANNEL,tmp_path,lambda:None,runner=runner,resolve_tool=lambda _: 'fixture-tool')
    assert result==archive.parse(document(video()),CHANNEL)
    assert not list(tmp_path.iterdir())
    assert calls[0][-1]=='https://www.youtube.com/channel/'+CHANNEL+'/videos'
    for flag in ('--flat-playlist','--skip-download','--simulate','--no-cookies',
                 '--no-remote-components','--ignore-config','--no-mark-watched'):
        assert flag in calls[0]
    assert calls[0][calls[0].index('--playlist-items')+1]=='1:500'


class Registry:
    def __init__(self,path):
        self.path=path
    def connect(self):
        db=sqlite3.connect(self.path)
        db.row_factory=sqlite3.Row
        return db
    @contextmanager
    def transaction(self):
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            yield db


class Pipeline:
    def __init__(self,path):
        self.r=Registry(path/'registry.sqlite')
        self.s=SimpleNamespace(state=path,stopping=False)
        self.stop_event=threading.Event()
        self.sources={SOURCE:{'references':['https://www.youtube.com/channel/'+CHANNEL],
                              'kind':'creator-interviews','status':'research-lead','evidence':'publisher'}}
        with self.r.transaction() as db:
            db.execute('CREATE TABLE regional_watches(id TEXT PRIMARY KEY,enabled INTEGER,source_id TEXT,feed_key TEXT)')
            db.execute('INSERT INTO regional_watches VALUES(?,?,?,?)',('watch',1,SOURCE,'feed'))
            archive.ensure_schema(db)
            archive.ensure_schema(db)
    def _watch(self,db,ident):
        return dict(db.execute('SELECT * FROM regional_watches WHERE id=?',(ident,)).fetchone())


@pytest.fixture
def configured(tmp_path,monkeypatch):
    pipeline=Pipeline(tmp_path)
    path=tmp_path/'feeds.json'
    row={'source_id':SOURCE,'url':URL,'access_evidence':'Synthetic catalogue approval fixture'}
    def permission(value):
        data=dict(row)
        if value is not None:
            data['archive_metadata']=value
        path.write_text(json.dumps({'schema':'gobshite.regional-feeds.v1','feeds':{'feed':data}}),encoding='utf-8')
    permission(True)
    monkeypatch.setenv('GOBSHITE_REGIONAL_FEEDS',str(path))
    return pipeline,permission


def collect(channel,state,guard,*,start=1):
    guard()
    return archive.parse(document(video(playlist_index=start)),channel,start)


def test_existing_rss_approval_does_not_extend_to_archive(configured):
    pipeline,permission=configured
    for value in (None,False):
        permission(value)
        assert approved_feed('feed',SOURCE)==URL
        assert archive.tick(pipeline,collect=lambda *a,**kw:pytest.fail('unexpected scan'))=={'status':'idle'}
    permission('true')
    with pytest.raises(ValueError):
        approved_feed('feed',SOURCE)
    assert archive.tick(pipeline,collect=lambda *a,**kw:pytest.fail('unexpected scan'))=={'status':'idle'}


def test_scan_persists_and_ranks_unknown_dates(configured):
    pipeline,permission=configured
    result=archive.tick(pipeline,collect=collect)
    assert result=={'status':'archive-scanned','scanned':1,'retained':1,'accepted':1,
                    'evicted':0,'window':[1,500],'next_start':1,'cycle_reset':True}
    rows=archive.rows(pipeline,10)
    assert rows[0]['published'] is None and rows[0]['catalogue_position']==1
    assert rows[0]['metadata_source']=='channel-catalogue'
    assert archive.tick(pipeline,collect=lambda *a,**kw:pytest.fail('unexpected rescan'))=={'status':'idle'}
    recent={**rows[0],'published':'2026-12-31T12:00:00+00:00','title':'Unknown recent title'}
    result=work.rank([*rows,recent],{'yorkshire':1})
    assert result['candidate_count']==1 and result['rows'][0]['title']=='Unknown recent title'
    assert not work.rank(rows,{},existing={'abcdefghijk'})['rows']
    result=work.rank(rows,{'yorkshire':1})
    assert result['rows'][0]['candidate_region']=='yorkshire'
    assert not result['rows'][0]['download_authorized'] and not result['training_authorized']
    permission(False)
    assert archive.rows(pipeline,10)==[]


def test_disable_hides_existing_snapshot(configured):
    pipeline,_=configured
    archive.tick(pipeline,collect=collect)
    with pipeline.r.transaction() as db:
        db.execute('UPDATE regional_watches SET enabled=0')
    assert not archive.rows(pipeline,10)


def test_permission_changed_before_commit(configured):
    pipeline,permission=configured
    def revoked(channel,state,guard,*,start=1):
        result=collect(channel,state,guard,start=start)
        permission(False)
        return result
    assert archive.tick(pipeline,collect=revoked)=={'status':'archive-error','reason':'PermissionError'}
    permission(True)
    assert not archive.rows(pipeline,10)


def test_global_rate_limit_and_failed_refresh_preserves_prior(configured,monkeypatch):
    pipeline,_=configured
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    assert archive.tick(pipeline,collect=collect)['status']=='archive-scanned'
    with pipeline.r.transaction() as db:
        db.execute('INSERT INTO regional_watches VALUES(?,?,?,?)',('watch2',1,SOURCE,'feed'))
    assert archive.tick(pipeline,collect=lambda *a,**kw:pytest.fail('global cap'))['status']=='idle'
    clock[0]+=archive.INTERVAL+1
    def failed(*args,**kwargs):
        raise TimeoutError()
    assert archive.tick(pipeline,collect=failed)=={'status':'archive-error','reason':'TimeoutError'}
    clock[0]+=archive.MIN_INTERVAL+1
    assert archive.tick(pipeline,collect=failed)['status']=='archive-error'
    assert len(archive.rows(pipeline,10))==1


def test_storage_cap_refuses_snapshot(configured,monkeypatch):
    pipeline,_=configured
    monkeypatch.setattr(archive,'MAX_STORED',0)
    assert archive.tick(pipeline,collect=collect)['status']=='archive-error'
    assert not archive.rows(pipeline,10)


def full_page(channel,state,guard,*,start=1):
    guard()
    _,end=archive.window(start)
    entries=[video(f'{i:011d}',playlist_index=i) for i in range(start,end+1)]
    return archive.parse(document(*entries),channel,start)


def state(pipeline):
    with closing(pipeline.r.connect()) as db:
        return dict(db.execute("SELECT * FROM regional_archive_scans WHERE watch_id='watch'").fetchone())


def test_durable_overlapping_windows_and_deduplication(configured,monkeypatch):
    pipeline,_=configured
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    assert archive.tick(pipeline,collect=full_page)['scanned']==500
    assert state(pipeline)['next_start']==451
    assert state(pipeline)['last_start']==1 and state(pipeline)['last_end']==500
    clock[0]+=archive.INTERVAL
    assert archive.tick(pipeline,collect=full_page)['scanned']==500
    assert state(pipeline)['next_start']==901
    assert len(archive.rows(pipeline,2000))==950
    # A failed deeper request retains both prior data and exact cursor.
    clock[0]+=archive.INTERVAL
    def failed(*args,**kwargs):
        assert kwargs['start']==901
        raise TimeoutError()
    assert archive.tick(pipeline,collect=failed)['status']=='archive-error'
    assert state(pipeline)['next_start']==901
    assert len(archive.rows(pipeline,2000))==950
    clock[0]+=archive.INTERVAL
    def short(channel,root,guard,*,start):
        assert start==901
        return archive.parse(document(video('00000000951',playlist_index=951)),channel,start)
    assert archive.tick(pipeline,collect=short)['status']=='archive-scanned'
    assert state(pipeline)['next_start']==1 and state(pipeline)['completed_cycles']==1
    assert len(archive.rows(pipeline,2000))==951


def test_bounded_requested_index_and_rolling_cycles():
    assert archive.window(4501)==(4501,5000)
    assert archive.command('yt-dlp',CHANNEL,451)[-4]=='451:950'
    assert archive.advance(4501,500)==(1,1)
    assert archive.advance(1,0)==(1,1)
    assert archive.advance(1,500)==(451,0)
    assert archive.parse(document(video(playlist_index=451)),CHANNEL,451)[1][0][3]==451
    for bad in (None,1,951,True):
        with pytest.raises(ValueError):
            archive.parse(document(video(playlist_index=bad)),CHANNEL,451)
    with pytest.raises(ValueError):
        archive.parse(document(video(playlist_index=452),video('zzzzzzzzzzz',playlist_index=451)),CHANNEL,451)
    for start in (0,True,5001):
        with pytest.raises(ValueError):
            archive.window(start)


def test_additive_upgrade_keeps_existing_titles(tmp_path):
    db=sqlite3.connect(tmp_path/'legacy.sqlite')
    try:
        db.execute('CREATE TABLE regional_watches(id TEXT PRIMARY KEY)')
        db.execute('INSERT INTO regional_watches VALUES (?)',('watch',))
        db.execute('''CREATE TABLE regional_archive_scans(watch_id TEXT PRIMARY KEY,
            last_attempt REAL NOT NULL,next_due REAL NOT NULL,result TEXT NOT NULL,
            scanned INTEGER NOT NULL DEFAULT 0,retained INTEGER NOT NULL DEFAULT 0)''')
        db.execute("INSERT INTO regional_archive_scans VALUES('watch',1,2,'ok',1,1)")
        archive.ensure_schema(db)
        db.execute('INSERT INTO regional_archive_titles VALUES(?,?,?,?,?,?)',
                   ('watch','abcdefghijk',CHANNEL,'old title',1,'2027-01-01T00:00:00+00:00'))
        archive.ensure_schema(db)
        assert db.execute('SELECT next_start,completed_cycles,cursor_channel FROM regional_archive_scans').fetchone()==(1,0,None)
        assert db.execute('SELECT title FROM regional_archive_titles').fetchone()==('old title',)
    finally:
        db.close()


def test_rolling_per_watch_cap(configured,monkeypatch):
    pipeline,_=configured
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    monkeypatch.setattr(archive,'MAX_PER_WATCH',600)
    archive.tick(pipeline,collect=full_page)
    clock[0]+=archive.INTERVAL
    archive.tick(pipeline,collect=full_page)
    rows=archive.rows(pipeline,2000)
    assert len(rows)==600
    assert any(r['catalogue_position']==950 for r in rows)
    assert state(pipeline)['next_start']==901


def test_global_rolling_cap(configured,monkeypatch):
    pipeline,_=configured
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    monkeypatch.setattr(archive,'MAX_STORED',600)
    archive.tick(pipeline,collect=full_page)
    with pipeline.r.transaction() as db:
        db.execute('INSERT INTO regional_watches VALUES(?,?,?,?)',('watch2',1,SOURCE,'feed'))
    clock[0]+=archive.MIN_INTERVAL
    archive.tick(pipeline,collect=full_page)
    with closing(pipeline.r.connect()) as db:
        assert db.execute('SELECT count(*) FROM regional_archive_titles').fetchone()[0]==600
        assert db.execute("SELECT count(*) FROM regional_archive_titles WHERE watch_id='watch2'").fetchone()[0]==500
        assert dict(db.execute('SELECT watch_id,retained FROM regional_archive_scans'))=={'watch':100,'watch2':500}


def test_page_offsets_overlap_and_cap():
    assert archive.window(451)==(451,950)
    assert archive.advance(1,500)==(451,0)
    assert archive.advance(451,500)==(901,0)
    assert archive.window(4951)==(4951,5000)
    assert archive.advance(4951,50)==(1,1)
    assert archive.advance(451,12)==(1,1)
    with pytest.raises(ValueError):
        archive.advance(4951,51)
    argv=archive.command('fixture-tool',CHANNEL,451)
    assert argv[argv.index('--playlist-items')+1]=='451:950'


@pytest.mark.parametrize('index',[None,1,450,951,True])
def test_deep_window_requires_absolute_index(index):
    with pytest.raises(ValueError,match='position outside'):
        archive.parse(document(video(playlist_index=index)),CHANNEL,451)


def test_deep_window_explicit_indices_and_duplicate_exclusion():
    scanned,rows=archive.parse(document(video(playlist_index=451),
        video(playlist_index=452),video('bbbbbbbbbbb',playlist_index=455)),CHANNEL,451)
    assert scanned==3 and [r[3] for r in rows]==[451,455]
    with pytest.raises(ValueError):
        archive.parse(document(video(playlist_index=452),video(playlist_index=451)),CHANNEL,451)


def progress(pipeline):
    with closing(pipeline.r.connect()) as db:
        return dict(db.execute('SELECT * FROM regional_archive_scans WHERE watch_id=?',('watch',)).fetchone())


def page(channel,state,guard,*,start=1):
    guard()
    return archive.parse(document(*(video(f'{i:011d}',playlist_index=i)
          for i in range(start,min(start+500,701)))),channel,start)


def test_restart_retry_and_overlap_merge(configured,monkeypatch):
    pipeline,_=configured
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    first=archive.tick(pipeline,collect=page)
    assert first['next_start']==451 and first['retained']==500
    clock[0]+=archive.INTERVAL+1
    # An interrupted reservation consumes the attempt but not the cursor.
    assert archive.reserve(pipeline)[3]==451
    assert progress(pipeline)['next_start']==451
    with pipeline.r.transaction() as db:
        archive.ensure_schema(db)
    clock[0]+=archive.INTERVAL+1
    def fail(*args,**kwargs):
        assert kwargs['start']==451
        raise TimeoutError()
    assert archive.tick(pipeline,collect=fail)['status']=='archive-error'
    assert progress(pipeline)['next_start']==451 and len(archive.rows(pipeline,1000))==500
    clock[0]+=archive.INTERVAL+1
    result=archive.tick(pipeline,collect=page)
    assert result['window']==[451,950] and result['next_start']==1
    assert result['accepted']==250 and result['retained']==700
    assert result['cycle_reset'] and progress(pipeline)['completed_cycles']==1
    assert len({r['video_id'] for r in archive.rows(pipeline,1000)})==700
    # A bounded worklist sample contains both shallow and deeper sightings.
    assert {r['catalogue_position'] for r in archive.rows(pipeline,2)}=={1,501}


def test_rolling_quota_evicts_metadata_and_reports_count(configured,monkeypatch):
    pipeline,_=configured
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    monkeypatch.setattr(archive,'MAX_PER_WATCH',550)
    archive.tick(pipeline,collect=page)
    clock[0]+=archive.INTERVAL+1
    result=archive.tick(pipeline,collect=page)
    assert result['evicted']==150 and result['retained']==550
    assert len(archive.rows(pipeline,1000))==550


def test_old_scan_schema_migrates_without_losing_metadata(configured):
    pipeline,_=configured
    archive.tick(pipeline,collect=collect)
    with pipeline.r.transaction() as db:
        for name in ('cursor_channel','next_start','last_start','last_end','completed_cycles'):
            db.execute(f'ALTER TABLE regional_archive_scans DROP COLUMN {name}')
        archive.ensure_schema(db)
        archive.ensure_schema(db)
    assert progress(pipeline)['next_start']==1
    assert len(archive.rows(pipeline,10))==1
