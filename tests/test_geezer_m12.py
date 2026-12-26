"""Offline platform contracts, real WAV bytes and live loopback job orchestration."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import wave

import pytest
from gobshite.social_extended import facebook_items, instagram_items, threads_items, tiktok_items, check_binding
from gobshite.geezer_media import MediaStore, open_locator, turn_params
from test_geezer_intake import ready, permission, registry, WATCH
from test_daemon import running
from test_geezers import NOM, CERT

DATE='2026-01-01T00:00:00Z'
ACCOUNT='123456'
HANDLE='fixture'


def test_meta_contracts(monkeypatch):
    for p in ('FACEBOOK','INSTAGRAM','THREADS'):
        monkeypatch.setenv('GOBSHITE_'+p+'_ALLOW_DISCOVERY','1')
        monkeypatch.setenv('GOBSHITE_'+p+'_ACCESS_TOKEN','fixture')
    monkeypatch.setenv('GOBSHITE_INSTAGRAM_BUSINESS_ID','100')
    published={'id':ACCOUNT+'_999','from':{'id':ACCOUNT},'is_published':True,'privacy':{'value':'EVERYONE'},'status_type':'added_video','permalink_url':'https://www.facebook.com/fixture/posts/999?tracking=discard','created_time':DATE}
    def facebook(host,path,token):
        assert host=='graph.facebook.com' and token=='fixture'
        return {'data':[published,{**published,'id':ACCOUNT+'_998','privacy':{'value':'SELF'}},{**published,'id':ACCOUNT+'_997','status_type':'shared_story'}]} if '/published_posts?' in path else {'id':ACCOUNT,'is_published':True}
    assert facebook_items(ACCOUNT,get=facebook)==[{'id':ACCOUNT+'_999','url':'https://www.facebook.com/fixture/posts/999','published':DATE,'public':True}]
    def instagram(host,path,token):
        assert host=='graph.facebook.com' and 'business_discovery' in path
        return {'business_discovery':{'id':ACCOUNT,'username':HANDLE,'media':{'data':[{'id':'42','permalink':'https://www.instagram.com/reel/Abc_1/','timestamp':DATE}]}}}
    assert instagram_items(ACCOUNT,HANDLE,get=instagram)[0]['id']=='42'
    with pytest.raises(PermissionError): instagram_items('99',HANDLE,get=instagram)
    thread={'id':'77','owner':{'id':ACCOUNT},'username':HANDLE,'permalink':'https://www.threads.com/@fixture/post/abc','timestamp':DATE,'is_quote_post':False}
    def threads(host,path,token):
        assert host=='graph.threads.com' and 'profile_posts' in path
        return {'data':[thread,{**thread,'id':'78','is_quote_post':True},{**thread,'id':'79','reposted_post':{'id':'66'}}]}
    assert [x['id'] for x in threads_items(ACCOUNT,HANDLE,get=threads)]==['77']
    with pytest.raises(PermissionError): threads_items('99',HANDLE,get=threads)
    monkeypatch.delenv('GOBSHITE_FACEBOOK_ALLOW_DISCOVERY')
    with pytest.raises(PermissionError): facebook_items(ACCOUNT,get=facebook)


def test_tiktok_creator_scoped_token(monkeypatch):
    account='fixture_open_id'; suffix=hashlib.sha256(account.encode()).hexdigest().upper()
    monkeypatch.setenv('GOBSHITE_TIKTOK_ALLOW_DISCOVERY','1')
    monkeypatch.setenv('GOBSHITE_TIKTOK_ACCESS_TOKEN_'+suffix,'fixture')
    calls=[]
    def get(host,path,token,**kwargs):
        assert host=='open.tiktokapis.com' and token=='fixture'; calls.append(path)
        if 'user/info' in path:
            return {'error':{'code':'ok'},'data':{'user':{'open_id':account,'profile_deep_link':'https://www.tiktok.com/@fixture'}}}
        assert kwargs['body']=={'max_count':20}
        return {'error':{'code':'ok'},'data':{'videos':[{'id':'123','create_time':1767225600,'share_url':'https://www.tiktok.com/@fixture/video/123?tracking=x','is_aigc':False},{'id':'124','is_aigc':True,'create_time':1767225600}]}}
    assert tiktok_items(account,HANDLE,get=get)==[{'id':'123','url':'https://www.tiktok.com/@fixture/video/123','published':'2026-01-01T00:00:00+00:00','public':True}]
    assert len(calls)==3
    with pytest.raises(PermissionError): tiktok_items('different',HANDLE,get=get)


def test_native_watch_poll(owned_tmp,monkeypatch):
    r,i=registry(owned_tmp)
    from gobshite.social_extended import FETCHERS
    monkeypatch.setitem(FETCHERS,'instagram-api',lambda a,h:[{'id':'42','url':'https://www.instagram.com/p/Abc/','published':DATE,'public':True}])
    params={**WATCH,'platform':'instagram','account_id':ACCOUNT,'account_handle':HANDLE,'profile_url':'https://www.instagram.com/fixture/','mode':'instagram-api','manifest_path':None,'interval_seconds':3600}
    with pytest.raises(ValueError): i.create(**{**params,'account_handle':'other'})
    w=i.create(**params); assert not w['enabled']; i.enable(w['id'],enabled=True)
    assert i.poll(w['id'])['added']==1
    assert i.items()['items'][0]['external_id']=='42'
    i.enable(w['id'],enabled=True); assert i.poll(w['id'])['added']==0


def make_asset(root,item_id):
    path=root/'fixture.wav'
    with wave.open(str(path),'wb') as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000); f.writeframes(b'\0\0'*16000)
    rec={'item_id':item_id,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'bytes':path.stat().st_size,'locator':{'path':str(path)},'access_evidence':'Synthetic authorised export'}
    inv=root/'approved.json'; inv.write_text(json.dumps({'schema':'gobshite.approved-media.v1','assets':{'fixture':rec}}),encoding='utf-8')
    model=root/'model'; model.mkdir()
    for name in ('model.bin','config.json','tokenizer.json'): (model/name).write_text('fixture',encoding='utf-8')
    return rec,inv


def turns(asset):
    return {'asset_id':asset,'asr_model':'model','dialect':'east-end-cockney','era':'contemporary','register':'street-pub','material_kind':'interview','turns':[
        {'start_ms':250,'end_ms':500,'speaker_confirmed':True,'attribution_evidence':'Reviewed synthetic turn one'},
        {'start_ms':1000,'end_ms':1500,'speaker_confirmed':True,'attribution_evidence':'Reviewed synthetic turn two'}]}


def test_media_acquisition_and_turn_batch(owned_tmp,monkeypatch):
    r,i,w,item=ready(owned_tmp); grant=permission(r,item); rec,inv=make_asset(owned_tmp,item['id'])
    monkeypatch.setenv('GOBSHITE_MEDIA_INVENTORY',str(inv))
    store=MediaStore(i); params={'asset_key':'fixture','item_id':item['id'],'grant_id':grant}
    with pytest.raises(PermissionError): store.acquire({**params,'grant_id':'bad'})
    with pytest.raises(ValueError): store.acquire(params,lookup=lambda _:{**rec,'sha256':'0'*64})
    asset=store.acquire(params); assert asset['frames']==16000 and 'locator' not in asset
    assert store.acquire(params)['id']==asset['id']
    assert MediaStore(i).list()==[asset]
    p=turns(asset['id']); p['turns'][1]['start_ms']=400
    with pytest.raises(ValueError): store.transcribe_turns(p,recognizer=lambda *_:pytest.fail('invalid ranges loaded'))
    p=turns(asset['id']); p['turns'][1]['speaker_confirmed']=False
    with pytest.raises(PermissionError): store.transcribe_turns(p,recognizer=lambda *_:pytest.fail('unconfirmed speaker loaded'))
    import gobshite.stemlab_audio as audio
    real=audio.analyse
    def fixture(path,output_dir,**kw):
        with wave.open(str(path),'rb') as f: duration=f.getnframes()/f.getframerate()
        return {'device':kw['device'],'vad_mode':kw['vad_mode'],'language':'en','segments':[{'text':'A proper palaver.','start':0,'end':duration,'words':[{'word':'palaver','start':0,'end':duration,'probability':.9}]}],'repetition_diagnostics':{}}
    monkeypatch.setattr(audio,'analyse',lambda *a,**k:real(*a,**k,analyser=fixture))
    result=store.transcribe_turns(turns(asset['id'])); assert result['accepted']==2
    samples=[r.sample(x['sample_id']) for x in result['results']]
    assert [s['record']['audio_analysis']['segments'][0]['start_seconds'] for s in samples]==[.25,1.0]
    assert all(s['record']['audio_analysis']['source_asset_sha256']==rec['sha256'] and s['status']=='pending' for s in samples)
    assert store.transcribe_turns(turns(asset['id']))==result
    r.revoke(grant)
    with pytest.raises(PermissionError): store.transcribe_turns(turns(asset['id']))
    store.delete(asset['id']); assert not list(store.root.glob('*.wav'))


def test_media_rejects_private_network_before_socket(monkeypatch):
    import socket
    monkeypatch.setattr(socket,'getaddrinfo',lambda *a,**k:[(0,0,0,'',('127.0.0.1',443))])
    with pytest.raises(PermissionError):
        with open_locator({'https_url':'https://public.example/source.wav'}): pytest.fail('private fetch')


def test_live_rest_media_job(owned_tmp,monkeypatch):
    with running(owned_tmp) as (client,svc):
        req=client.geezer_request
        req('POST',data=NOM); req('POST','/fixture/certifications',data=CERT)
        w=req('POST','/intake/watches',data=WATCH)
        from test_geezer_intake import manifest, POST
        manifest(owned_tmp,[POST]); req('POST','/intake/watches/'+w['id']+'/enable',data={'enabled':True}); req('POST','/intake/watches/'+w['id']+'/poll',data={})
        item=req('GET','/intake/items')['items'][0]; grant=permission(svc.geezers,item)
        rec,inv=make_asset(owned_tmp,item['id']); monkeypatch.setenv('GOBSHITE_MEDIA_INVENTORY',str(inv))
        job=client.submit('geezer-acquire-media',{'asset_key':'fixture','item_id':item['id'],'grant_id':grant})
        assert client.wait(job['id'],timeout=15,interval=.05)['status']=='succeeded'
        a=client.result(job['id'])['value']; assert a['sha256']==rec['sha256']
        assert req('GET','/intake/media')[0]['id']==a['id']
        import gobshite.geezer_transcribe as asr
        original=asr.transcribe
        monkeypatch.setattr(asr,'transcribe',lambda *a,**k:original(*a,**{**k,'recognizer':lambda *_:'A proper faff.'}))
        job=client.submit('geezer-transcribe-turns',turns(a['id']))
        assert client.wait(job['id'],timeout=15,interval=.05)['status']=='succeeded'
        assert client.result(job['id'])['value']['accepted']==2
        assert req('DELETE','/intake/media/'+a['id'])['status']=='deleted'
