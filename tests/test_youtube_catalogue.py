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


def indexed_document(start,*entries):
    return document(*[dict(row,playlist_index=i) if isinstance(row,dict) else row
                      for i,row in enumerate(entries,start)])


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
        self.root=path/'workspace'
        self.root.mkdir()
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
    monkeypatch.delenv('GOBSHITE_YOUTUBE_PRIORITY',raising=False)
    monkeypatch.delenv('GOBSHITE_SYNTHESIS_COLLECTION_PLAN',raising=False)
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
    return archive.parse(indexed_document(start,video()),channel,start)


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
    assert result=={'status':'archive-scanned','scanned':1,'retained':1,'capacity_skipped':0,'capacity_evicted':0}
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


def test_storage_cap_reports_omission(configured,monkeypatch):
    pipeline,_=configured
    monkeypatch.setattr(archive,'MAX_STORED',0)
    assert archive.tick(pipeline,collect=collect)=={
        'status':'archive-scanned','scanned':1,'retained':0,'capacity_skipped':1,'capacity_evicted':0}
    assert not archive.rows(pipeline,10)
    with closing(pipeline.r.connect()) as db:
        assert db.execute('SELECT result FROM regional_archive_scans').fetchone()[0]=='ok:capacity'


@pytest.mark.parametrize('start',[0,2,True,4502,5001])
def test_invalid_window(start):
    with pytest.raises(ValueError):
        archive.command('fixture-tool',CHANNEL,start)


def test_deep_window_positions():
    argv=archive.command('fixture-tool',CHANNEL,451)
    assert argv[argv.index('--playlist-items')+1]=='451:950'
    assert archive.parse(document(video(playlist_index=451)),CHANNEL,451)[1][0][-1]==451
    for entries in ((video(),),(video(playlist_index=1),),
                    (video(playlist_index=451),video('bbbbbbbbbbb',playlist_index=451)),
                    (video(playlist_index=951),)):
        with pytest.raises(ValueError,match='Catalogue position'):
            archive.parse(document(*entries),CHANNEL,451)


def test_rotation_restart_failure_and_empty_wrap(configured,monkeypatch):
    pipeline,_=configured
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    seen=[]
    def full(channel,state,guard,*,start):
        seen.append(start)
        guard()
        return archive.parse(indexed_document(start,video(),*[None]*499),channel,start)
    def advance():
        clock[0]+=archive.INTERVAL+1
    assert archive.tick(pipeline,collect=full)['status']=='archive-scanned'
    advance()
    def failed(channel,state,guard,*,start):
        assert start==451
        raise TimeoutError()
    assert archive.tick(pipeline,collect=failed)['reason']=='TimeoutError'
    assert archive.rows(pipeline,10)[0]['catalogue_position']==1
    advance()
    # Re-open the registry connection; the next position lives in SQLite.
    pipeline.r=Registry(pipeline.r.path)
    assert archive.tick(pipeline,collect=full)['status']=='archive-scanned'
    assert seen==[1,451]
    assert archive.rows(pipeline,10)[0]['catalogue_position']==451
    advance()
    def empty(channel,state,guard,*,start):
        assert start==901
        return archive.parse(indexed_document(start,),channel,start)
    assert archive.tick(pipeline,collect=empty)['retained']==1
    assert archive.rows(pipeline,10)[0]['catalogue_position']==451
    advance()
    assert archive.tick(pipeline,collect=full)['status']=='archive-scanned'
    assert seen[-1]==1


def test_short_window_and_position_cap_wrap(configured,monkeypatch):
    pipeline,_=configured
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    with pipeline.r.transaction() as db:
        db.execute('INSERT INTO regional_archive_cursor VALUES(?,?,?)',('watch',CHANNEL,4501))
    def last(channel,state,guard,*,start):
        assert start==4501
        return archive.parse(indexed_document(start,video(),*[None]*499),channel,start)
    assert archive.tick(pipeline,collect=last)['status']=='archive-scanned'
    clock[0]+=archive.INTERVAL+1
    assert archive.tick(pipeline,collect=collect)['status']=='archive-scanned'
    assert archive.rows(pipeline,10)[0]['catalogue_position']==1
    with closing(pipeline.r.connect()) as db:
        assert db.execute('SELECT next_start FROM regional_archive_cursor').fetchone()[0]==1


def test_cursor_channel_binding(configured):
    pipeline,_=configured
    with pipeline.r.transaction() as db:
        db.execute('INSERT INTO regional_archive_cursor VALUES(?,?,?)',('watch','UC'+'x'*22,451))
    assert archive.tick(pipeline,collect=collect)['status']=='archive-scanned'
    assert archive.rows(pipeline,10)[0]['catalogue_position']==1


def test_cumulative_observations_refresh_and_survive_rotation(configured,monkeypatch):
    pipeline,permission=configured
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    def first(channel,state,guard,*,start):
        assert start==1
        return archive.parse(indexed_document(start,video(),video('bbbbbbbbbbb'),*[None]*498),channel,start)
    def second(channel,state,guard,*,start):
        assert start==451
        return archive.parse(indexed_document(start,video('bbbbbbbbbbb','Dundee: updated'),
                                      video('ccccccccccc','Walking around Bristol')),channel,start)
    assert archive.tick(pipeline,collect=first)['retained']==2
    clock[0]+=archive.INTERVAL+1
    assert archive.tick(pipeline,collect=second)['retained']==3
    rows={r['video_id']:r for r in archive.rows(pipeline,10)}
    assert set(rows)=={'abcdefghijk','bbbbbbbbbbb','ccccccccccc'}
    assert rows['abcdefghijk']['catalogue_position']==1
    assert rows['bbbbbbbbbbb']['catalogue_position']==451
    assert rows['bbbbbbbbbbb']['title']=='Dundee: updated'
    permission(False)
    assert not archive.rows(pipeline,10)


def test_capacity_preserves_old_leads_refreshes_known_and_advances(configured,monkeypatch):
    pipeline,_=configured
    monkeypatch.setattr(archive,'MAX_STORED',2)
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    assert archive.tick(pipeline,collect=collect)['retained']==1
    clock[0]+=archive.INTERVAL+1
    def full(channel,state,guard,*,start):
        return archive.parse(indexed_document(start,video('bbbbbbbbbbb'),video('ccccccccccc'),
                                      video(title='Dundee: updated'),*[None]*497),channel,start)
    assert archive.tick(pipeline,collect=full)=={
        'status':'archive-scanned','scanned':500,'retained':2,'capacity_skipped':1,'capacity_evicted':0}
    rows={r['video_id']:r for r in archive.rows(pipeline,10)}
    assert set(rows)=={'abcdefghijk','bbbbbbbbbbb'}
    assert rows['abcdefghijk']['title']=='Dundee: updated'
    with closing(pipeline.r.connect()) as db:
        assert db.execute('SELECT next_start FROM regional_archive_cursor').fetchone()[0]==451
        assert db.execute('SELECT result FROM regional_archive_scans').fetchone()[0]=='ok:capacity'


def test_new_channel_discards_obsolete_watch_observations(configured):
    pipeline,_=configured
    with pipeline.r.transaction() as db:
        db.execute('INSERT INTO regional_archive_titles VALUES(?,?,?,?,?,?)',
                   ('watch','bbbbbbbbbbb','UC'+'x'*22,'Old channel',1,'then'))
    assert archive.tick(pipeline,collect=collect)['retained']==1
    with closing(pipeline.r.connect()) as db:
        assert db.execute('SELECT channel_id FROM regional_archive_titles').fetchall()[0][0]==CHANNEL


def test_new_channel_gets_capacity_from_prolific_channel(configured,monkeypatch):
    pipeline,_=configured
    monkeypatch.setattr(archive,'MAX_STORED',2)
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    def first(channel,state,guard,*,start):
        return archive.parse(indexed_document(start,video(),video('bbbbbbbbbbb')),channel,start)
    assert archive.tick(pipeline,collect=first)['retained']==2
    other='UC'+'z'*22
    with pipeline.r.transaction() as db:
        db.execute('INSERT INTO regional_watches VALUES(?,?,?,?)',('watch2',1,SOURCE,'other'))
    monkeypatch.setattr(archive,'binding',lambda w,s: (
        (other if w['feed_key']=='other' else CHANNEL) if w['enabled'] else None))
    clock[0]+=archive.MIN_INTERVAL+1
    def second(channel,state,guard,*,start):
        assert channel==other
        return 1,[('ccccccccccc',other,'Dundee: interview',1)]
    result=archive.tick(pipeline,collect=second)
    assert result=={'status':'archive-scanned','scanned':1,'retained':1,
                    'capacity_skipped':0,'capacity_evicted':1}
    assert {r['channel_id'] for r in archive.rows(pipeline,10)}=={CHANNEL,other}
    with closing(pipeline.r.connect()) as db:
        assert db.execute("SELECT retained FROM regional_archive_scans WHERE watch_id='watch'").fetchone()[0]==1


def test_new_region_can_displace_redundant_location_at_capacity(configured,monkeypatch):
    pipeline,_=configured
    monkeypatch.setattr(archive,'MAX_STORED',2)
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    def first(channel,state,guard,*,start):
        return archive.parse(indexed_document(start,video(),video('bbbbbbbbbbb')),channel,start)
    assert archive.tick(pipeline,collect=first)['retained']==2
    clock[0]+=archive.INTERVAL+1
    def second(channel,state,guard,*,start):
        return archive.parse(indexed_document(start,video('ccccccccccc','Dundee: interview')),channel,start)
    result=archive.tick(pipeline,collect=second)
    assert result['capacity_evicted']==1
    assert {r['video_id'] for r in archive.rows(pipeline,10)}=={'abcdefghijk','ccccccccccc'}


def test_capacity_uses_current_pinned_coverage(configured,monkeypatch,tmp_path):
    pipeline,_=configured
    monkeypatch.setattr(archive,'MAX_STORED',3)
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    def first(channel,state,guard,*,start):
        return archive.parse(indexed_document(start,video(),video('bbbbbbbbbbb'),
                                      video('ccccccccccc','Dundee: interview')),channel,start)
    assert archive.tick(pipeline,collect=first)['retained']==3
    report={'schema':'gobshite.synthesis-research-coverage.v1',
            'truncated':False,'training_authorized':False,
            'excluded_other_qualification':0,'qualification_sha256':'a'*64,
            'targets_sha256':'b'*64,'profiles_sha256':'c'*64,
            'regions':{'scotland':{'approved_seconds':0},
                       'yorkshire':{'approved_seconds':3600}}}
    coverage=tmp_path/'coverage.json'
    coverage.write_text(json.dumps(report),encoding='utf-8')
    policy=tmp_path/'priority.json'
    pin=archive.audio.digest(report)
    policy.write_text(json.dumps({'schema':work.POLICY,'coverage':str(coverage),
        'coverage_sha256':pin,'observed_utc':datetime.now(timezone.utc).isoformat(),
        'target_seconds':{'scotland':3600,'yorkshire':3600}}),encoding='utf-8')
    monkeypatch.setenv('GOBSHITE_YOUTUBE_PRIORITY',str(policy))
    clock[0]+=archive.INTERVAL+1
    def second(channel,state,guard,*,start):
        return archive.parse(indexed_document(start,video('ddddddddddd','Dundee: interview')),channel,start)
    result=archive.tick(pipeline,collect=second)
    assert result['capacity_evicted']==1
    assert {r['video_id'] for r in archive.rows(pipeline,10)}=={
        'abcdefghijk','ccccccccccc','ddddddddddd'}
    with closing(pipeline.r.connect()) as db:
        assert tuple(db.execute('SELECT coverage_status,coverage_sha256 FROM regional_archive_capacity_policy').fetchone())==('available',pin)
    # A stale or changed pin is rejected by the existing validator; no
    # measured deficit is invented or reused from the previous selection.
    report['regions']['scotland']['approved_seconds']=1
    coverage.write_text(json.dumps(report),encoding='utf-8')
    clock[0]+=archive.INTERVAL+1
    def third(channel,state,guard,*,start):
        return archive.parse(indexed_document(start,video('eeeeeeeeeee','Dundee: interview')),channel,start)
    assert archive.tick(pipeline,collect=third)['status']=='archive-scanned'
    with closing(pipeline.r.connect()) as db:
        assert tuple(db.execute('SELECT coverage_status,coverage_sha256 FROM regional_archive_capacity_policy').fetchone())==('invalid',None)


def test_yield_history_counts_novel_located_only_and_ignores_failure(configured,monkeypatch):
    pipeline,_=configured
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    def first(channel,state,guard,*,start):
        return archive.parse(indexed_document(start,video(),video('bbbbbbbbbbb','Unlocated interview')),channel,start)
    assert archive.tick(pipeline,collect=first)['status']=='archive-scanned'
    def history():
        with closing(pipeline.r.connect()) as db:
            return tuple(db.execute('SELECT samples,score_milli,last_success,last_new_located FROM regional_archive_yield').fetchone())
    assert history()==(1,1000,clock[0],1)
    initial=history()
    clock[0]+=archive.INTERVAL+1
    def fail(*args,**kw):
        raise TimeoutError()
    assert archive.tick(pipeline,collect=fail)['status']=='archive-error'
    assert history()==initial
    clock[0]+=archive.INTERVAL+1
    assert archive.tick(pipeline,collect=first)['status']=='archive-scanned'
    assert history()==(2,750,clock[0],0)


def test_due_reservation_prefers_yield_and_ignores_old_channel_binding(configured,monkeypatch):
    pipeline,_=configured
    stamp=10*archive.INTERVAL
    monkeypatch.setattr(archive.time,'time',lambda:stamp)
    other='UC'+'z'*22
    monkeypatch.setattr(archive,'binding',lambda w,s: (
        (other if w['feed_key']=='other' else CHANNEL) if w['enabled'] else None))
    with pipeline.r.transaction() as db:
        db.execute('INSERT INTO regional_watches VALUES(?,?,?,?)',('watch2',1,SOURCE,'other'))
        for ident,owner,score in [('watch',CHANNEL,1000),('watch2',other,10000)]:
            db.execute('INSERT INTO regional_archive_scans(watch_id,last_attempt,next_due,result) VALUES(?,?,?,?)',
                       (ident,stamp-archive.INTERVAL,stamp,'ok'))
            db.execute('INSERT INTO regional_archive_yield VALUES(?,?,?,?,?,?)',
                       (ident,owner,3,score,stamp-archive.INTERVAL,1))
    assert archive.reserve(pipeline)[0]=='watch2'
    with pipeline.r.transaction() as db:
        db.execute('UPDATE regional_archive_scans SET last_attempt=?,next_due=?',
                   (stamp-archive.INTERVAL,stamp))
        db.execute("UPDATE regional_archive_yield SET channel_id=? WHERE watch_id='watch'",
                   ('UC'+'x'*22,))
    assert archive.reserve(pipeline)[0]=='watch'


def test_shared_feed_failure_prevents_archive_dispatch(configured):
    import time
    from gobshite import provider_backoff
    pipeline, _ = configured
    with pipeline.r.transaction() as db:
        provider_backoff.fail(db,'www.youtube.com','http-503',3600,time.time())
    assert archive.tick(pipeline,collect=lambda *a,**kw:pytest.fail('unexpected archive request')) == {'status':'idle'}
    with pipeline.r.transaction() as db:
        provider_backoff.succeed(db,'www.youtube.com',time.time())
    assert archive.tick(pipeline,collect=collect)['status']=='archive-scanned'


def test_depth_sampling_and_traversal_status(configured,monkeypatch):
    pipeline,_=configured
    clock=[100000.]
    monkeypatch.setattr(archive.time,'time',lambda:clock[0])
    def first(channel,state,guard,*,start):
        return archive.parse(indexed_document(start,video(),video('bbbbbbbbbbb'),
                                              *[None]*498),channel,start)
    assert archive.tick(pipeline,collect=first)['status']=='archive-scanned'
    clock[0]+=archive.INTERVAL+1
    def second(channel,state,guard,*,start):
        return archive.parse(document(video('ccccccccccc',playlist_index=700)),channel,start)
    assert archive.tick(pipeline,collect=second)['status']=='archive-scanned'
    assert [row['catalogue_position'] for row in archive.rows(pipeline,2)]==[1,700]
    with closing(pipeline.r.connect()) as db:
        assert tuple(db.execute('SELECT last_start,last_end,completed_cycles FROM regional_archive_traversal').fetchone())==(451,950,1)
