"""Offline publisher feed parsing, bounded refresh and worker integration."""
from datetime import datetime, timedelta, timezone
import json

import pytest

from gobshite import synthesis_programme_feed as feed
from gobshite import synthesis_programme_schedule as ps
from gobshite import synthesis_schedule as schedule
from test_synthesis_schedule import setup, write, counts, receiver_result


NOW=datetime(2026,12,29,12,tzinfo=timezone.utc)
BINDING={'url':'https://example.invalid/schedule.xml','adapter':'xmltv','channel':'fixture.fm'}
XML=b'''<?xml version="1.0" encoding="UTF-8"?>
<tv><channel id="fixture.fm"><display-name>Fixture</display-name></channel>
<programme channel="fixture.fm" start="20261229120000 +0100" stop="20261229140000 +0100">
<title>Fixture interview</title><category>Interview</category></programme>
<programme channel="other.fm" start="20261229110000 +0000" stop="20261229130000 +0000">
<title>Other station</title></programme></tv>'''


def test_xmltv_exact_channel_and_timezone():
    obj=feed.normalize(XML,'fixture',BINDING,NOW)
    row,=obj['programmes']
    assert row['title']=='Fixture interview'
    assert row['start_utc']=='2026-12-29T11:00:00+00:00'
    assert row['format']=='interview'
    assert ps.match(obj,'fixture',NOW.isoformat(),None)['status']=='scheduled-lead'
    with pytest.raises(ValueError,match='current'):
        feed.normalize(XML,'fixture',{**BINDING,'channel':'missing'},NOW)


def test_jsonld_exact_service_and_explicit_format():
    event={'@type':'BroadcastEvent','publishedOn':{'@id':'fixture.fm'},
        'startDate':'2026-12-29T11:00:00Z','endDate':'2026-12-29T13:00:00Z',
        'workPerformed':{'name':'Fixture programme','genre':'Lifestyle'}}
    html=('<html><script type="application/ld+json">'+json.dumps({'@graph':[event]})+
          '</script></html>').encode()
    obj=feed.normalize(html,'fixture',{**BINDING,'adapter':'json-ld'},NOW)
    assert obj['programmes'][0]['title']=='Fixture programme'
    assert obj['programmes'][0]['format'] is None
    with pytest.raises(ValueError,match='current'):
        feed.normalize(html,'fixture',{**BINDING,'adapter':'json-ld','channel':'other'},NOW)


def test_reject_unsafe_inputs():
    for url in ('http://example.invalid/a','https://user:secret@example.invalid/a',
                'https://example.invalid/a?token=x','https://example.invalid:81/a'):
        with pytest.raises(ValueError):
            feed.binding({**BINDING,'url':url})
    with pytest.raises(ValueError,match='entities'):
        feed.xmltv(b'<!DOCTYPE tv [<!ENTITY x "value">]><tv/>','fixture.fm')
    with pytest.raises(ValueError,match='bytes'):
        feed.normalize(b'x'*(feed.MAX_BYTES+1),'fixture',BINDING,NOW)
    with pytest.raises(ValueError,match='offset'):
        feed.xmltv(XML.replace(b' +0100',b''),'fixture.fm')


def test_cache_refresh_and_fresh_only_fallback(tmp_path):
    calls=[]
    def fetch(url,*,guard):
        guard()
        calls.append(url)
        return XML
    root=tmp_path/'publisher'
    first=feed.refresh(root,'fixture',BINDING,guard=lambda:None,now=NOW,fetcher=fetch)
    assert len(calls)==1
    assert feed.refresh(root,'fixture',BINDING,guard=lambda:None,
                        now=NOW+timedelta(hours=1),fetcher=fetch)==first
    assert len(calls)==1
    def broken(url,*,guard):
        calls.append(url)
        raise OSError('offline fixture')
    assert feed.refresh(root,'fixture',BINDING,guard=lambda:None,
                        now=NOW+timedelta(hours=7),fetcher=broken)==first
    assert feed.refresh(root,'fixture',BINDING,guard=lambda:None,
                        now=NOW+timedelta(days=1),fetcher=broken) is None
    assert len(calls)==3


def test_revocation_not_swallowed(tmp_path):
    active=[True]
    def guard():
        if not active[0]:
            raise PermissionError('revoked fixture')
    def fetch(url,*,guard):
        active[0]=False
        guard()
    with pytest.raises(PermissionError,match='revoked'):
        feed.refresh(tmp_path/'publisher','fixture',BINDING,
                     guard=guard,now=NOW,fetcher=fetch)


def test_feed_binding_and_default_worker_refresh(setup,monkeypatch):
    state,path,cfg,_,_=setup
    cfg['programme_schedule']=BINDING
    write(path,cfg)
    loaded=schedule.load(path,state)
    assert loaded['programme_cache']==state/'publisher-programmes'
    obj=feed.normalize(XML,'fixture',BINDING,NOW)
    seen=[]
    def refresh(root,source,binding,*,guard):
        guard()
        seen.append((root,source,binding))
        return obj
    monkeypatch.setattr(feed,'refresh',refresh)
    def receiver(source,url,**kwargs):
        assert kwargs['programme_schedule']==obj
        return receiver_result(windows=0)
    result=schedule.discover(loaded,receiver=receiver,provider_factory=lambda *a,**k:object(),
                             observer=lambda *a,**k:None)
    assert result['screened_blocks']==0
    assert seen==[(loaded['programme_cache'],'fixture',BINDING)]
