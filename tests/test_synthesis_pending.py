"""Synthetic, native-PCM retention and grant lifecycle tests."""
from datetime import datetime, timezone
import json
import pytest

from gobshite import synthesis_schedule as schedule
from gobshite import synthesis_pending as pending
from gobshite import synthesis_qualification as q
from gobshite.synthesis_audio import Block
from gobshite.synthesis_stream import RECEIPT
from test_synthesis_schedule import setup, write, receiver_result, PIN


@pytest.fixture
def configured(setup):
    state,path,cfg,grant_path,grant=setup
    directory=state.parent.parent/'pending'
    directory.mkdir()
    cfg['retention']={'directory':str(directory),'max_clips':1,'max_bytes':1024**2,'ttl_seconds':60}
    write(path,cfg)
    loaded=schedule.load(path,state)
    return loaded,grant_path,grant


def sample(cfg,session='epoch',rate=24000):
    b=Block(session,rate,1,0,rate,4*rate,(b'\x01\x00'*rate)*5)
    grant=cfg['grant']
    stamp=datetime.now(timezone.utc).isoformat()
    receipt={'schema':RECEIPT,'source':q.source(b),'collection_permission_sha256':cfg['permission_sha256'],
             'training_eligible':False,'source_id':grant['source_id'],'stream_reference':grant['stream_reference'],
             'programme':grant['programme'],'publisher':'Fixture','source_reference':'https://example.invalid/station',
             'received_utc':stamp}
    context={'origin':{'source_id':grant['source_id'],'source_kind':'radio','publisher':'Fixture',
                       'reference':receipt['source_reference'],'received_utc':stamp,'capture_receipt_sha256':q.digest(receipt)},
             'claims':[{'field':'topic','value':'fixture conversation','status':'operator-reported',
                        'evidence':{'reference':'fixture','sha256':None},'interval':None}]}
    obs={'schema':'gobshite.synthesis-acoustic-evidence.v1','native_pcm_sha256':b.pcm_sha256,
         'session':b.session,'start':b.start,'end':b.end,'rate':b.rate,'channels':b.channels,
         'core_start':b.core_start,'core_end':b.core_end,'training_eligible':False,
         'events':{'provenance':{'model_fingerprint':PIN},'intervals':[
             {'start':b.start,'end':b.end,'scores':{'Speech':.99,'Music':.01,'Singing':.01}}]},
         'asr':{'words':[{'start':0,'end':1,'text':'outside'}, {'start':2*rate,'end':2*rate+1,'text':'inside'}]}}
    return b,receipt,context,obs


def queue(cfg):
    return pending.Pending(cfg['retention'],permission_provider=lambda:schedule._grant(cfg),permission_sha256=cfg['permission_sha256'])


def test_stage_exact_pcm_context_budget_idempotence(configured):
    cfg,_,_=configured
    spool=queue(cfg)
    b,r,c,o=sample(cfg)
    assert spool.stage(b,r,c,o,cfg)==1
    key=spool.pending()[0]
    body,pcm,expiry=spool.inspect(key)
    assert pcm==b.slice(b.core_start,b.core_end)
    assert body['capture']==r and body['context']['claims']==c['claims']
    assert body['observations']['asr']['words'][0]['text']=='inside'
    assert len(body['observations']['asr']['words'])==1
    assert not body['training_eligible'] and body['review']=='pending-discovery'
    assert spool.stage(b,r,c,o,cfg)==0 and spool.inspect(key)[2]==expiry
    assert queue(cfg).pending()==[key]
    assert spool.stage(*sample(cfg,'other'),cfg)==0
    assert spool.discard(key) and not spool.pending()


def test_expiry_and_revocation(configured,monkeypatch):
    cfg,grant_path,grant=configured
    spool=queue(cfg)
    assert spool.stage(*sample(cfg),cfg)==1
    key=spool.pending()[0]; _,_,expiry=spool.inspect(key)
    with monkeypatch.context() as m:
        m.setattr(pending.time,'time',lambda:expiry+1)
        assert spool.purge_expired()==1
        assert not spool.pending()
    assert spool.stage(*sample(cfg),cfg)==1
    key=spool.pending()[0]
    write(grant_path,{**grant,'revoked':True})
    with pytest.raises(PermissionError): spool.inspect(key)
    with pytest.raises(PermissionError): spool.pending()
    assert spool.discard_all()==1


def test_low_rate_and_music_no_retention(configured):
    cfg,_,_=configured
    spool=queue(cfg)
    assert spool.stage(*sample(cfg,rate=16000),cfg)==0
    b,r,c,o=sample(cfg)
    o['events']['intervals'][0]['scores']['Music']=.9
    assert spool.stage(b,r,c,o,cfg)==0
    assert not spool.pending()


def test_binding_context_and_separate_paths(configured):
    cfg,_,_=configured
    spool=queue(cfg)
    b,r,c,o=sample(cfg)
    c['origin']['publisher']='Other'
    with pytest.raises(ValueError,match='context'): spool.stage(b,r,c,o,cfg)
    with pytest.raises(PermissionError,match='another'): pending.Pending(cfg['retention'],permission_provider=lambda:{},permission_sha256='d'*64)
    raw=json.loads(cfg['config_path'].read_text());raw['retention']['directory']=str(cfg['scratch'])
    write(cfg['config_path'],raw)
    with pytest.raises(ValueError,match='separate'): schedule.load(cfg['config_path'],cfg['scratch'].parent/'workspace'/'.gobshite')


def test_discovery_optional_retention(configured):
    cfg,_,_=configured
    b,r,c,o=sample(cfg)
    def receive(*args,**kwargs):
        kwargs['on_block'](b,r,c)
        return receiver_result()
    result=schedule.discover(cfg,receiver=receive,provider_factory=lambda *a,**kw:object(),observer=lambda *a,**kw:o)
    assert result['retained_clips']==1 and result['speech_event_seconds']==3
    assert not result['training_authorized'] and len(queue(cfg).pending())==1


def test_byte_budget_and_rollback(configured, monkeypatch):
    cfg,_,_=configured
    spool=queue(cfg)
    # 3 seconds of 96 kHz stereo PCM alone exceeds the 1 MiB budget.
    b,r,c,o=sample(cfg,rate=96000)
    stereo=Block(b.session,b.rate,2,b.start,b.core_start,b.core_end,b.pcm*2)
    r['source']=q.source(stereo)
    c['origin']['capture_receipt_sha256']=q.digest(r)
    o.update(native_pcm_sha256=stereo.pcm_sha256,channels=2)
    assert spool.stage(stereo,r,c,o,cfg)==0
    assert not spool.pending()
    original=spool.active
    checks=[]
    def expire_before_commit():
        checks.append(None)
        if len(checks)==3:
            raise PermissionError('revoked during write')
        return original()
    with monkeypatch.context() as m:
        m.setattr(spool,'active',expire_before_commit)
        with pytest.raises(PermissionError): spool.stage(*sample(cfg),cfg)
    assert not spool.pending()


def event_sample(cfg, parts, *, session='epoch', rate=24000):
    """parts: (milliseconds, speech, music, singing), native synthetic PCM."""
    b,r,c,o=sample(cfg,session=session,rate=rate)
    cursor=0
    intervals=[]
    for ms,speech,music,singing in parts:
        end=cursor+rate*ms//1000
        intervals.append({'start':cursor,'end':end,
                          'scores':{'Speech':speech,'Music':music,'Singing':singing}})
        cursor=end
    b=Block(session,rate,1,0,0,cursor,b'\x01\x00'*cursor)
    r['source']=q.source(b)
    c['origin']['capture_receipt_sha256']=q.digest(r)
    o.update(native_pcm_sha256=b.pcm_sha256,session=session,start=0,end=cursor,
             core_start=0,core_end=cursor)
    o['events']['intervals']=intervals
    return b,r,c,o


def test_short_gap_recovers_speech_and_preserves_raw_scores(configured):
    cfg,_,_=configured
    b,r,c,o=event_sample(cfg,[(1600,.99,.01,.01),(200,.1,.01,.01),
                             (1600,.99,.01,.01)])
    assert pending.regions(b,o,cfg)==[(0,b.end)]
    assert schedule.screen(b,o,cfg)==pytest.approx((3.4,3.2))
    spool=queue(cfg)
    assert spool.stage(b,r,c,o,cfg)==1
    key,=spool.pending()
    body,pcm,_=spool.inspect(key)
    assert pcm==b.pcm
    assert body['observations']['events']['intervals']==o['events']['intervals']
    assert body['screen']['region_policy']==pending.REGION_POLICY
    assert not body['training_eligible']


@pytest.mark.parametrize('gap',[(401,.1,.01,.01),(200,.1,.9,.01),
                               (200,.1,.01,.9)])
def test_gap_duration_and_music_veto(configured,gap):
    cfg,_,_=configured
    b,_,_,o=event_sample(cfg,[(1600,.99,.01,.01),gap,(1600,.99,.01,.01)])
    assert pending.regions(b,o,cfg)==[]


def test_aggregate_gap_budget_and_minimum_actual_speech(configured):
    cfg,_,_=configured
    b,_,_,o=event_sample(cfg,[(1100,.99,.01,.01),(400,.1,.01,.01),
                             (1100,.99,.01,.01),(400,.1,.01,.01),
                             (1100,.99,.01,.01)])
    assert pending.regions(b,o,cfg)==[]
    b,_,_,o=event_sample(cfg,[(1400,.99,.01,.01),(200,.1,.01,.01),
                             (1400,.99,.01,.01)])
    assert pending.regions(b,o,cfg)==[]


def test_prefer_clean_segments_and_never_cross_core(configured):
    cfg,_,_=configured
    b,_,_,o=event_sample(cfg,[(3000,.99,.01,.01),(200,.1,.01,.01),
                             (3000,.99,.01,.01)])
    assert pending.regions(b,o,cfg)==[(0,3*b.rate),(3200*b.rate//1000,b.end)]
    core=Block(b.session,b.rate,b.channels,b.start,b.rate,b.end-b.rate,b.pcm)
    o.update(core_start=core.core_start,core_end=core.core_end)
    assert pending.regions(core,o,cfg)==[(core.core_start,core.core_end)]


def test_repeat_pcm_different_receipt_does_not_fill_queue(configured):
    cfg,_,_=configured
    cfg['retention']={**cfg['retention'],'max_clips':4}
    spool=queue(cfg)
    assert spool.stage(*sample(cfg,'first'),cfg)==1
    first,=spool.pending()
    original,_,expiry=spool.inspect(first)
    assert spool.stage(*sample(cfg,'repeat'),cfg)==0
    assert spool.pending()==[first]
    assert spool.inspect(first)[0]==original
    assert spool.inspect(first)[2]==expiry
    # Equal bytes at different native rates are not equivalent audio.
    long=event_sample(cfg,[(6000,.99,.01,.01)],session='long')
    faster=event_sample(cfg,[(3000,.99,.01,.01)],session='faster',rate=48000)
    assert long[0].pcm==faster[0].pcm
    assert spool.stage(*long,cfg)==1
    assert spool.stage(*faster,cfg)==1
    assert len(spool.pending())==3


def test_oversized_candidate_does_not_hide_later_smaller_candidate(configured):
    cfg,_,_=configured
    b,r,c,o=event_sample(cfg,[(6000,.99,.01,.01),(200,.1,.9,.01),
                             (3000,.99,.01,.01)],rate=96000)
    spool=queue(cfg)
    assert spool.stage(b,r,c,o,cfg)==1
    key,=spool.pending()
    body,pcm,_=spool.inspect(key)
    assert body['start']==6200*b.rate//1000
    assert body['end']==b.end
    assert pcm==b.slice(body['start'],body['end'])


def test_full_retention_never_receives_more_audio(configured, monkeypatch):
    cfg,_,_=configured
    spool=queue(cfg)
    assert spool.stage(*sample(cfg),cfg)==1
    assert spool.capacity()==(False,True)
    def forbidden(*args,**kwargs):
        pytest.fail('Full queue must not receive more audio or load screening models')
    result=schedule.discover(cfg,receiver=forbidden,provider_factory=forbidden,observer=forbidden)
    assert result['status']=='retention-full'
    assert result['screened_seconds']==0 and result['input_bytes']==0
    assert result['retained_clips']==0 and not result['training_authorized']


def test_full_retention_runs_only_local_analysis(configured,monkeypatch):
    from gobshite import synthesis_analysis_queue as analysis
    cfg,_,_=configured
    spool=queue(cfg)
    assert spool.stage(*sample(cfg),cfg)==1
    cfg={**cfg,'analysis':{'batch_limit':1}}
    provider=object()
    calls=[]
    def analyse(pending,config,event_provider):
        assert pending.path==spool.path and event_provider is provider
        calls.append('analysis')
        return 1
    monkeypatch.setattr(analysis,'run',analyse)
    def forbidden(*args,**kwargs):
        pytest.fail('Analysis-only run must not receive or screen new audio')
    result=schedule.discover(cfg,receiver=forbidden,provider_factory=lambda *a,**k:provider,
                             observer=forbidden)
    assert calls==['analysis']
    assert result['status']=='analysis-only' and result['analysed_clips']==1
    assert result['screened_seconds']==0 and result['retained_clips']==0
    with pytest.raises(ValueError):
        schedule.validate_result({**result,'connections':1},cfg)
    with pytest.raises(ValueError):
        schedule.validate_result({**result,'status':'retention-full'},cfg)
