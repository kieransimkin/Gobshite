import json
import sqlite3
from contextlib import closing

import pytest

from gobshite import youtube_data_api as api
from gobshite.regional_pipeline import FeedFailure, approved_feed_binding

CHANNEL='UC'+'a'*22
VIDEO='a'*11
KEY='fixture-key-not-a-real-secret-12345'


def response(method,params,credential):
    assert credential==KEY
    assert 'key' not in params
    if method=='channels':
        assert params['id']==CHANNEL
        return {'kind':'youtube#channelListResponse','items':[{'id':CHANNEL,'contentDetails':{'relatedPlaylists':{'uploads':'UU'+CHANNEL[2:]}}}]}
    if method=='playlistItems':
        assert params['playlistId']=='UU'+CHANNEL[2:]
        assert params['maxResults']==50
        return {'kind':'youtube#playlistItemListResponse','items':[{'contentDetails':{'videoId':VIDEO}}]}
    assert method=='videos' and params['id']==VIDEO
    return {'kind':'youtube#videoListResponse','items':[{'id':VIDEO,'snippet':{
        'channelId':CHANNEL,'title':'Synthetic spoken metadata only','publishedAt':'2026-12-30T09:00:00Z',
        'liveBroadcastContent':'none'},'status':{'privacyStatus':'public'}}]}


def test_exact_three_calls_and_expiring_cache(tmp_path,monkeypatch):
    monkeypatch.setenv(api.ENV,KEY)
    cache=api.Cache(tmp_path)
    calls=[]
    def request(method,params,credential):
        calls.append(method)
        return response(method,params,credential)
    monkeypatch.setattr(api,'request',request)
    rows,skipped=api.discover(CHANNEL,cache)
    assert calls==['channels','playlistItems','videos'] and skipped==0 and len(rows)==1
    stamp=api.time.time()
    assert cache.store('watch','source',rows,stamp)==1
    allowed={'watch':('source',CHANNEL)}
    result=cache.rows(allowed,stamp)
    assert result['quota_reserved_units']==3 and result['count']==1
    assert not result['recording_authorized'] and not result['training_authorized']
    assert cache.rows(allowed,stamp+api.TTL)['count']==0
    with closing(sqlite3.connect(cache.path)) as db:
        assert db.execute('SELECT COUNT(*) FROM metadata').fetchone()[0]==0
    assert KEY.encode() not in cache.path.read_bytes()


def test_wrong_channel_and_private_never_admitted(tmp_path,monkeypatch):
    monkeypatch.setenv(api.ENV,KEY)
    cache=api.Cache(tmp_path)
    def request(method,params,credential):
        out=response(method,params,credential)
        if method=='videos': out['items'][0]['snippet']['channelId']='UC'+'z'*22
        return out
    with pytest.raises(FeedFailure,match='identity-mismatch'):
        api.discover(CHANNEL,cache,requester=request)
    def private(method,params,credential):
        out=response(method,params,credential)
        if method=='videos': out['items'][0]['status']['privacyStatus']='private'
        return out
    assert api.discover(CHANNEL,cache,requester=private)==([],1)


def test_missing_key_no_request_and_pacific_day_budget(tmp_path,monkeypatch):
    cache=api.Cache(tmp_path)
    monkeypatch.delenv(api.ENV,raising=False)
    with pytest.raises(FeedFailure,match='key-missing-or-invalid'):
        api.discover(CHANNEL,cache,requester=lambda *a:pytest.fail('network forbidden'))
    stamp=api.time.time()
    _,reset=api.quota_day(stamp)
    for _ in range(api.DAILY_UNITS//api.REQUEST_UNITS): cache.reserve(stamp)
    with pytest.raises(FeedFailure,match='local-budget'):
        cache.reserve(stamp)
    cache.reserve(reset+1)
    assert cache.rows({},reset+1)['quota_reserved_units']==3


def test_live_scheduler_provider_cache_not_episode_or_training(owned_tmp,monkeypatch):
    from test_daemon import running
    source='hull-say-it-best'
    feed=owned_tmp/'feeds.json'
    row={'source_id':source,'url':'https://www.youtube.com/feeds/videos.xml?channel_id='+CHANNEL,
         'access_evidence':'Synthetic metadata fixture','metadata_provider':'youtube-data-api'}
    feed.write_text(json.dumps({'schema':'gobshite.regional-feeds.v1','feeds':{'fixture':row}}))
    monkeypatch.setenv('GOBSHITE_REGIONAL_FEEDS',str(feed))
    monkeypatch.setenv(api.ENV,KEY)
    calls=[]
    def request(method,params,credential):
        calls.append(method)
        return response(method,params,credential)
    monkeypatch.setattr(api,'request',request)
    with running(owned_tmp) as (client,service):
        p=service.regional
        p.stop_event.set();p.thread.join(10);p.stop_event.clear()
        watch=p.create(source_id=source,access_evidence='Fixture',feed_key='fixture',interval_seconds=900)
        p.enable(watch['id'],enabled=True)
        result=p.poll(watch['id'])
        assert result['status']=='ok' and result['api_metadata_added']==1 and result['episodes_added']==0
        assert calls==['channels','playlistItems','videos']
        data=client.geezer_request('GET','/intake/regional/youtube-api-metadata')
        assert data['count']==1 and not data['recording_authorized']
        status=client.geezer_request('GET','/intake/regional/status')
        assert status['episodes']==0 and status['youtube_api_metadata_count']==1
        assert status['youtube_api_quota_reserved_units']==3 and status['plans']=={}
        p.enable(watch['id'],enabled=False)
        assert p.api_metadata()['count']==0


def test_default_rss_unchanged_and_api_config_is_explicit(tmp_path,monkeypatch):
    path=tmp_path/'feeds.json'
    monkeypatch.setenv('GOBSHITE_REGIONAL_FEEDS',str(path))
    row={'source_id':'fixture','url':'https://www.youtube.com/feeds/videos.xml?channel_id='+CHANNEL,'access_evidence':'Fixture'}
    def write(**changes): path.write_text(json.dumps({'schema':'gobshite.regional-feeds.v1','feeds':{'fixture':{**row,**changes}}}))
    write()
    assert approved_feed_binding('fixture','fixture')[2]=='rss'
    write(metadata_provider='youtube-data-api')
    assert approved_feed_binding('fixture','fixture')[2]=='youtube-data-api'
    for changes in ({'metadata_provider':'invalid'}, {'metadata_provider':'youtube-data-api','archive_metadata':True},
                    {'metadata_provider':'youtube-data-api','url':'https://example.org/feed.xml'}):
        write(**changes)
        with pytest.raises(ValueError):
            approved_feed_binding('fixture','fixture')


def test_transport_header_no_key_in_url_and_no_redirect(monkeypatch):
    calls=[]
    class Response:
        status=200
        def __init__(self): self.payload=b'{"kind":"youtube#channelListResponse","items":[]}'
        def getheader(self,name,default=None):
            return 'application/json' if name=='Content-Type' else default
        def read1(self,size):
            data,self.payload=self.payload[:size],self.payload[size:]
            return data
    class Connection:
        def __init__(self,host,ip): assert host==api.HOST and ip=='8.8.8.8'
        def request(self,method,path,headers):
            calls.append((method,path,headers))
        def getresponse(self): return Response()
        def close(self): pass
    monkeypatch.setattr(api.socket,'getaddrinfo',lambda *a,**kw:[(None,None,None,None,('8.8.8.8',443))])
    monkeypatch.setattr(api,'PinnedHTTPS',Connection)
    assert api.request('channels',{'id':CHANNEL},KEY)['items']==[]
    method,path,headers=calls[0]
    assert method=='GET' and path.startswith('/youtube/v3/channels?')
    assert KEY not in path and headers['X-Goog-Api-Key']==KEY
    Response.status=302
    with pytest.raises(FeedFailure,match='http-302'):
        api.request('channels',{'id':CHANNEL},KEY)
    assert len(calls)==2


def test_actual_api_quota_cooldown_blocks_other_watch(owned_tmp,monkeypatch):
    from test_daemon import running
    feed=owned_tmp/'feeds.json'
    sources=['hull-say-it-best','cambridge-radio']
    feed.write_text(json.dumps({'schema':'gobshite.regional-feeds.v1','feeds':{
        str(i):{'source_id':source,'url':'https://www.youtube.com/feeds/videos.xml?channel_id='+CHANNEL,
                'access_evidence':'Synthetic metadata fixture','metadata_provider':'youtube-data-api'}
        for i,source in enumerate(sources)}}))
    monkeypatch.setenv('GOBSHITE_REGIONAL_FEEDS',str(feed))
    monkeypatch.setenv(api.ENV,KEY)
    calls=[]
    def quota(method,params,credential):
        calls.append(method)
        raise FeedFailure('youtube-api-quota-exhausted',7200)
    monkeypatch.setattr(api,'request',quota)
    with running(owned_tmp) as (client,service):
        p=service.regional
        p.stop_event.set();p.thread.join(10);p.stop_event.clear()
        ids=[]
        for i,source in enumerate(sources):
            w=p.create(source_id=source,access_evidence='Fixture',feed_key=str(i),interval_seconds=900)
            p.enable(w['id'],enabled=True);ids.append(w['id'])
        assert p.poll(ids[0])['reason']=='youtube-api-quota-exhausted'
        assert p.poll(ids[1])['status']=='provider-backoff'
        p.enable(ids[1],enabled=True)
        assert p.poll(ids[1])['status']=='provider-backoff'
        assert calls==['channels']
        backoff=client.geezer_request('GET','/intake/regional/status')['provider_backoff']
        assert backoff[0]['host']==api.HOST and backoff[0]['retry_after_seconds']==7200
