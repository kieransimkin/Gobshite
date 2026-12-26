import hashlib
import io
import json
import struct
import wave

import pytest

from gobshite.audio_clips import suggest
from gobshite.client import APIError, DaemonClient
from test_daemon import running
from test_geezers import NOM,CERT,GRANT
from gobshite.regional_pipeline import source_key


def make_wav(path):
    data=struct.pack('<'+'h'*24000,*((i%3000)-1500 for i in range(24000)))
    with wave.open(str(path),'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(8000);f.writeframes(data)
    return hashlib.sha256(path.read_bytes()).hexdigest(),data


def permission(sha,source='recording-1'):
    return dict(speaker='fixture',dialect='east-end-cockney',source_key=source,sha256=sha,start_ms=0,end_ms=3000,
                source_reference='https://example.org/fixture',rights='licensed-for-retention',evidence='Fixture rights',reviewer='test',attribution_evidence='Single synthetic speaker',allow_retention=True)


def test_manual_reference_only_clip_http_and_revocation(owned_tmp):
    sha,pcm=make_wav(owned_tmp/'fixture.wav')
    with running(owned_tmp) as (client,svc):
        req=client.geezer_request
        req('POST',data=NOM);req('POST','/fixture/certifications',data=CERT)
        grant=req('POST','/clips/grants',data=permission(sha)); assert grant['purpose'].startswith('reference-only')
        assert req('GET','/grants')==[]
        args=dict(grant_id=grant['id'],audio='fixture.wav',start_ms=500,end_ms=1500,label='vocal-flourish',note='Synthetic review')
        job=client.submit('audio-clip-capture',args)
        assert client.wait(job['id'],timeout=15,interval=.05)['status']=='succeeded'
        clip=client.result(job['id'])['value']['clips'][0]; ident=clip['id']
        assert clip['start_frame']==4000 and clip['end_frame']==12000 and clip['audio_training'] is False
        raw=req('GET','/clips/'+ident+'/audio')
        with wave.open(io.BytesIO(raw),'rb') as f:
            assert f.getframerate()==8000 and f.readframes(f.getnframes())==pcm[8000:24000]
        assert hashlib.sha256(raw).hexdigest()==clip['sha256']
        job=client.submit('audio-clip-capture',args); assert client.wait(job['id'],timeout=15,interval=.05)['status']=='succeeded'
        assert client.result(job['id'])['value']['clips'][0]['id']==ident
        with pytest.raises(APIError) as e:
            DaemonClient(port=client.port,token='x'*40).geezer_request('GET','/clips/'+ident+'/audio')
        assert e.value.status==401
        req('POST','/clips/'+ident+'/review',data={'expected_revision':0,'status':'approved','reviewer':'test','note':'Listened'})
        assert req('GET','/clips')['clips'][0]['status']=='approved'
    with running(owned_tmp) as (client,svc):
        req=client.geezer_request
        assert req('GET','/clips/'+ident+'/audio')==raw
        assert req('DELETE','/clips/grants/'+grant['id'])['purged']==1
        with pytest.raises(APIError): req('GET','/clips/'+ident+'/audio')
        assert not list(svc.clips.root.glob('*.wav'))


def timed_evidence(sha):
    return {'schema':'gobshite.stemlab-speech.v1','source_sample_rate':8000,'source_start_frame':0,'source_end_frame':24000,
            'source_asset_sha256':sha,'flags':[], 'segments':[{'words':[
                {'word':'on','start_seconds':.2,'end_seconds':.35,'probability':.95},
                {'word':'the','start_seconds':.36,'end_seconds':.45,'probability':.95},
                {'word':'blink','start_seconds':.46,'end_seconds':.8,'probability':.95},
                {'word':'mate','start_seconds':1.5,'end_seconds':1.8,'probability':.95},
                {'word':'mate','start_seconds':1.85,'end_seconds':2.1,'probability':.95}]}]}


def test_timing_candidates_and_bounds():
    e=timed_evidence('a'*64); rows=suggest(e,'east-end-cockney')
    assert any(r['label']=='colloquialism' and 'on the blink' in r['note'] for r in rows)
    assert any(r['label']=='repetition-candidate' for r in rows)
    assert all(0<=r['start_frame']<r['end_frame']<=24000 for r in rows)
    e['flags']=['decoder-repetition'];assert suggest(e,'east-end-cockney')==[]


@pytest.mark.parametrize("acoustic", ["disabled","fixture","unavailable"])
def test_regional_audio_auto_clips(owned_tmp,monkeypatch,acoustic):
    sha,_=make_wav(owned_tmp/'fixture.wav'); model=owned_tmp/'whisper';model.mkdir()
    url='https://example.org/episode/audio';source='east-london-radio';ep=source_key(source,url)
    import gobshite.stemlab_audio as audio
    def fake_analyse(path,model,device,**kwargs):
        with wave.open(str(path),'rb') as f: assert f.getnframes()==24000
        words=timed_evidence(sha)['segments'][0]['words']
        return {'device':'cpu','vad_mode':'speech','language':'en','repetition_diagnostics':{},'segments':[{'start':.2,'end':2.1,'text':'On the blink, mate, mate.', 'words':[{'word':w['word'],'start':w['start_seconds'],'end':w['end_seconds'],'probability':w['probability']} for w in words]}]},'fixture'
    monkeypatch.setattr(audio,'analyse',fake_analyse)
    from gobshite import vocal_flourishes as vf
    from test_vocal_flourishes import fake_pitch
    def no_pitch(*args,**kwargs):raise ImportError('fixture missing optional runtime')
    monkeypatch.setattr(vf,'local_pitch',fake_pitch if acoustic=='fixture' else no_pitch)
    with running(owned_tmp) as (client,svc):
        svc.regional.stop_event.set();svc.regional.thread.join(10);svc.regional.stop_event.clear()
        req=client.geezer_request
        req('POST','/clips/settings',data={'auto_acoustic':acoustic!='disabled'})
        req('POST',data=NOM);req('POST','/fixture/certifications',data=CERT)
        training=req('POST','/grants',data={**GRANT,'source_key':ep}); grant=req('POST','/clips/grants',data=permission(sha,ep))
        seg=dict(id='s1',speaker='fixture',dialect='east-end-cockney',grant_id=training['id'],era='contemporary',register='street-pub',material_kind='conversation',context='Fixture',attribution_evidence='Reviewed fixture',speaker_confirmed=True,audio=dict(path='fixture.wav',sha256=sha,start_ms=0,end_ms=3000,asr_model='whisper',clip_grant_id=grant['id']))
        (owned_tmp/'manifest.json').write_text(json.dumps({'schema':'gobshite.regional-manifest.v1','source_id':source,'episodes':[{'url':url,'published':'2026-12-25T09:00:00Z','segments':[seg]}]}),encoding='utf-8')
        w=svc.regional.create(source_id=source,access_evidence='Fixture',manifest_path='manifest.json',auto_ingest=True);svc.regional.enable(w['id'],enabled=True)
        assert svc.regional.poll(w['id'])['ready']==1
        job=svc.regional.schedule()['job_id'];status=client.wait(job,timeout=15,interval=.05);assert status['status']=='succeeded',status
        result=client.result(job)['value'];assert result['clip_status']=='captured',result
        assert result['acoustic_status']=={'fixture':'analysed','disabled':'disabled','unavailable':'blocked'}[acoustic],result
        if acoustic=='fixture':assert result['acoustic_candidates']>0
        if acoustic=='unavailable':assert result['acoustic_reason']=='ImportError'
        clips=req('GET','/clips',query={'sample_id':result['sample_id']})['clips'];assert clips and all(c['status']=='pending' for c in clips)
        assert req('POST','/export',data={'path':'speech.jsonl','kind':'speech'})['count']==0
        req('DELETE','/samples/'+result['sample_id']);assert req('POST','/clips/purge',data={})['purged']==len(clips)
        assert not list(svc.clips.root.glob('*.wav'))
