"""Synthetic pair classification and exact prepared-WAV binding checks."""
import hashlib
import wave

import pytest

from gobshite import pending_speech_reuse as reuse


class Fake:
    PROTOCOL=reuse.reuse.PROTOCOL
    def __init__(self):
        self.calls=[]
    def fingerprint(self,pcm,rate,channels):
        assert (rate,channels)==(16000,1)
        return pcm
    def compare(self,left,right):
        self.calls.append((left,right))
        if {left,right}=={b'a',b'b'}:
            return {'status':'suspected-reuse'}
        if {left,right}=={b'b',b'c'}:
            return {'status':'inconclusive'}
        return {'status':'no-match-detected'}


def row(key,*,source=None,pcm=None,passed=True):
    return (dict(source=source or key,pcm=pcm or key,passed=passed,frames=16000),
            key.encode())


def test_full_pair_accounting_and_precedence():
    api=Fake()
    result=reuse.screen([row('a'),row('b'),row('c'),row('d',passed=False)],api)
    assert result['comparisons']==len(api.calls)==6
    assert result['counts']=={'suspected-reuse':1,'no-match-detected':4,'inconclusive':1}
    assert result['pending']['suspected_pending']==2
    assert result['pending']['inconclusive_pending']==1
    assert result['pending']['held_acoustic']==1
    assert result['pending']['no_match_pending']==0
    assert result['requires_human_review']
    assert not result['independence_verified'] and not result['training_eligible']


def test_exact_collisions_skip_comparator():
    api=Fake()
    result=reuse.screen([row('a'),row('b',pcm='a'),row('c',source='a')],api)
    assert len(api.calls)==1
    assert result['counts']['suspected-reuse']==2
    assert {f['basis'] for f in result['findings']}>={'exact-pcm','exact-source'}
    assert result['pending']['suspected_pending']==3


@pytest.mark.parametrize('count',[0,1,72])
def test_budget_refuses_partial_audit(count):
    with pytest.raises(ValueError,match='Bound complete'):
        reuse.screen([row('a')]*count,Fake())


def test_no_match_is_not_independence():
    result=reuse.screen([row('c'),row('d')],Fake())
    assert result['pending']['no_match_pending']==2
    assert not result['independence_verified']


def test_unknown_status_refused():
    api=Fake()
    api.compare=lambda *a:{'status':'unknown'}
    with pytest.raises(ValueError,match='Unknown'):
        reuse.screen([row('c'),row('d')],api)


def test_wav_pin_and_native_clock(tmp_path):
    ident='a'*24
    path=tmp_path/(ident+'.wav')
    pcm=bytes(32000)
    with wave.open(str(path),'wb') as stream:
        stream.setparams((1,2,16000,16000,'NONE',''))
        stream.writeframes(pcm)
    record=dict(id=ident,wav=path.name,rate=16000,
                wav_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    info=dict(frames=16000,pcm=hashlib.sha256(pcm).hexdigest())
    assert reuse.read_pcm(tmp_path,record,info)==pcm
    with pytest.raises(ValueError,match='PCM changed'):
        reuse.read_pcm(tmp_path,record,{**info,'pcm':'b'*64})
    with pytest.raises(ValueError,match='clock differs'):
        reuse.read_pcm(tmp_path,record,{**info,'frames':16001})
    path.write_bytes(b'changed')
    with pytest.raises(ValueError,match='WAV changed'):
        reuse.read_pcm(tmp_path,record,info)
