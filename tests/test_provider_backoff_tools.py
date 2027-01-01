from contextlib import closing
from datetime import datetime, timezone
from email.utils import format_datetime
import json
from pathlib import Path
import sqlite3
import sys

import pytest

from gobshite import provider_backoff as backoff, media_tools, youtube_audio as audio


def test_retry_after_and_shared_persistent_host_deadline(tmp_path):
    path = tmp_path/'state.sqlite'
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        backoff.ensure_schema(db)
        assert backoff.retry_after('120',1000)==120
        assert backoff.retry_after(format_datetime(datetime.fromtimestamp(1300,timezone.utc)),1000)==300
        assert backoff.retry_after('secret malformed',1000) is None
        assert backoff.fail(db,'www.youtube.com','http-503',7200,1000)==8200
        assert backoff.blocked_until(db,'www.youtube.com',1001)==8200
        assert backoff.blocked_until(db,'other.example',1001) is None
        assert backoff.fail(db,'www.youtube.com','http-429',5,1002)==8200
        assert backoff.fail(db,'other.example','http-404',None,1001) is None
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory=sqlite3.Row
        assert backoff.blocked_until(db,'www.youtube.com',8199)==8200
        assert backoff.blocked_until(db,'www.youtube.com',8200) is None
        backoff.succeed(db,'www.youtube.com',8200)
        assert backoff.status(db)[0]['failures']==0
        assert backoff.status(db)[0]['last_error']=='http-429'


def test_explicit_tool_path_fail_closed(monkeypatch,tmp_path):
    monkeypatch.setenv('GOBSHITE_FFMPEG','relative/tool')
    with pytest.raises(RuntimeError):
        media_tools.resolve('ffmpeg')
    monkeypatch.setenv('GOBSHITE_FFMPEG',str(tmp_path/'missing'))
    assert not media_tools.availability()['ffmpeg']['available']
    monkeypatch.setenv('GOBSHITE_FFMPEG',sys.executable)
    assert media_tools.resolve('ffmpeg')==str(Path(sys.executable).resolve())
    assert media_tools.availability()['ffmpeg']=={'available':True,'explicit_path':True}


def test_redacted_bounded_tool_error(tmp_path):
    sentinel='PRIVATE-SIGNED-URL'
    with pytest.raises(audio.ToolFailure) as err:
        audio.run([sys.executable,'-c',f'import sys;sys.stderr.write("HTTP Error 503 {sentinel}");sys.exit(1)'],
                  tmp_path,guard=lambda:None,budget=1024,timeout=10)
    assert err.value.code=='http-503'
    assert sentinel not in str(err.value)
    assert not list(tmp_path.iterdir())
    assert audio.classify_stderr(b'HTTP Error 429')=='http-429'
    assert audio.classify_stderr(b'Sign in required')=='authentication-required'
    assert audio.classify_stderr(b'irrelevant private details')=='tool-failed'


def test_actual_scheduler_same_host_cooldown_and_manual_retry(owned_tmp, monkeypatch):
    from test_daemon import running
    from gobshite.regional_pipeline import FeedFailure
    feed=owned_tmp/'feeds.json'
    sources=['east-london-radio','radioreverb']
    feed.write_text(json.dumps({'schema':'gobshite.regional-feeds.v1','feeds':{
        'one':{'source_id':sources[0],'url':'https://example.org/one.xml','access_evidence':'Fixture'},
        'two':{'source_id':sources[1],'url':'https://example.org/two.xml','access_evidence':'Fixture'}}}))
    monkeypatch.setenv('GOBSHITE_REGIONAL_FEEDS',str(feed))
    calls=[]
    def fail(key,source):
        calls.append((key,source))
        raise FeedFailure('http-503',7200)
    with running(owned_tmp) as (client,service):
        pipe=service.regional
        pipe.stop_event.set();pipe.thread.join(10);pipe.stop_event.clear()
        pipe.fetch=fail
        ids=[]
        for key,source in zip(('one','two'),sources):
            w=pipe.create(source_id=source,access_evidence='Fixture',feed_key=key,interval_seconds=900)
            pipe.enable(w['id'],enabled=True)
            ids.append(w['id'])
        assert pipe.poll(ids[0])['reason']=='http-503'
        assert pipe.poll(ids[1])['status']=='provider-backoff'
        pipe.enable(ids[1],enabled=True)
        assert pipe.poll(ids[1])['status']=='provider-backoff'
        assert len(calls)==1
        status=client.geezer_request('GET','/intake/regional/status')['provider_backoff']
        assert status[0]['host']=='example.org'
        assert status[0]['retry_after_seconds']==7200
        assert status[0]['failures']==1
