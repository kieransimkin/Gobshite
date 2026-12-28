"""Real native PCM DSP and synthetic model-adapter contracts (no live models)."""
import hashlib
import math
from pathlib import Path
import shutil
import sys
from types import ModuleType

import pytest

from gobshite.synthesis_audio import Block, _write_wave, wav_info
from gobshite.synthesis_acoustics import (native_measurements, event_intervals,
                                          observe, pitch_observations, StemLabEventProvider)


def block(pcm, rate=44100, channels=1, start=123):
    return Block('fixture',rate,channels,start,start,start+len(pcm)//(2*channels),pcm)


def window(a,b,**changes):
    return {'start_sample':a,'end_sample':b,'frames':b-a,
            'events':{'Speech':.9,'Music':.01,'Singing':.02},**changes}


def test_exhaustive_waveform_measurements():
    np=pytest.importorskip('numpy')
    rate=48000
    t=np.arange(rate+123)/rate
    left=np.rint(16000*np.sin(2*np.pi*1000*t)).astype('<i2')
    right=np.rint(16000*np.sin(2*np.pi*12000*t)).astype('<i2')
    pcm=np.column_stack((left,right)); pcm[0,1]=32767
    b=block(pcm.astype('<i2').tobytes(),rate,2)
    rows=native_measurements(b)
    assert len(rows)==3 and rows[0]['start']==b.start and rows[-1]['end']==b.end
    assert all(a['end']==b['start'] for a,b in zip(rows,rows[1:]))
    assert rows[0]['clipped_frame_fraction']==pytest.approx(1/24000)
    lo,hi=rows[0]['channels']
    assert 950<lo['spectral_energy_99_hz']<1100
    assert 11900<hi['spectral_energy_99_hz']<12100
    assert lo['energy_fraction_above_8khz']<.01 and hi['energy_fraction_above_8khz']>.95


def test_stereo_cancellation_and_silence():
    np=pytest.importorskip('numpy')
    t=np.arange(24000)/24000
    a=np.rint(12000*np.sin(2*np.pi*1000*t)).astype('<i2')
    stereo=np.column_stack([a,-a]).astype('<i2')
    row=native_measurements(block(stereo.tobytes(),24000,2))[0]
    assert row['stereo_correlation']==pytest.approx(-1)
    assert row['channels'][0]['rms_dbfs']>-20
    quiet=native_measurements(block(bytes(48000),24000))[0]
    assert quiet['zero_frame_fraction']==1 and quiet['channels'][0]['spectral_energy_99_hz'] is None
    assert quiet['channels'][0]['energy_fraction_above_8khz'] is None


def test_event_clock_exact_44100_and_shared_edges():
    b=block(bytes(44100*2))
    rows=event_intervals(b,[window(0,8001),window(8001,16000)],16000)
    assert rows[0]['start']==b.start and rows[-1]['end']==b.end
    assert rows[0]['end']==rows[1]['start']==b.start+8001*44100//16000
    assert rows[0]['scores']['Music']==.01


@pytest.mark.parametrize('windows,frames', [
    ([window(0,7999),window(8000,16000)],16000),
    ([window(0,8001),window(8000,16000)],16000),
    ([window(0,15999)],16000),
    ([window(0,16000,events={'Speech':1,'Music':0,'Singing':float('nan')})],16000),
    ([window(0,16000,frames=1)],16000),
    ([window(0,15000)],15000),
])
def test_event_evidence_fail_closed(windows,frames):
    b=block(bytes(44100*2))
    with pytest.raises(ValueError):
        event_intervals(b,windows,frames)


def test_event_provider_model_pins(monkeypatch,tmp_path):
    from types import SimpleNamespace
    path=tmp_path/'event.json'; path.write_text('{}')
    f='a'*64
    state={'fingerprint':f}
    fixture=ModuleType('gobshite.radio_speech')
    fixture.load_config=lambda p: ({},state['fingerprint'])
    fixture.SpeechGate=lambda p,device: SimpleNamespace(fingerprint=state['fingerprint'],
        stemlab_version='fixture',config={'window_seconds':3},
        classifier=SimpleNamespace(score_windows=lambda s,window_seconds:[window(0,len(s))]))
    monkeypatch.setitem(sys.modules,'gobshite.radio_speech',fixture)
    with pytest.raises(ValueError,match='fingerprint'):
        StemLabEventProvider(path,device='cpu',expected_fingerprint='b'*64)
    provider=StemLabEventProvider(path,device='cpu',expected_fingerprint=f)
    rows,meta=provider.score([0]*16000)
    assert meta['model_fingerprint']==f and rows[0]['frames']==16000
    state['fingerprint']='c'*64
    with pytest.raises(ValueError,match='changed before'):
        provider.score([0]*16000)


def test_pitch_native_clock_and_missing_f0():
    b=block(bytes(44100*2))
    payload={'model':'swift_f0','frame_period_seconds':.016,'frames':2,'frames_data':[
        {'time':.016,'pitch_hz':220.,'confidence':.95,'loudness_db':-30.},
        {'time':.032,'pitch_hz':220.,'confidence':.1,'loudness_db':-30.}]}
    rows=pitch_observations(b,payload,16000)
    assert rows[0]['frame']==b.start+math.floor(.016*b.rate)
    assert rows[0]['f0_hz']==pytest.approx(220.)
    assert rows[1]['f0_hz'] is None


def test_observation_uses_separate_analysis_copy_and_no_approval(tmp_path):
    pytest.importorskip('numpy')
    b=block(bytes(44100*2))
    class Events:
        def score(self,signal):
            assert len(signal)==16000
            return [window(0,16000)],{'backend':'stemlab.speech_events','version':'fixture',
                                     'model_fingerprint':'a'*64,'device':'cpu'}
    def converter(source,dest,exe):
        assert wav_info(source)==(44100,1,44100)
        _write_wave(dest,bytes(32000),16000,1)
    report=observe(b,scratch_root=tmp_path,events=Events(),executable='fixture',converter=converter)
    assert report['native_pcm_sha256']==b.pcm_sha256
    assert report['events']['intervals'][0]['end']==b.end and report['pitch'] is None
    assert all(not report[k] for k in ('calibrated_quality_verified','diarization_verified',
                                      'independent_alignment_verified','training_eligible'))
    assert not list(tmp_path.iterdir())


def test_bad_analysis_clock_stops_before_detector(tmp_path):
    pytest.importorskip('numpy')
    b=block(bytes(44100*2))
    class Events:
        def score(self,signal):
            pytest.fail('Detector ran with invalid duration')
    def converter(source,dest,exe):
        _write_wave(dest,bytes(100),16000,1)
    with pytest.raises(ValueError,match='duration'):
        observe(b,scratch_root=tmp_path,events=Events(),executable='fixture',converter=converter)
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(shutil.which('ffmpeg') is None,reason='FFmpeg unavailable')
def test_real_analysis_copy_with_event_fixture(tmp_path):
    pytest.importorskip('numpy')
    b=block(bytes(44100*4),44100,2)
    class Events:
        def score(self,signal):
            assert len(signal)==16000
            return [window(0,len(signal))],{'backend':'stemlab.speech_events','version':'fixture',
                                          'model_fingerprint':'a'*64,'device':'cpu'}
    report=observe(b,scratch_root=tmp_path,events=Events())
    assert report['analysis']['frames']==16000 and report['events']['intervals'][0]['start']==b.start
    assert not list(tmp_path.iterdir())


def test_shared_analysis_copy_for_events_and_pitch(tmp_path,monkeypatch):
    pytest.importorskip('numpy')
    from gobshite import vocal_flourishes as vf
    b=block(bytes(44100*2))
    calls=[]
    def convert(source,dest,exe):
        calls.append('convert')
        _write_wave(dest,bytes(32000),16000,1)
    class Events:
        def score(self,signal):
            calls.append('events')
            return [window(0,len(signal))],{'backend':'stemlab.speech_events','version':'fixture',
                                          'model_fingerprint':'a'*64,'device':'cpu'}
    def local_pitch(path,output,*,rate,frames):
        calls.append('pitch')
        assert rate==16000 and frames==16000
        payload={'model':'swift_f0','frame_period_seconds':.016,'frames':1,'frames_data':[
            {'time':.016,'pitch_hz':220.,'confidence':.95,'loudness_db':-30.}]}
        return payload,{'stemlab_version':'fixture','backend_version':'fixture',
                        'crop_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                        'pitch_report_sha256':'a'*64}
    monkeypatch.setattr(vf,'local_pitch',local_pitch,raising=False)
    result=observe(b,scratch_root=tmp_path,events=Events(),pitch=True,
                   converter=convert,executable='fixture')
    assert calls==['convert','events','pitch']
    assert result['pitch']['provenance']['crop_sha256']==result['analysis']['wav_sha256']
    assert result['pitch']['frames'][0]['f0_hz']==pytest.approx(220.)
    assert not list(tmp_path.iterdir())


def test_pitch_mismatched_source_fails_closed(tmp_path,monkeypatch):
    pytest.importorskip('numpy')
    from gobshite import vocal_flourishes as vf
    b=block(bytes(44100*2))
    def convert(source,dest,exe):
        _write_wave(dest,bytes(32000),16000,1)
    monkeypatch.setattr(vf,'local_pitch',lambda *a,**kw: ({},{'crop_sha256':'wrong'}),raising=False)
    with pytest.raises(ValueError,match='pitch provenance'):
        observe(b,scratch_root=tmp_path,pitch=True,converter=convert,executable='fixture')
    assert not list(tmp_path.iterdir())
