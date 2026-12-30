"""Candidate acoustic contracts with synthetic PCM and substitute model scores."""
import copy
import hashlib
import shutil
import pytest
from gobshite import youtube_candidate_acoustics as ac
from gobshite import youtube_speaker_candidates as c
from gobshite import youtube_audio as audio
from gobshite import street_interviews as street
from gobshite.synthesis_audio import Block, wav_info

R=24000
PIN='a'*64


def fixture():
    pcm=bytes([17,2,33,3])*R*8
    b=Block('test',R,2,0,0,8*R,pcm)
    a,z=R+7,5*R+7
    row=dict(native_frames=[a,z],rate=R,channels=2,source_block_pcm_sha256=b.pcm_sha256,
             pcm_sha256=hashlib.sha256(b.slice(a,z)).hexdigest(),acoustic_qualified=False,
             review_required=True,training_authorized=False,multiple_strongest_places=False,
             evidence_priority=0,origin_claims=[dict(place='Liverpool',claim_kind=street.ORIGIN)])
    p=dict(schema=c.SCHEMA,rows=[row],training_authorized=False)
    return b,row,p


def observe(block,*,scratch_root,quality=None):
    return dict(schema='gobshite.synthesis-acoustic-evidence.v1',session=block.session,
        native_pcm_sha256=block.pcm_sha256,rate=block.rate,channels=block.channels,
        start=block.start,end=block.end,core_start=block.core_start,core_end=block.core_end,
        training_eligible=False,waveform=[{'start':block.start,'end':block.end}],quality=None)


class Scorer:
    fingerprint=PIN
    config={'dialects':{'scouse':'Liverpool','leeds':'Leeds'},'accent':{'model_id':'fixture'}}
    calls=0

    def score(self,wav,dialect):
        self.calls+=1
        assert wav_info(wav)==(16000,1,64000)
        return dict(dialect=dialect,speech_score=.95,accent_score=.7,model_id='fixture',model_revision=PIN)


def test_default_diagnostics(tmp_path):
    b,row,p=fixture()
    m=ac.measure(b,p,{}, {},scratch=tmp_path,observer=observe)
    r=m['rows'][0]
    assert r['candidate_sha256']==audio.digest(row) and r['pcm_sha256']==row['pcm_sha256']
    assert r['quality_status']=='not-configured' and r['accent']=={'status':'not-configured'}
    assert not r['acoustic_qualified'] and not r['training_authorized']


@pytest.mark.parametrize('change', ['hash','source','bounds','training','overlap'])
def test_invalid_candidates(change,tmp_path):
    b,row,p=fixture()
    if change=='hash':row['pcm_sha256']='0'*64
    elif change=='source':row['source_block_pcm_sha256']='0'*64
    elif change=='bounds':row['native_frames']=[0,R]
    elif change=='training':row['training_authorized']=True
    else:p['rows'].append(copy.deepcopy(row))
    with pytest.raises(ValueError):ac.measure(b,p,{}, {},scratch=tmp_path,observer=observe)


@pytest.mark.parametrize('change',['ambiguous','residence','unsupported'])
def test_no_inferred_dialect(change,tmp_path):
    b,row,p=fixture();scorer=Scorer()
    if change=='ambiguous':row['multiple_strongest_places']=True
    elif change=='residence':row['evidence_priority']=2
    else:row['origin_claims'][0]['place']='Norwich'
    assert ac.accent_evidence(ac.native_block(b,row),row,scorer,{'expected_fingerprint':PIN},tmp_path)=={'status':'unsupported-or-ambiguous-origin'}
    assert scorer.calls==0


@pytest.mark.skipif(not shutil.which('ffmpeg'),reason='FFmpeg unavailable')
def test_actual_ffmpeg_bound_model_input(tmp_path):
    b,row,p=fixture();scorer=Scorer()
    cfg={'candidate_analysis':{'accent':{'expected_fingerprint':PIN}}}
    r=ac.measure(b,p,cfg,{'accent':scorer},scratch=tmp_path,observer=observe)['rows'][0]
    assert r['accent']['status']=='hypothesis-scored' and r['accent']['score']['dialect']=='scouse'
    assert r['accent']['analysis_frames']==64000 and not r['accent']['accent_verified']
    assert not list(tmp_path.iterdir()) and scorer.calls==1


@pytest.mark.skipif(not shutil.which('ffmpeg'),reason='FFmpeg unavailable')
def test_bad_score_pin(tmp_path):
    b,row,p=fixture()
    class Bad(Scorer):
        def score(self,wav,dialect):return {**super().score(wav,dialect),'model_revision':'bad'}
    with pytest.raises(ValueError,match='provenance'):ac.accent_evidence(ac.native_block(b,row),row,Bad(),{'expected_fingerprint':PIN},tmp_path)
    assert not list(tmp_path.iterdir())


def test_quality_binding(tmp_path):
    b,row,p=fixture();block=ac.native_block(b,row);obs=observe(block,scratch_root=tmp_path)
    obs['analysis']={'wav_sha256':'b'*64,'frames':64000}
    obs['quality']=dict(schema='gobshite.synthesis-quality-evidence.v1',native_pcm_sha256=block.pcm_sha256,
        session=block.session,native_rate=block.rate,native_start=block.start,native_end=block.end,
        analysis_wav_sha256='b'*64,analysis_frames=64000,provenance={'model_sha256':'c'*64},
        status='insufficient-context',training_eligible=False,calibrated_quality_verified=False)
    ac.check_observation(block,obs,{'model_sha256':'c'*64})
    with pytest.raises(ValueError):ac.check_observation(block,obs,{'model_sha256':'d'*64})


def test_shared_native_waveform_default(tmp_path):
    pytest.importorskip('numpy')
    b,row,p=fixture()
    r=ac.measure(b,p,{}, {},scratch=tmp_path)['rows'][0]
    windows=r['observation']['waveform']
    assert windows[0]['start']==row['native_frames'][0]
    assert windows[-1]['end']==row['native_frames'][1]
    assert all(len(w['channels'])==2 for w in windows)
    assert not list(tmp_path.iterdir())


def test_provisioned_paths_are_protected(tmp_path):
    import json
    model=tmp_path/'quality.onnx';model.write_bytes(b'fixture')
    speech=tmp_path/'speech';speech.mkdir()
    accent=tmp_path/'accent';accent.mkdir()
    path=tmp_path/'acoustic.json';path.write_text(json.dumps({
        'speech':{'path':str(speech)},'accent':{'path':str(accent)}}),encoding='utf-8')
    cfg={'candidate_analysis':{'quality':{'model_path':str(model),'model_sha256':'b'*64,'runtime_version':'fixture'},
                              'accent':{'config':str(path),'expected_fingerprint':PIN}}}
    assert set(ac.protected_paths(cfg))=={model,path,speech,accent}
    cfg['candidate_analysis']['accent']['expected_fingerprint']='bad'
    with pytest.raises(ValueError):ac.protected_paths(cfg)
