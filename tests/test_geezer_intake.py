import json
import time
import wave
from datetime import datetime, timezone

import pytest

from gobshite.client import APIError
from gobshite.geezer_intake import Intake, profile_leads, yt_items
from gobshite.geezer_transcribe import transcribe
from gobshite.geezers import Registry, CHECKS, nominations
from gobshite.style import Style
from test_daemon import running
from test_geezers import NOM, CERT, REVIEW

CHANNEL='UC'+('A'*22)
VIDEO='a'*11
POST={'id':VIDEO,'url':'https://www.youtube.com/watch?v='+VIDEO,'published':'2026-01-01T00:00:00Z','public':True}
WATCH=dict(speaker='fixture',platform='youtube',account_id=CHANNEL,profile_url='https://www.youtube.com/channel/'+CHANNEL,
           official_public=True,ownership_evidence='Synthetic official publication channel',access_basis='Fixture feed authorised',
           mode='manifest',manifest_path='posts.json',interval_seconds=300)


def manifest(root, rows, account=CHANNEL):
    (root/'posts.json').write_text(json.dumps({'account_id':account,'items':rows}),encoding='utf-8')


def registry(root):
    r=Registry(root/'registry.sqlite'); r.nominate(**NOM); r.certify('fixture',**CERT)
    return r,Intake(r,root)


def permission(r,item,rights='consented'):
    return r.grant(speaker='fixture',source_key=item['id'],rights=rights,evidence='Synthetic permission for this source',reviewer='test',allow_training=True)['id']


def segment(grant):
    return dict(grant_id=grant,dialect='east-end-cockney',segment_id='range-1',era='contemporary',register='street-pub',
                material_kind='interview',attribution_evidence='Fixture speaker confirmed on this range',speaker_confirmed=True)


def ready(root):
    r,i=registry(root); w=i.create(**WATCH); manifest(root,[POST]); i.enable(w['id'],enabled=True)
    assert i.poll(w['id'])=={'status':'ok','found':1,'added':1}
    item=i.items()['items'][0]
    return r,i,w,item


def test_profile_catalog(owned_tmp):
    speakers={r['id'] for r in nominations()}
    rows=profile_leads()
    assert len(rows)==85
    assert all(r['speaker'] in speakers and not r['enabled'] and r['training_rights']=='unverified' for r in rows)
    assert any(r['speaker']=='arrdee' and r['platform']=='youtube' and r['account_id'] for r in rows)
    assert {r['platform'] for r in rows if r['speaker']=='billy-connolly'}=={'facebook'}


def test_manifest_discovery_dedup_and_fail_closed(owned_tmp):
    r,i,w,item=ready(owned_tmp)
    assert item['speaker']=='fixture' and item['id'].startswith('social-')
    assert set(item)=={'id','watch_id','external_id','url','published','discovered','speaker','platform'}
    assert i.poll(w['id'])['status']=='not-due'
    with pytest.raises(FileExistsError): i.create(**WATCH)
    with pytest.raises(PermissionError): i.create(**{**WATCH,'official_public':False})
    with pytest.raises(ValueError): i.create(**{**WATCH,'profile_url':'https://localhost/private'})
    with pytest.raises(ValueError): i.create(**{**WATCH,'manifest_path':'../outside'})
    i.enable(w['id'],enabled=True)
    assert i.poll(w['id'])['added']==0
    i.enable(w['id'],enabled=True); manifest(owned_tmp,[{**POST,'public':False}])
    assert i.poll(w['id'])['status']=='error' and len(i.items()['items'])==1
    i.enable(w['id'],enabled=True); manifest(owned_tmp,[POST],account='wrong')
    assert i.poll(w['id'])['status']=='error'
    i.enable(w['id'],enabled=False)
    with pytest.raises(PermissionError): i.poll(w['id'])
    assert Intake(Registry(r.path),owned_tmp).items()['items']==[item]


def test_feed_parser_and_poll(owned_tmp):
    xml=f'''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">
       <yt:channelId>{CHANNEL}</yt:channelId><entry><yt:channelId>{CHANNEL}</yt:channelId><yt:videoId>{VIDEO}</yt:videoId>
       <title>Not retained</title><published>{POST['published']}</published></entry></feed>'''.encode()
    assert yt_items(CHANNEL,xml)==[POST]
    with pytest.raises(ValueError): yt_items(CHANNEL,xml.replace(CHANNEL.encode(),b'wrong'))
    with pytest.raises(ValueError): yt_items(CHANNEL,b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'+xml)
    r,i=registry(owned_tmp); i.fetch=lambda channel: yt_items(channel,xml)
    w=i.create(**{**WATCH,'mode':'youtube-feed','manifest_path':None}); i.enable(w['id'],enabled=True)
    assert i.poll(w['id'])['added']==1
    assert i.items()['items'][0]['url']==POST['url']


def test_ingest_rights_attribution_and_audit(owned_tmp):
    r,i,w,item=ready(owned_tmp)
    with pytest.raises(PermissionError): i.ingest(item['id'],transcript='A proper faff.',**segment('bad'))
    g=permission(r,item); p=segment(g)
    with pytest.raises(PermissionError): i.ingest(item['id'],transcript='A proper faff.',**{**p,'speaker_confirmed':False})
    s=i.ingest(item['id'],transcript='A proper faff.',**p)
    assert s['status']=='pending'
    assert i.ingest(item['id'],transcript='A proper faff.',**p)['id']==s['id']
    batch=i.ingest_many([{'item_id':item['id'],'transcript':'A proper faff.',**p},{'item_id':item['id'],'transcript':'Bad',**{**p,'grant_id':'bad'}}])
    assert batch['accepted']==1 and batch['results'][0]['sample_id']==s['id'] and batch['results'][1]['status']=='blocked'
    assert POST['url'] in r.sample(s['id'])['record']['context']
    assert r.export(owned_tmp/'before.jsonl',kind='speech')['count']==0
    r.review(s['id'],**REVIEW)
    assert r.export(owned_tmp/'after.jsonl',kind='speech')['count']==1
    r.revoke(g)
    assert r.audit(owned_tmp/'after.jsonl',kind='speech')['invalid']==1
    g=permission(r,item,'documented-exception'); s=i.ingest(item['id'],transcript='This is a proper faff.',**{**segment(g),'segment_id':'range-2'})
    r.review(s['id'],**REVIEW,neutral_source='This is difficult.',neutral_rights='original',neutral_evidence='Fixture authored counterpart',style=Style(dialect='east-end-cockney').to_dict())
    assert r.export(owned_tmp/'research.jsonl',kind='speech')['count']==1
    assert json.loads((owned_tmp/'research.jsonl').read_text())['provenance']['rights']=='documented-exception'
    assert r.export(owned_tmp/'pairs.jsonl',kind='pairs')['count']==0


def test_local_asr_crop_and_precheck(owned_tmp):
    r,i,w,item=ready(owned_tmp); g=permission(r,item)
    (owned_tmp/'whisper').mkdir()
    with wave.open(str(owned_tmp/'input.wav'),'wb') as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000); f.writeframes(b'\0\0'*8000)
    calls=[]
    def recognizer(path,model,device):
        with wave.open(str(path),'rb') as f: assert f.getnframes()==4000
        assert model==owned_tmp/'whisper' and device=='cpu'
        calls.append(1); return 'This is a right old palaver.'
    p=dict(item_id=item['id'],audio='input.wav',asr_model='whisper',start_ms=250,end_ms=750,**segment(g))
    with pytest.raises(PermissionError): transcribe(i,{**p,'grant_id':'no'},recognizer=recognizer)
    assert not calls
    s=transcribe(i,p,recognizer=recognizer); assert calls==[1] and s['status']=='pending'
    assert '250–750 ms' in r.sample(s['id'])['record']['context']
    with pytest.raises(ValueError): transcribe(i,{**p,'end_ms':1500},recognizer=recognizer)


def test_http_monitor_and_restart(owned_tmp, monkeypatch):
    with running(owned_tmp) as (client,svc):
        req=client.geezer_request
        req('POST',data=NOM); req('POST','/fixture/certifications',data=CERT)
        assert req('GET','/intake/profiles',query={'speaker':'arrdee'})
        assert 'geezer-transcribe' in client.operations()['operations']
        client.upload('posts.json',json.dumps({'account_id':CHANNEL,'items':[POST]}).encode())
        w=req('POST','/intake/watches',data=WATCH); assert not w['enabled']
        req('POST','/intake/watches/'+w['id']+'/enable',data={'enabled':True})
        deadline=time.monotonic()+8
        while not (items:=req('GET','/intake/items')['items']) and time.monotonic()<deadline:
            time.sleep(.05)
        assert len(items)==1 and client.health()['status']=='ready'
        item=items[0]; grant=req('POST','/grants',data=dict(speaker='fixture',source_key=item['id'],rights='consented',evidence='Fixture permission',reviewer='test',allow_training=True))
        s=req('POST','/intake/items/'+item['id']+'/segments',data={'transcript':'A right old palaver.',**segment(grant['id'])})
        assert s['status']=='pending'
        # Run a real daemon job through WAV cropping and the registry, with only
        # the heavyweight recognition call substituted by a deterministic fixture.
        import gobshite.geezer_transcribe as asr
        real=asr.transcribe
        monkeypatch.setattr(asr,'transcribe',lambda intake,values: real(intake,values,recognizer=lambda *_:'Another right palaver.'))
        (owned_tmp/'whisper').mkdir()
        with wave.open(str(owned_tmp/'input.wav'),'wb') as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000); f.writeframes(b'\0\0'*8000)
        job=client.submit('geezer-transcribe',dict(item_id=item['id'],audio='input.wav',asr_model='whisper',start_ms=0,end_ms=500,**{**segment(grant['id']),'segment_id':'asr-range'}))
        assert client.wait(job['id'],timeout=15,interval=.05)['status']=='succeeded'
        assert client.result(job['id'])['value']['status']=='pending'
        req('POST','/intake/watches/'+w['id']+'/enable',data={'enabled':False})
        with pytest.raises(APIError) as e:
            req('POST','/intake/items/'+item['id']+'/segments',data={'transcript':'A right old palaver.',**segment(grant['id'])})
        assert e.value.status==403
    with running(owned_tmp) as (client,svc):
        assert not client.geezer_request('GET','/intake/watches')[0]['enabled']
        assert client.geezer_request('GET','/intake/items')['items']==[item]


def test_collocations_require_independent_eligible_speakers(owned_tmp):
    r,i,w,item=ready(owned_tmp)
    g=permission(r,item); a=i.ingest(item['id'],transcript='A right old palaver.',**segment(g)); r.review(a['id'],**REVIEW)
    assert not i.suggestions('east-end-cockney')
    r.nominate(**{**NOM,'id':'fixture2','name':'Second fixture volunteer'}); r.certify('fixture2',**CERT)
    w2=i.create(**{**WATCH,'speaker':'fixture2'}); i.enable(w2['id'],enabled=True); i.poll(w2['id'])
    b=i.items(speaker='fixture2')['items'][0]
    g2=r.grant(speaker='fixture2',source_key=b['id'],rights='consented',evidence='Fixture permission',reviewer='test',allow_training=True)['id']
    s=i.ingest(b['id'],transcript='A right old palaver again.',**segment(g2)); r.review(s['id'],**REVIEW)
    assert any(x['expression']=='right old palaver' and x['speakers']==2 for x in i.suggestions('east-end-cockney'))
    r.revoke(g2); assert not i.suggestions('east-end-cockney')
