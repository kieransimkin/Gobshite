"""Synthetic local WAV and shared-analysis evidence contracts; no inference."""
import hashlib
import json
import wave

import pytest

from gobshite import youtube_audio as audio
from gobshite import youtube_stemlab as bridge
from gobshite import street_interviews as street
from gobshite.synthesis_audio import Block
from test_youtube_street_interviews import approved, fake_tools, fake_auditor


def observation(block, turns, *, flags=None):
    rate=block.rate
    expected={k:getattr(block,k) for k in
              ('session','rate','channels','start','end','core_start','core_end')}
    shared={'session':block.session,'native_pcm_sha256':block.pcm_sha256,
            'native_start':block.start,'native_end':block.end,'native_rate':rate,
            'analysis_wav_sha256':'b'*64,'analysis_frames':block.frames*16000//rate,
            'training_eligible':False}
    intervals=[]
    words=[]
    cursor=block.start
    for speaker,a,b,text in turns:
        if cursor<a:
            intervals.append(dict(start=cursor,end=a,activity='no-activity-detected',speakers=[]))
        intervals.append(dict(start=a,end=b,activity='single-cluster-detected',speakers=[speaker]))
        cursor=b
        tokens=text.split()
        for i,t in enumerate(tokens):
            words.append(dict(start=a+(b-a)*i//len(tokens),end=a+(b-a)*(i+1)//len(tokens),
                              text=t,confidence=.95,inside_core=True,touches_block_edge=False))
    if cursor<block.end:
        intervals.append(dict(start=cursor,end=block.end,activity='no-activity-detected',speakers=[]))
    return {**expected,'schema':'gobshite.synthesis-acoustic-evidence.v1',
            'native_pcm_sha256':block.pcm_sha256,'training_eligible':False,
            'analysis':{'wav_sha256':'b'*64,'frames':shared['analysis_frames'],'rate':16000},
            'asr':{**shared,'schema':'gobshite.synthesis-asr-evidence.v1','native_channels':block.channels,
                   'core_start':block.core_start,'core_end':block.core_end,'flags':flags or [],
                   'words':words,'model_fingerprint':'c'*64},
            'diarization':{**shared,'schema':'gobshite.synthesis-diarization.v1',
                           'cluster_scope':'block-only','speaker_identity_verified':False,'intervals':intervals}}


def example(block):
    r=block.rate
    return observation(block,[('host',r//2,r*3//2,'Where are you from?'),
                              ('guest',r*2,r*3,'Liverpool.')])


def test_source_bound_question_answer():
    b=Block('video',48000,1,0,0,192000,bytes(384000))
    chains,skipped=bridge.turn_chains(b,example(b))
    assert skipped==0 and len(chains)==1
    assert chains[0]==[
        dict(cluster='cluster-b0-1',start_ms=500,end_ms=1500,text='Where are you from?'),
        dict(cluster='cluster-b0-2',start_ms=2000,end_ms=3000,text='Liverpool.')]


@pytest.mark.parametrize('kind',['low-confidence','overlap','edge','flag'])
def test_unsafe_words_break_question_answer(kind):
    b=Block('video',48000,1,0,0,192000,bytes(384000))
    obs=example(b)
    if kind=='low-confidence':
        obs['asr']['words'][2]['confidence']=.3
    elif kind=='overlap':
        obs['diarization']['intervals'][1].update(activity='overlap-detected',speakers=['host','guest'])
    elif kind=='edge':
        obs['asr']['words'][3]['touches_block_edge']=True
    else:
        obs['asr']['flags']=['unmappable-word-timing']
    chains,skipped=bridge.turn_chains(b,obs)
    assert skipped>0
    assert not any(len(c)==2 and c[0]['text']=='Where are you from?' for c in chains)


@pytest.mark.parametrize('kind',['wrong-pcm','wrong-analysis','gap','bad-word-clock'])
def test_source_or_timing_mismatch_rejected(kind):
    b=Block('video',48000,1,0,0,192000,bytes(384000))
    obs=example(b)
    if kind=='wrong-pcm':
        obs['asr']['native_pcm_sha256']='0'*64
    elif kind=='wrong-analysis':
        obs['diarization']['analysis_wav_sha256']='0'*64
    elif kind=='gap':
        obs['diarization']['intervals'][1]['start']+=1
    else:
        obs['asr']['words'][1]['start']=obs['asr']['words'][0]['start']
    with pytest.raises(ValueError):
        bridge.turn_chains(b,obs)


def test_native_windows_preserve_tail_and_scope(tmp_path):
    rate=24000
    wav=tmp_path/'source.wav'
    frames=41*rate
    with wave.open(str(wav),'wb') as stream:
        stream.setparams((1,2,rate,0,'NONE','not compressed'))
        stream.writeframes(bytes(frames*2))
    receipt={'sample_rate':rate,'channels':1,'frames':frames,'video':{'id':'abcdefghijk'}}
    rows=list(bridge.blocks(wav,receipt,0,30))
    assert [(x.start,x.core_start,x.core_end,x.end) for x in rows]==[
        (0,0,20*rate,22*rate),(18*rate,20*rate,40*rate,41*rate),
        (38*rate,40*rate,41*rate,41*rate)]
    assert [x.core_start for x in bridge.blocks(wav,receipt,1,1)]==[20*rate]
    assert sum(x.core_end-x.core_start for x in rows)==frames
    a=observation(rows[0],[('local',rate,2*rate,'Where are you from?')])
    z=observation(rows[1],[('local',21*rate,22*rate,'Liverpool.')])
    assert bridge.turn_chains(rows[0],a)[0][0][0]['cluster'] != bridge.turn_chains(rows[1],z)[0][0][0]['cluster']


def test_private_bridge_bundle(approved,tmp_path):
    import sys
    plan_path,p=approved
    directory=tmp_path/'video'
    receipt=audio.acquire(plan_path,directory,plan_pin=audio.digest(p),
                          runner=fake_tools(p,[]),resolve_tool=lambda n:sys.executable,auditor=fake_auditor)
    model=tmp_path/'model';model.mkdir()
    seg=tmp_path/'seg.onnx';seg.write_bytes(b'fixture')
    emb=tmp_path/'emb.onnx';emb.write_bytes(b'fixture')
    scratch=tmp_path/'scratch';scratch.mkdir()
    cfg={'schema':bridge.CONFIG,'device':'cpu',
         'asr':{'model':str(model),'expected_fingerprint':'c'*64},
         'diarizer':{'segmentation':str(seg),'embedding':str(emb),
                     'segmentation_sha256':'d'*64,'embedding_sha256':'e'*64,'runtime_version':'fixture'}}
    cfg_path=tmp_path/'config.json'
    cfg_path.write_text(json.dumps(cfg),encoding='utf-8')
    output=tmp_path/'analysis'
    kwargs=dict(receipt_pin=audio.digest(receipt),plan_path=plan_path,plan_pin=audio.digest(p),
                config_path=cfg_path,config_pin=audio.digest(cfg),scratch=scratch,
                factory=lambda cfg:{},observer=lambda block,**kw:example(block))
    result=bridge.analyse(directory,output,**kwargs)
    assert result['next_block'] is None and not result['training_authorized']
    assert result['title_filming_location_lead']=='Leeds'
    row=result['blocks'][0]
    raw=(output/row['file']).read_bytes()
    assert hashlib.sha256(raw).hexdigest()==row['sha256']
    item=json.loads(raw)
    assert item['chains'][0]['report']['speaker_origin_leads'][0]['place']=='Liverpool'
    assert row['origin_leads']==1
    assert item['speaker_candidates']['rows']==[]
    (directory/'source.webm').write_bytes(b'changed')
    with pytest.raises(ValueError,match='media changed'):
        bridge.analyse(directory,tmp_path/'second',**kwargs)
    assert not (tmp_path/'second').exists()


def test_turn_does_not_bridge_intervening_speaker():
    b=Block('video',48000,1,0,0,192000,bytes(384000))
    obs=observation(b,[('guest',12000,84000,"I'm from Leeds")])
    words=obs['asr']['words']
    # All individual words remain in single-cluster regions, but a short
    # interjection in the gap must invalidate the combined origin turn.
    split=words[0]['end']
    words[1]['start']+=2400
    intervals=obs['diarization']['intervals']
    row=intervals[1]
    intervals[1:2]=[{**row,'end':split},
                    {**row,'start':split,'end':split+2400,'speakers':['other']},
                    {**row,'start':split+2400}]
    assert bridge.turn_chains(b,obs)[0]==[]


def test_origin_guided_candidates_from_verified_turns():
    from gobshite.youtube_speaker_candidates import propose
    rate=24000
    b=Block('video',rate,1,0,0,20*rate,bytes(40*rate))
    obs=observation(b,[('host',rate//2,rate*3//2,'Where are you from?'),
                       ('guest',2*rate,3*rate,'Leeds'),
                       ('host',4*rate,5*rate,'Tell me more'),
                       ('guest',6*rate,10*rate,'Here is some ordinary conversation')])
    chains,_=bridge.turn_chains(b,obs)
    receipt={'schema':audio.RECEIPT,'training_authorized':False,'review_required':True,
             'wav_sha256':'a'*64,'frames':20*rate,'sample_rate':rate,
             'video':{'title':'MANCHESTER: synthetic'}}
    pin=audio.digest(receipt)
    entries=[]
    for turns in chains:
        inv={'schema':street.TURNS,'receipt_sha256':pin,'wav_sha256':receipt['wav_sha256'],'turns':turns}
        entries.append({'inventory':inv,'report':street.leads(receipt,inv,receipt_pin=pin,turns_pin=audio.digest(inv))})
    result=propose(b,obs,entries,receipt_pin=pin)
    assert len(result['rows'])==1
    row=result['rows'][0]
    assert row['native_frames']==[6*rate,10*rate]
    assert row['origin_claims'][0]['place']=='Leeds'
    assert row['origin_claims'][0]['utterance_ms']==[2000,3000]
    assert not row['contains_origin_claim'] and not row['acoustic_qualified']
