"""Native StemLab-format pitch evidence; no weights/network needed for fixtures."""
import hashlib
import io
import math
import wave

import pytest

from gobshite import vocal_flourishes as vf
from test_audio_clips import make_wav, permission, timed_evidence
from test_daemon import running, done
from test_geezers import NOM, CERT


def pitch_payload(seconds=3, *, constant=False, unvoiced=False):
    rows=[]
    for n in range(math.ceil(seconds/vf.PERIOD)):
        t=n*vf.PERIOD
        # Deterministic synthetic rise and sustained high pitch/level.
        pitch=110 if constant else 110*2**(min(1,max(0,(t-.65)/.8)))
        rows.append({'time':t,'pitch_hz':pitch,'confidence':.2 if unvoiced else .98,
                     'loudness_db':-35 if constant or t<1.45 else -22})
    return {'model':'swift_f0','frame_period_seconds':vf.PERIOD,'frames':len(rows),'frames_data':rows}


def fake_pitch(path, output, *, rate, frames):
    with wave.open(str(path),'rb') as f:
        assert f.getframerate()==rate and f.getnframes()==frames
    return pitch_payload(frames/rate),{'stemlab_version':'fixture','backend_version':'fixture',
                'crop_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'pitch_report_sha256':'a'*64}


def test_relative_detection_and_bounds():
    provenance={'backend_version':'fixture'}
    result=vf.detect(pitch_payload(),provenance,rate=8000,start_frame=8000,end_frame=32000)
    assert result['voiced_frames']>150 and result['frames']>150
    obs=[o for c in result['candidates'] for o in c['acoustic_observations']]
    assert any(o['label']=='pitch-rise-candidate' and o['measurements']['change_semitones']>=5 for o in obs)
    assert all(8000<=c['start_frame']<c['end_frame']<=32000 for c in result['candidates'])
    assert all(c['start_frame']<=o['event_start_frame']<o['event_end_frame']<=c['end_frame'] for c in result['candidates'] for o in c['acoustic_observations'])
    assert not vf.detect(pitch_payload(constant=True),provenance,rate=8000,start_frame=0,end_frame=24000)['candidates']
    assert not vf.detect(pitch_payload(unvoiced=True),provenance,rate=8000,start_frame=0,end_frame=24000)['candidates']
    bad=pitch_payload();bad['frames_data'][2]['time']=bad['frames_data'][1]['time']
    with pytest.raises(ValueError):vf.detect(bad,provenance,rate=8000,start_frame=0,end_frame=24000)


def test_voiced_gaps_require_reliable_alignment():
    evidence=timed_evidence('a'*64)
    result=vf.detect(pitch_payload(constant=True),{},rate=8000,start_frame=0,end_frame=24000,evidence=evidence)
    assert result['word_gap_analysis']
    assert any(o['label']=='untranscribed-voicing-candidate' for c in result['candidates'] for o in c['acoustic_observations'])
    evidence['flags']=['decoder-repetition']
    assert not vf.detect(pitch_payload(constant=True),{},rate=8000,start_frame=0,end_frame=24000,evidence=evidence)['candidates']
    assert not vf.detect(pitch_payload(constant=True),{},rate=8000,start_frame=0,end_frame=24000)['word_gap_analysis']


def test_reference_only_job_preserves_original_pcm_and_permission(owned_tmp,monkeypatch):
    sha,pcm=make_wav(owned_tmp/'fixture.wav')
    monkeypatch.setattr(vf,'local_pitch',fake_pitch)
    with running(owned_tmp) as (client,svc):
        req=client.geezer_request
        assert not req('GET','/clips/settings')['auto_acoustic']
        req('POST','/clips/settings',data={'auto_acoustic':True})
        req('POST',data=NOM);req('POST','/fixture/certifications',data=CERT)
        grant=req('POST','/clips/grants',data=permission(sha))
        p=dict(grant_id=grant['id'],audio='fixture.wav',start_ms=100,end_ms=3000)
        result=done(client,'audio-clip-analyse',p)
        assert result['clips'] and result['acoustic_candidates']
        assert not req('GET','/samples')['samples']
        for c in result['clips']:
            assert c['sample_id'] is None and c['audio_training'] is False
            assert c['status']=='pending' and c['acoustic_observations']
            assert 800<=c['start_frame']<c['end_frame']<=24000
            with wave.open(io.BytesIO(req('GET','/clips/'+c['id']+'/audio')),'rb') as f:
                assert f.readframes(f.getnframes())==pcm[c['start_frame']*2:c['end_frame']*2]
        again=done(client,'audio-clip-analyse',p)
        assert [c['id'] for c in again['clips']]==[c['id'] for c in result['clips']]
        calls=[]
        monkeypatch.setattr(vf,'local_pitch',lambda *a,**kw:calls.append(a))
        job=client.submit('audio-clip-analyse',{**p,'end_ms':3100})
        assert client.wait(job['id'],timeout=10,interval=.05)['status']=='failed' and not calls
        req('DELETE','/clips/grants/'+grant['id'])
        job=client.submit('audio-clip-analyse',p)
        assert client.wait(job['id'],timeout=10,interval=.05)['status']=='failed' and not calls
    with running(owned_tmp) as (client,svc):
        assert client.geezer_request('GET','/clips/settings')['auto_acoustic']
        assert not list(svc.clips.root.glob('*.wav'))
