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


def collect(channel,state,guard):
    guard()
    return archive.parse(document(video()),channel)


def test_existing_rss_approval_does_not_extend_to_archive(configured):
    pipeline,permission=configured
    for value in (None,False):
        permission(value)
        assert approved_feed('feed',SOURCE)==URL
        assert archive.tick(pipeline,collect=lambda *a:pytest.fail('unexpected scan'))=={'status':'idle'}
    permission('true')
    with pytest.raises(ValueError):
        approved_feed('feed',SOURCE)
    assert archive.tick(pipeline,collect=lambda *a:pytest.fail('unexpected scan'))=={'status':'idle'}


def test_scan_persists_and_ranks_unknown_dates(configured):
    pipeline,permission=configured
    result=archive.tick(pipeline,collect=collect)
    assert result=={'status':'archive-scanned','scanned':1,'retained':1}
    rows=archive.rows(pipeline,10)
    assert rows[0]['published'] is None and rows[0]['catalogue_position']==1
    assert rows[0]['metadata_source']=='channel-catalogue'
    assert archive.tick(pipeline,collect=lambda *a:pytest.fail('unexpected rescan'))=={'status':'idle'}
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
    def revoked(channel,state,guard):
        result=collect(channel,state,guard)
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
    assert archive.tick(pipeline,collect=lambda *a:pytest.fail('global cap'))['status']=='idle'
    clock[0]+=archive.INTERVAL+1
    def failed(*args):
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
