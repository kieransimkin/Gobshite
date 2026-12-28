import pytest
pytest.importorskip('stemlab.speech_quality',reason='Requires released shared StemLab quality API')
from stemlab import speech_quality as sq
from gobshite.synthesis_audio import Block, _write_wave
from gobshite.synthesis_quality import evidence
from gobshite.synthesis_acoustics import observe


def meta():
    return dict(backend=sq.BACKEND,version='fixture',model_sha256='a'*64,
                device='cpu',hop_seconds=3,threads=2)


def rows(n):
    raw={'SIG':3.,'BAK':4.,'OVRL':3.}
    return [dict(start_sample=a,end_sample=b,raw=raw,mos=sq.estimates(raw)) for a,b in sq.bounds(n)]


def test_native_quality_binding_and_short_context():
    b=Block('session',44100,1,100,100,44200,bytes(44100*2))
    report=evidence(b,[],16000,meta(),'b'*64)
    assert report['status']=='insufficient-context' and not report['training_eligible']
    assert report['native_pcm_sha256']==b.pcm_sha256
    with pytest.raises(ValueError): evidence(b,[],16000,meta(),'bad')


def test_shared_quality_and_events_copy(tmp_path):
    pytest.importorskip('numpy')
    frames=160000; rate=44100
    b=Block('session',rate,1,100,100,100+rate*10,bytes(rate*10*2))
    calls=[]
    def convert(source,dest,exe):
        calls.append('convert'); _write_wave(dest,bytes(frames*2),16000,1)
    class Events:
        def score(self,signal):
            calls.append('events'); signal[:]=1
            return [dict(start_sample=0,end_sample=frames,frames=frames,
                        events={'Speech':.9,'Music':.02,'Singing':.01})],dict(
                        backend='stemlab.speech_events',version='fixture',model_fingerprint='c'*64,device='cpu')
    class Quality:
        def score(self,signal):
            calls.append('quality'); assert not signal.any()
            return rows(len(signal)),meta()
    report=observe(b,scratch_root=tmp_path,events=Events(),quality=Quality(),
                   executable='fixture',converter=convert,progress=lambda _:None)
    assert calls==['convert','events','quality'] and not list(tmp_path.iterdir())
    q=report['quality']; assert q['status']=='estimated'
    assert q['analysis_wav_sha256']==report['analysis']['wav_sha256']
    assert q['intervals'][0]['start']==b.start and q['intervals'][-1]['end']==b.end
    assert not q['calibrated_quality_verified'] and not report['training_eligible']
