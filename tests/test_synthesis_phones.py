import pytest

np = pytest.importorskip("numpy")

from gobshite.synthesis_audio import Block, _write_wave
from gobshite.synthesis_phones import requests, evidence
from gobshite.synthesis_acoustics import observe


def block():
    return Block('source',44100,1,100,100,100+44100,bytes(88200))


PROVENANCE={'backend':'wav2vec2-phone-ctc','model_fingerprint':'a'*64,
            'transformers_version':'fixture','torch_version':'fixture','device':'cpu'}


class Phones:
    def score(self,signal,words):
        from stemlab.speech_phones import compare_words
        assert len(signal)==16000
        frames=1+(len(signal)-400)//320
        p=np.full((frames,3),.01)
        p[:,0]=.98
        p[8:15]=[.01,.98,.01]
        p[16:20]=[.01,.01,.98]
        return compare_words(np.log(p),('<pad>','a','t'),0,len(signal),words),PROVENANCE


def test_native_clock_and_shared_analysis_copy(tmp_path):
    pytest.importorskip('stemlab.speech_phones')
    b=block()
    words=[{'start':100+4410,'end':100+33075,'variants':[['a','t'],['a']]}]
    calls=[]
    def convert(src,dest,exe):
        calls.append(src)
        _write_wave(dest,bytes(32000),16000,1)
    report=observe(b,scratch_root=tmp_path,phones=Phones(),phone_words=words,
                   converter=convert,executable='fixture')
    assert len(calls)==1 and not list(tmp_path.iterdir())
    phones=report['phones']
    assert phones['native_pcm_sha256']==b.pcm_sha256
    assert phones['analysis_wav_sha256']==report['analysis']['wav_sha256']
    assert phones['words'][0]['best_hypothesis']==['a','t']
    assert not phones['pronunciation_verified'] and not phones['training_eligible']
    for v in phones['words'][0]['variants']:
        for p in v['intervals']:
            assert words[0]['start']<=p['start']<p['end']<=words[0]['end']


def test_missing_provider_and_invalid_clock(tmp_path):
    b=block()
    with pytest.raises(ValueError,match='both'):
        observe(b,scratch_root=tmp_path,phones=Phones())
    with pytest.raises(ValueError):
        requests(b,[{'start':99,'end':1000,'variants':[]}],16000)
    with pytest.raises(ValueError):
        requests(b,[{'start':100,'end':1000,'variants':[]}],15990)


def test_changed_result_is_rejected():
    pytest.importorskip('stemlab.speech_phones')
    b=block()
    words=[{'start':100+4410,'end':100+33075,'variants':[['a','t'],['a']]}]
    rows,p=Phones().score(np.zeros(16000),requests(b,words,16000))
    rows[0]['best_hypothesis']=['a']
    with pytest.raises(ValueError,match='inconsistent'):
        evidence(b,words,rows,16000,p,'a'*64)
