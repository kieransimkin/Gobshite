"""Metadata-only worklist tests; no network or actual speaker recordings."""
from datetime import datetime, timezone
import json
import sqlite3

import pytest

from gobshite import street_interview_worklist as work
from gobshite import youtube_audio as audio
from gobshite.geezer_intake import yt_items
from gobshite.regional_sources import catalogue

CHANNEL='UCu5UrSeeXBxjh6ik7Y2SUPA'
SOURCE='billy-moore-street-interviews'


def row(video,title,published='2026-12-30T12:00:00+00:00',source=SOURCE):
    return dict(video_id=video,title=title,published=published,source_id=source,
                channel_id=CHANNEL,url='https://www.youtube.com/watch?v='+video)


def snapshot():
    return dict(schema='gobshite.synthesis-research-coverage.v1',truncated=False,
                training_authorized=False,excluded_other_qualification=0,
                qualification_sha256='a'*64,targets_sha256='b'*64,profiles_sha256='c'*64,
                regions={'north-west':{'approved_seconds':100},
                         'scotland':{'approved_seconds':10},
                         'yorkshire':{'approved_seconds':0}})


def test_gap_rank_dedup_unknown_and_existing():
    gaps=work.deficits(snapshot(),{'north-west':100,'scotland':100,'yorkshire':100,'east-anglia':100})
    assert gaps=={'north-west':0.,'scotland':.9,'yorkshire':1.}
    rows=[row('aaaaaaaaaaa','Manchester: interview'),row('bbbbbbbbbbb','Dundee: interview'),
          row('ccccccccccc','Leeds: interview','2026-12-01T12:00:00+00:00'),
          row('ddddddddddd','Norwich: interview'),row('eeeeeeeeeee','Unknown title'),
          row('bbbbbbbbbbb','Dundee: interview',source='another-source'),
          row('fffffffffff','York: interview')]
    report=work.rank(rows,gaps,existing={'fffffffffff'})
    assert [r['video_id'] for r in report['rows']]==[
        'ccccccccccc','bbbbbbbbbbb','ddddddddddd','aaaaaaaaaaa','eeeeeeeeeee']
    assert report['candidate_count']==5
    assert report['rows'][2]['relative_approved_duration_shortfall'] is None
    assert all(not r['accent_verified'] and not r['download_authorized'] for r in report['rows'])
    assert not report['training_authorized']


@pytest.mark.parametrize('change',[
    {'truncated':True},{'excluded_other_qualification':1},{'training_authorized':True},
    {'regions':{'scotland':{'approved_seconds':float('nan')}}}])
def test_unusable_coverage_rejected(change):
    with pytest.raises(ValueError):
        work.deficits({**snapshot(),**change},{'scotland':100})


def test_host_snapshot_pin_and_freshness(tmp_path,monkeypatch):
    workspace=tmp_path/'workspace';workspace.mkdir()
    source=tmp_path/'coverage.json'
    report=snapshot()
    source.write_text(json.dumps(report),encoding='utf-8')
    policy=tmp_path/'policy.json'
    obj=dict(schema=work.POLICY,coverage=str(source),coverage_sha256=audio.digest(report),
             observed_utc='2026-12-30T12:00:00+00:00',target_seconds={'scotland':100})
    policy.write_text(json.dumps(obj),encoding='utf-8')
    monkeypatch.setenv('GOBSHITE_YOUTUBE_PRIORITY',str(policy))
    now=datetime(2026,12,30,13,tzinfo=timezone.utc)
    assert work.coverage_policy(workspace,now=now)==({'scotland':.9},audio.digest(report),'available')
    assert work.coverage_policy(workspace,now=datetime(2027,1,8,tzinfo=timezone.utc))==({},None,'stale')
    obj['coverage_sha256']='0'*64
    policy.write_text(json.dumps(obj),encoding='utf-8')
    assert work.coverage_policy(workspace,now=now)==({},None,'invalid')


def test_verified_feed_title_is_optional_and_bound():
    data=f'''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">
      <yt:channelId>{CHANNEL}</yt:channelId><entry><yt:channelId>{CHANNEL}</yt:channelId>
      <yt:videoId>abcdefghijk</yt:videoId><title>LEEDS: synthetic</title>
      <published>2026-12-30T12:00:00+00:00</published></entry></feed>'''.encode()
    assert 'title' not in yt_items(CHANNEL,data)[0]
    item=yt_items(CHANNEL,data,include_title=True)[0]
    assert item['title']=='LEEDS: synthetic'
    with pytest.raises(ValueError):
        yt_items('UC'+'z'*22,data,include_title=True)


def test_title_persistence_bounds_and_rejects_wrong_channel(monkeypatch):
    db=sqlite3.connect(':memory:')
    db.execute('CREATE TABLE regional_youtube_titles (episode_id TEXT PRIMARY KEY,watch_id TEXT,video_id TEXT,channel_id TEXT,title TEXT,observed_utc TEXT)')
    known=work.channels({s['id']:s for s in catalogue()['sources']})
    monkeypatch.setattr(work,'MAX_STORED',1)
    item=row('abcdefghijk',' LEEDS:  synthetic ')
    work.remember(db,SOURCE,'watch',item,'episode',known,'now')
    assert db.execute('SELECT title FROM regional_youtube_titles').fetchone()[0]=='LEEDS: synthetic'
    work.remember(db,SOURCE,'watch',row('bbbbbbbbbbb','Dundee'),'another',known,'now')
    work.remember(db,SOURCE,'watch',{**item,'channel_id':'UC'+'z'*22,'title':'Wrong'},'episode',known,'now')
    assert db.execute('SELECT count(*) FROM regional_youtube_titles').fetchone()[0]==1
    assert db.execute('SELECT title FROM regional_youtube_titles').fetchone()[0]=='LEEDS: synthetic'
    work.remember(db,SOURCE,'watch',{**item,'title':'Dundee: updated'},'episode',known,'later')
    assert db.execute('SELECT title,observed_utc FROM regional_youtube_titles').fetchone()==('Dundee: updated','later')


def test_enabled_feed_populates_readonly_worklist(owned_tmp,monkeypatch):
    from test_daemon import running
    inventory=owned_tmp/'fixture-feeds.json'
    inventory.write_text(json.dumps({'schema':'gobshite.regional-feeds.v1','feeds':{
        'street-fixture':{'source_id':SOURCE,
                          'url':'https://www.youtube.com/feeds/videos.xml?channel_id='+CHANNEL,
                          'access_evidence':'Synthetic feed metadata fixture for regression only'}}}),encoding='utf-8')
    monkeypatch.setenv('GOBSHITE_REGIONAL_FEEDS',str(inventory))
    monkeypatch.delenv('GOBSHITE_YOUTUBE_COLLECTION',raising=False)
    monkeypatch.delenv('GOBSHITE_YOUTUBE_PRIORITY',raising=False)
    with running(owned_tmp) as (client,service):
        service.regional.stop_event.set()
        service.regional.thread.join(10)
        service.regional.stop_event.clear()
        service.regional.fetch=lambda *args:([row('abcdefghijk','LEEDS: synthetic')],0)
        req=client.geezer_request
        base='/intake/regional'
        watch=req('POST',base+'/watches',data={'source_id':SOURCE,
                  'access_evidence':'Synthetic metadata only','feed_key':'street-fixture'})
        req('POST',base+'/watches/'+watch['id']+'/enable',data={'enabled':True})
        assert service.regional.poll(watch['id'])['status']=='ok'
        report=req('GET',base+'/street-interviews')
        assert report['candidate_count']==1
        assert report['rows'][0]['candidate_region']=='yorkshire'
        assert report['coverage_status']=='not-configured'
        assert not report['download_authorized']
        assert not client.jobs()['jobs']
        req('POST',base+'/watches/'+watch['id']+'/enable',data={'enabled':False})
        assert req('GET',base+'/street-interviews')['candidate_count']==0
