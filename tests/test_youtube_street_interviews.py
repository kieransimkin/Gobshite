"""Offline contracts for approved YouTube acquisition and origin review.

No real downloader requests or participant recordings in these fixtures.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import wave

import pytest

from gobshite import youtube_audio as audio
from gobshite import street_interviews as street


@pytest.fixture
def approved(tmp_path):
    path=tmp_path/'plan.json'
    p={'schema':audio.SCHEMA,'video_id':'abcdefghijk',
       'channel_id':'UCu5UrSeeXBxjh6ik7Y2SUPA',
       'access_evidence_sha256':'a'*64,'allow_download':True,
       'expires_utc':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
       'max_duration_seconds':60,'max_encoded_bytes':1024*1024}
    path.write_text(json.dumps(p),encoding='utf-8')
    return path,p


def info(p):
    return {'id':p['video_id'],'channel_id':p['channel_id'],'availability':'public',
            'live_status':'not_live','protocol':'https','vcodec':'none','acodec':'opus',
            'ext':'webm','duration':4,'title':'LEEDS - Synthetic street interview',
            'format_id':'251','upload_date':'20261230','url':'private fixture URL'}


def fake_tools(p, calls, mutate=None):
    def run(argv,directory,*,guard,budget,stdout=None,timeout=600):
        guard()
        calls.append(argv)
        if '--dump-single-json' in argv:
            stdout.write_text(json.dumps(info(p)),encoding='utf-8')
        elif '--write-info-json' in argv:
            doc=info(p)
            if mutate:
                mutate(doc)
            (directory/'source.info.json').write_text(json.dumps(doc),encoding='utf-8')
            (directory/'source.webm').write_bytes(b'synthetic encoded fixture')
        elif '-show_entries' in argv:
            stdout.write_text(json.dumps({'streams':[{'codec_type':'audio',
                'sample_rate':'48000','channels':1}]}),encoding='utf-8')
        else:
            assert '-ar' not in argv and '-ac' not in argv
            with wave.open(str(directory/'source.wav'),'wb') as stream:
                stream.setparams((1,2,48000,0,'NONE','not compressed'))
                stream.writeframes(bytes(4*48000*2))
    return run




def fake_auditor(source,wav,receipt,scratch,guard,*,executable):
    """Synthetic tool contract; no real presentation audit in mocked fixtures."""
    from gobshite import youtube_presentation_clock as clock
    guard()
    return {'schema':clock.SCHEMA,'receipt_sha256':audio.digest(receipt),
            'pcm_sha256':receipt['pcm_sha256'],'sample_rate':receipt['sample_rate'],
            'frames':receipt['frames'],'decoded_frame_count':1,
            'segments':[{'pcm_start':0,'pcm_end':receipt['frames'],'pts_start':0}],
            'ffmpeg_launcher_sha256':audio.file_sha(Path(executable)),
            'clock':'local-ffmpeg-decoded-audio-pts',
            'time_base':clock.rational(1,receipt['sample_rate']),
            'original_video_playback_alignment_verified':False,'training_authorized':False}

def test_local_acquisition_contract(approved,tmp_path):
    path,p=approved
    calls=[]
    out=tmp_path/'bundle'
    result=audio.acquire(path,out,plan_pin=audio.digest(p),
                         runner=fake_tools(p,calls),resolve_tool=lambda n:sys.executable,auditor=fake_auditor)
    assert result['sample_rate']==48000 and result['frames']==192000
    assert result['video']['title']=='LEEDS - Synthetic street interview'
    assert result['source_sha256']==audio.file_sha(out/'source.webm')
    assert result['wav_sha256']==audio.file_sha(out/'source.wav')
    assert set(x.name for x in out.iterdir())=={'receipt.json','source.webm','source.wav'}
    assert not result['training_authorized'] and result['review_required']
    assert 'url' not in result['video']
    for argv in calls[:2]:
        assert '--no-playlist' in argv and '--ignore-config' in argv
        assert '--no-cookies-from-browser' in argv and '--no-remote-components' in argv
        assert argv[-1]=='https://www.youtube.com/watch?v=abcdefghijk'
    assert len(calls)==4
    from gobshite.youtube_source_clock import position
    assert position(result,[48000,96000])['local_presentation']['runs']==[[48000,96000,48000]]


@pytest.mark.parametrize('changes',[
    {'channel_id':'UC'+'z'*22}, {'live_status':'is_live'},
    {'availability':'private'}, {'duration':61}, {'format_id':'251/140'},
    {'title':'Changed title'},
])
def test_changed_download_metadata_cleans_output(approved,tmp_path,changes):
    path,p=approved
    out=tmp_path/'bundle'
    with pytest.raises(ValueError):
        audio.acquire(path,out,plan_pin=audio.digest(p),
                      runner=fake_tools(p,[],lambda doc:doc.update(changes)),
                      resolve_tool=lambda n:sys.executable)
    assert not out.exists()


def test_expiry_pin_and_invalid_video_id(approved,tmp_path):
    path,p=approved
    with pytest.raises(ValueError):
        audio.plan(path,'0'*64)
    p['expires_utc']=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
    path.write_text(json.dumps(p),encoding='utf-8')
    with pytest.raises(PermissionError):
        audio.plan(path,audio.digest(p))
    p['video_id']='https://elsewhere.invalid/'
    path.write_text(json.dumps(p),encoding='utf-8')
    with pytest.raises(ValueError):
        audio.plan(path,audio.digest(p))


def test_origin_leads_separate_location_and_speaker():
    receipt={'schema':audio.RECEIPT,'training_authorized':False,
             'review_required':True,'wav_sha256':'a'*64,'frames':48000*60,
             'sample_rate':48000,'video':{'title':'MANCHESTER: synthetic interview'}}
    pin=audio.digest(receipt)
    def turn(cluster,start,end,text):
        return dict(cluster='cluster-'+cluster,start_ms=start,end_ms=end,text=text)
    turns={'schema':street.TURNS,'receipt_sha256':pin,'wav_sha256':'a'*64,
           'turns':[turn('host',0,1000,'Where are you from?'),
                    turn('guest',1200,2000,'Liverpool.'),
                    turn('guest',3000,4000,"I’m living in Manchester."),
                    turn('host',5000,6000,'Where did you grow up?'),
                    turn('guest',6500,7500,'Leeds'),
                    turn('guest',8000,9000,"I'm not from Dundee"),
                    turn('guest',10000,11000,'I was born in Hull'),
                    turn('host',12000,13000,'Where are you from?'),
                    turn('host',14000,15000,'Belfast'),
                    turn('host',16000,17000,'Where are you from?'),
                    turn('guest',25000,26000,'Derry')]}
    report=street.leads(receipt,turns,receipt_pin=pin,turns_pin=audio.digest(turns))
    assert report['title_filming_location_lead']=='Manchester'
    claims=report['speaker_origin_leads']
    assert [(r['claim_kind'],r['place']) for r in claims]==[
        ('self-reported-origin','Liverpool'),('self-reported-residence','Manchester'),
        ('self-reported-upbringing','Leeds'),('self-reported-birthplace','Hull')]
    assert all(r['cluster']=='cluster-guest' and r['review_required'] for r in claims)
    assert claims[0]['question_ms']==[0,1000] and claims[0]['utterance_ms']==[1200,2000]
    assert not report['accent_verified'] and not report['training_authorized']


@pytest.mark.parametrize('title,place',[
    ('DUNDEE- synthetic','Dundee'), ('ELLESMERE PORT - synthetic','Ellesmere Port'),
    ('Stoke-on-Trent: synthetic','Stoke-on-Trent'),('A visit to Leeds','None'),
    ('Unknown City: synthetic','None')])
def test_title_prefix_only(title,place):
    assert street.title_place(title)==(None if place=='None' else place)


def test_verified_channels_are_feed_candidates():
    from gobshite.collection_setup import feed_candidates
    rows=feed_candidates().values()
    assert {r['source_id'] for r in rows}>={'billy-moore-street-interviews','charles-veitch-street-interviews'}


E='explicit-first-person'
Q='elicited-short-answer'
O,B,U,R=street.ORIGIN,street.BIRTH,street.UPBRINGING,street.RESIDENCE


@pytest.mark.parametrize('utterance,question,expected',[
    ("I'm from Leeds",None,[(O,'Leeds',E)]),
    ("Originally, I'm from Liverpool",None,[(O,'Liverpool',E)]),
    ("I'm from Leeds originally",None,[(O,'Leeds',E)]),
    ("Well, I’m originally from Leeds",None,[(O,'Leeds',E)]),
    ("I was born and bred in Dundee",None,[(B,'Dundee',E),(U,'Dundee',E)]),
    ("I was born and raised in Belfast",None,[(B,'Belfast',E),(U,'Belfast',E)]),
    ("I'm from Leeds but I live in Manchester now",None,[(O,'Leeds',E),(R,'Manchester',E)]),
    ("I was born in Hull and I grew up in Leeds but I'm living in Brighton now",None,
        [(B,'Hull',E),(U,'Leeds',E),(R,'Brighton',E)]),
    ("Yeah, Liverpool, but I live in Manchester now",O,[(O,'Liverpool',Q),(R,'Manchester',E)]),
    ("Originally from Cardiff",O,[(O,'Cardiff',Q)]),
    ("In Norwich now",R,[(R,'Norwich',Q)]),
    ("I've lived in Leeds all my life",None,[(R,'Leeds',E)]),
    ("I'm not from Leeds",None,[]),
    ("My dad is from Leeds",None,[]),
    ("I said I'm from Leeds",None,[]),
    ("I'm from Leeds but I was joking",None,[]),
    ("I'm from Leeds but not Manchester",None,[]),
    ("Leeds or Manchester",O,[]),
    ("Yeah",O,[]),
    ("Leeds",None,[]),
    ("Originally Leeds",R,[]),
    ("From Leeds",R,[]),
    ("In Leeds",O,[]),
    ("I'm from Newcastle",None,[]),
    ("I'm from Leeds and I live in Hull and I was born in Dundee and I grew up in Belfast",None,[]),
])
def test_conversational_claim_grammar(utterance,question,expected):
    assert street.extract_claims(street.normal(utterance),question)==expected


def test_compound_claims_keep_speaker_and_question_provenance():
    receipt={'schema':audio.RECEIPT,'training_authorized':False,
             'review_required':True,'wav_sha256':'a'*64,'frames':48000*60,
             'sample_rate':48000,'video':{'title':'MANCHESTER: synthetic'}}
    pin=audio.digest(receipt)
    def turn(cluster,start,end,text):
        return dict(cluster='cluster-'+cluster,start_ms=start,end_ms=end,text=text)
    turns={'schema':street.TURNS,'receipt_sha256':pin,'wav_sha256':receipt['wav_sha256'],
           'turns':[turn('host',0,1000,'Where you from?'),
                    turn('guest',1200,3000,'Leeds, but I live in Manchester now.'),
                    turn('guest',4000,5000,"I'm from Hull?"),
                    turn('guest',6000,8000,'I was born and bred in Dundee.'),
                    turn('host',9000,10000,'Where do you live?'),
                    turn('other',16000,17000,'Cardiff')]}
    report=street.leads(receipt,turns,receipt_pin=pin,turns_pin=audio.digest(turns))
    assert report['extractor_policy']==street.ORIGIN_POLICY
    assert report['title_filming_location_lead']=='Manchester'
    claims=report['speaker_origin_leads']
    assert [(c['claim_kind'],c['place'],c['question_ms']) for c in claims]==[
        (O,'Leeds',[0,1000]),(R,'Manchester',None),(B,'Dundee',None),(U,'Dundee',None)]
    assert all(c['cluster']=='cluster-guest' and c['review_required'] for c in claims)
    assert claims[0]['utterance_ms']==claims[1]['utterance_ms']==[1200,3000]
    assert not report['accent_verified'] and not report['training_authorized']


def test_expanded_channels_are_feed_candidates():
    from gobshite.collection_setup import feed_candidates
    expected={'easy-english-street-interviews','central-club-community-interviews',
              'talk-norwich-city-interviews','belfast-live-vox-pops'}
    assert {r['source_id'] for r in feed_candidates().values()}>=expected


def test_acquisition_keeps_explicit_unavailable_presentation(approved,tmp_path):
    from gobshite.youtube_source_clock import position
    path,p=approved
    def unavailable(*args,**kwargs):
        raise RuntimeError('synthetic unsupported decoder')
    result=audio.acquire(path,tmp_path/'bundle',plan_pin=audio.digest(p),
                         runner=fake_tools(p,[]),resolve_tool=lambda n:sys.executable,auditor=unavailable)
    assert position(result,[0,48000])['local_presentation']=={'status':'unavailable','reason':'RuntimeError'}
    assert not result['training_authorized']


def test_acquisition_audit_interruption_not_swallowed(approved,tmp_path):
    path,p=approved
    def cancelled(*args,**kwargs):
        raise InterruptedError('synthetic cancellation')
    out=tmp_path/'bundle'
    with pytest.raises(InterruptedError):
        audio.acquire(path,out,plan_pin=audio.digest(p),runner=fake_tools(p,[]),
                      resolve_tool=lambda n:sys.executable,auditor=cancelled)
    assert not out.exists()


def test_new_football_interview_sources_are_metadata_only_feed_candidates():
    from gobshite.collection_setup import feed_candidates
    from gobshite.regional_sources import catalogue
    expected={'magpie-channel-fan-interviews':'UCzbwOixfdDkOEl4c2Gy1Xow',
              'john-sinclair-fan-interviews':'UCX4taOkYtmAuNYNC-MMIYPg'}
    sources={r['id']:r for r in catalogue()['sources']}
    feeds=list(feed_candidates().values())
    for key,channel in expected.items():
        assert sources[key]['enabled'] is False
        assert sources[key]['training_rights']=='unverified'
        assert any(r['source_id']==key and r['url'].endswith('channel_id='+channel) for r in feeds)
