"""Offline real integration seams: documented API response shapes and StemLab contract."""
import json
import wave
from pathlib import Path
from unittest.mock import patch

import pytest

from gobshite.geezer_intake import profile_coverage, Intake
from gobshite.geezer_pairs import PairProposals
from gobshite.geezer_transcribe import transcribe
from gobshite.social_connectors import bluesky_items, x_items
from gobshite.stemlab_audio import analyse, timing_evidence
from gobshite.style import TECHNIQUES
from gobshite.client import APIError
from test_geezer_intake import ready, permission, segment, WATCH, POST
from test_geezers import NOM, CERT, GRANT, REVIEW, args
from test_daemon import running

DID='did:plc:abcdefghijklmnopqrstuvwx'
ACCOUNT='123456789'
DATE='2026-01-01T12:00:00Z'


def bsky_post(rkey='post1', author=DID):
    return {'post':{'uri':'at://'+author+'/app.bsky.feed.post/'+rkey,'author':{'did':author},
                    'record':{'$type':'app.bsky.feed.post','createdAt':DATE,'text':'NOT RETAINED'}}}


def test_bluesky_native_poll_and_filters(owned_tmp):
    original=bsky_post(); quote=bsky_post('quote'); quote['post']['record']['embed']={'$type':'app.bsky.embed.record'}
    private=bsky_post('restricted'); private['post']['labels']=[{'val':'!no-unauthenticated'}]
    def get(host,path):
        assert host=='public.api.bsky.app' and 'posts_no_replies' in path
        return {'feed':[original,{**bsky_post('repost'),'reason':{}},quote,private,bsky_post('other',author='did:plc:zzzzzzzzzzzzzzzzzzzzzzzz')]}
    items=bluesky_items(DID,get=get)
    assert len(items)==1 and items[0]['id']=='post1' and 'NOT RETAINED' not in str(items)
    r,i,_,_=ready(owned_tmp)
    i.fetch_bluesky=lambda did:bluesky_items(did,get=get)
    w=i.create(**{**WATCH,'platform':'bluesky','account_id':DID,'profile_url':'https://bsky.app/profile/'+DID,'mode':'bluesky-api','manifest_path':None})
    i.enable(w['id'],enabled=True); assert i.poll(w['id'])['added']==1
    assert Intake(r,owned_tmp).items(watch_id=w['id'])['items'][0]['url']==items[0]['url']
    with pytest.raises(ValueError): bluesky_items('some.handle',get=get)
    with pytest.raises(ValueError): i.create(**{**WATCH,'platform':'bluesky','account_id':DID,'profile_url':'https://bsky.app/profile/wrong','mode':'bluesky-api','manifest_path':None})


def test_x_requires_billing_optin_and_public_account(monkeypatch):
    monkeypatch.delenv('GOBSHITE_X_ALLOW_BILLED_DISCOVERY',raising=False)
    monkeypatch.setenv('GOBSHITE_X_BEARER_TOKEN','fixture-token')
    calls=[]
    def get(host,path,token):
        calls.append(path)
        assert host=='api.x.com' and token=='fixture-token'
        if '/tweets?' not in path: return {'data':{'id':ACCOUNT,'protected':False}}
        return {'data':[{'id':'100','author_id':ACCOUNT,'created_at':DATE,'text':'NOT RETAINED'},
                        {'id':'101','author_id':ACCOUNT,'created_at':DATE,'referenced_posts':[{'type':'quoted'}]},
                        {'id':'102','author_id':ACCOUNT,'created_at':DATE,'community_id':'5'}]}
    with pytest.raises(PermissionError): x_items(ACCOUNT,get=get)
    assert not calls
    monkeypatch.setenv('GOBSHITE_X_ALLOW_BILLED_DISCOVERY','1')
    assert x_items(ACCOUNT,get=get)==[{'id':'100','url':'https://x.com/i/web/status/100','published':DATE,'public':True}]
    assert len(calls)==3
    with pytest.raises(PermissionError): x_items(ACCOUNT,get=lambda *_:{'data':{'id':ACCOUNT,'protected':True}})


def fake_analysis(path,output_dir,**options):
    assert options['language']=='en' and options['device']=='cpu' and options['condition_on_previous_text'] is False
    assert Path(options['whisper_model']).is_dir()
    with wave.open(str(path),'rb') as f: assert f.getnframes()==4000
    return {'device':'cpu','vad_mode':options['vad_mode'],'language':'en','segments':[{'text':'A right palaver.', 'start':0.05,'end':0.4,'words':[{'word':'palaver','start':0.2,'end':0.4,'probability':0.45}]}],
            'repetition_diagnostics':{'suspicious_decoder_repetition':True}}


def test_stemlab_real_crop_and_source_clock(owned_tmp,monkeypatch):
    r,i,w,item=ready(owned_tmp); grant=permission(r,item)
    model=owned_tmp/'whisper'; model.mkdir()
    for name in ('model.bin','config.json','tokenizer.json'): (model/name).write_text('fixture',encoding='utf-8')
    with wave.open(str(owned_tmp/'input.wav'),'wb') as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000); f.writeframes(b'\0\0'*8000)
    import gobshite.stemlab_audio as audio
    real=audio.analyse
    monkeypatch.setattr(audio,'analyse',lambda *a,**k:real(*a,**k,analyser=fake_analysis))
    p=dict(item_id=item['id'],audio='input.wav',asr_model='whisper',start_ms=250,end_ms=750,**segment(grant))
    sample=transcribe(i,p); record=r.sample(sample['id'])['record']
    assert record['transcript']=='A right palaver.'
    evidence=record['audio_analysis']; assert evidence['source_start_frame']==2000 and evidence['source_end_frame']==6000
    assert evidence['segments'][0]['words'][0]['start_seconds']==pytest.approx(.45)
    assert evidence['flags']==['decoder-repetition','low-word-confidence'] and sample['status']=='pending'
    assert transcribe(i,p)['id']==sample['id']
    r.delete(sample['id']); assert 'record' not in r.sample(sample['id'])


def teacher(messages):
    user=json.loads(messages[1]['content']); assert 'text' in user and 'techniques' in user
    return json.dumps({'neutral_source':'This plan is complicated.','techniques':{k:25 for k in TECHNIQUES}}),{'id':'fixture-model'}


def test_pair_proposal_rights_revision_and_erasure(owned_tmp):
    from gobshite.geezers import Registry
    r=Registry(owned_tmp/'registry.sqlite'); pairs=PairProposals(r)
    r.nominate(**NOM); r.certify('fixture',**CERT); g=r.grant(**GRANT); sample=r.ingest(**args(g)); sid=sample['id']
    with pytest.raises(FileExistsError): pairs.propose(sid,0,{},teacher)
    r.review(sid,**REVIEW)
    assert pairs.queue()['samples']==[{'id':sid,'revision':1,'dialect':'east-end-cockney'}]
    p=pairs.propose(sid,1,{},teacher); assert p['status']=='pending-human-review'
    assert pairs.propose(sid,1,{},lambda _:pytest.fail('Duplicate teacher call'))['status']=='existing'
    assert pairs.queue()['samples']==[]
    listed=pairs.list(sid); assert listed[0]['neutral_source']=='This plan is complicated.' and listed[0]['neutral_rights']=='unverified'
    assert r.export(owned_tmp/'before.jsonl',kind='pairs')['count']==0
    r.review(sid,**{**REVIEW,'expected_revision':1},neutral_source=listed[0]['neutral_source'],neutral_rights='original',neutral_evidence='Reviewed fixture',style=listed[0]['style'])
    assert pairs.list(sid)==[] and r.export(owned_tmp/'after.jsonl',kind='pairs')['count']==1
    r.revoke(g['id'])
    with pytest.raises(PermissionError): pairs.list(sid)
    r.delete(sid)
    with r.transaction() as db: assert db.execute('SELECT count(*) FROM geezer_pair_proposals').fetchone()[0]==0


def test_pair_job_live_rest(owned_tmp,monkeypatch):
    with running(owned_tmp) as (client,svc):
        req=client.geezer_request
        req('POST',data=NOM); req('POST','/fixture/certifications',data=CERT)
        g=req('POST','/grants',data=GRANT); s=req('POST','/samples',data=args(g)); req('POST','/samples/'+s['id']+'/review',data=REVIEW)
        monkeypatch.setattr(svc.session,'generate_messages',lambda settings,messages:teacher(messages))
        assert 'geezer-propose-pairs' in client.operations()['operations']
        assert req('GET','/intake/pair-queue',query={'dialect':'east-end-cockney'})['samples'][0]['id']==s['id']
        job=client.submit('geezer-propose-pairs',{'samples':[{'id':s['id'],'revision':1}]})
        assert client.wait(job['id'],timeout=15,interval=.05)['status']=='succeeded'
        result=client.result(job['id'])['value']; assert result['created']==1 and 'complicated' not in str(result)
        assert req('GET','/intake/pair-proposals',query={'sample_id':s['id']})[0]['status']=='pending-human-review'
        cov=req('GET','/intake/profile-coverage'); assert cov['nominees']==116 and cov['profiles']==85


def test_coverage_all_nominations():
    report=profile_coverage(); assert report['nominees']==116 and len(report['rows'])==116
    assert report['with_profile_leads']==31 and report['exact_links']==58
    assert report['with_exact_links']<report['nominees']
