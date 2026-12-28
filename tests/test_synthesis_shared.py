"""Shared-copy integration using synthetic ASR and phone responses."""
import json
from pathlib import Path

import pytest

from gobshite.synthesis_audio import Block, _write_wave
from gobshite.synthesis_acoustics import observe
from gobshite.synthesis_shared import PinnedASR, automatic_requests, load_lexicon, snapshot

LEXICON = Path(__file__).resolve().parents[1]/'examples'/'regional-phone-lexicon.json'


def setup(tmp_path):
    model = tmp_path/'model'
    model.mkdir()
    for name in ('model.bin','config.json','tokenizer.json'):
        (model/name).write_bytes(b'fixture')
    scratch=tmp_path/'scratch'
    scratch.mkdir()
    rate=24000
    b=Block('sample',rate,1,100,100,100+rate*3,bytes(rate*3*2))
    return b,model,scratch


def fake_asr(path,model,device,*,vad_mode):
    return {'device':device,'vad_mode':vad_mode,'language':'en',
            'repetition_diagnostics':{'suspicious_decoder_repetition':False},
            'segments':[{'start':.3,'end':2.5,'text':'Bath hello', 'words':[
                {'start':.4,'end':.9,'word':'Bath,','probability':.98},
                {'start':1.1,'end':1.8,'word':'hello','probability':.98}]}]},'fixture'


def test_shared_asr_events_and_phone_requests(tmp_path,monkeypatch):
    pytest.importorskip('numpy')
    pytest.importorskip('stemlab.speech_phones')
    from gobshite import stemlab_audio
    from stemlab.speech_phones import compare_words
    import numpy as np
    b,model,scratch=setup(tmp_path)
    monkeypatch.setattr(stemlab_audio,'analyse',fake_asr)
    calls=[]
    def convert(src,dest,exe):
        calls.append('convert')
        _write_wave(dest,bytes(3*16000*2),16000,1)
    class Events:
        def score(self,signal):
            calls.append('events')
            return [{'start_sample':0,'end_sample':len(signal),'frames':len(signal),
                     'events':{'Speech':.9,'Music':.01,'Singing':.01}}],{
                         'backend':'stemlab.speech_events','version':'fixture','model_fingerprint':'b'*64,'device':'cpu'}
    class Phones:
        def score(self,signal,words):
            calls.append('phones')
            assert words[0]['variants']==[['b','æ','θ'],['b','a','θ'],['b','ɑː','θ']]
            assert words[1]['variants']==[]
            labels=('<pad>','b','æ','θ','a','ɑː')
            p=np.full((1+(len(signal)-400)//320,len(labels)),1/len(labels))
            return compare_words(np.log(p),labels,0,len(signal),words),{
                'backend':'wav2vec2-phone-ctc','model_fingerprint':'a'*64,
                'transformers_version':'fixture','torch_version':'fixture','device':'cpu'}
    report=observe(b,scratch_root=scratch,asr=PinnedASR(model,device='cpu',expected_fingerprint=snapshot(model)),
                   events=Events(),phones=Phones(),lexicon=LEXICON,converter=convert,executable='fixture')
    assert calls==['convert','events','phones']
    assert report['asr']['analysis_wav_sha256']==report['phones']['analysis_wav_sha256']==report['analysis']['wav_sha256']
    assert report['phone_request']['known']==report['phone_request']['unknown']==1
    assert report['phones']['words'][1]['status']=='unknown'
    assert not report['training_eligible'] and not list(scratch.iterdir())


def test_snapshot_change_rejected(tmp_path,monkeypatch):
    pytest.importorskip('numpy')
    from gobshite import stemlab_audio
    b,model,scratch=setup(tmp_path)
    pin=snapshot(model)
    def changing(*args,**kwargs):
        (model/'model.bin').write_bytes(b'changed')
        return fake_asr(*args,**kwargs)
    monkeypatch.setattr(stemlab_audio,'analyse',changing)
    def convert(src,dest,exe):
        _write_wave(dest,bytes(3*16000*2),16000,1)
    with pytest.raises(ValueError,match='changed during'):
        observe(b,scratch_root=scratch,asr=PinnedASR(model,device='cpu',expected_fingerprint=pin),
                converter=convert,executable='fixture')
    assert not list(scratch.iterdir())


def test_lexicon_and_ambiguous_windows(tmp_path):
    b,_,_=setup(tmp_path)
    dictionary,digest=load_lexicon(LEXICON)
    assert ('p','ʊ','t') in dictionary['putt'] and len(digest)==64
    data=json.loads(LEXICON.read_text(encoding='utf-8'))
    data['words']['bath']['sources']=['missing']
    bad=tmp_path/'bad.json'
    bad.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='source reference'):
        load_lexicon(bad)
    word={'start':b.start+10000,'end':b.start+22000,'text':'Bath',
          'inside_core':True,'touches_block_edge':False,'confidence':.99}
    receipt={'native_pcm_sha256':b.pcm_sha256,'session':b.session,'native_start':b.start,'native_end':b.end,
             'flags':[],'words':[word,dict(word)]}
    requests,status=automatic_requests(b,receipt,LEXICON)
    assert not requests and status['status']=='ambiguous-word-clock'
    receipt['flags']=['decoder-repetition']
    requests,status=automatic_requests(b,receipt,LEXICON)
    assert not requests and status['status']=='asr-flagged'
    receipt['native_pcm_sha256']='0'*64
    with pytest.raises(ValueError,match='source block'):
        automatic_requests(b,receipt,LEXICON)
