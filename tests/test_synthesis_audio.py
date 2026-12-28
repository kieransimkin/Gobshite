"""Native audio clocks, bounded buffers and offline analysis-copy tests."""
import shutil
import struct
import subprocess
import wave
from pathlib import Path

import pytest

from gobshite.synthesis_audio import (Block, NativeBuffer, analyse_block, analysis_copy,
                                      blocks_from_wav, decode_native, wav_info, _write_wave)


def pcm(frames, channels=2):
    # Distinct deterministic interleaved samples, allowing exact slice assertions.
    return b''.join(struct.pack('<h', (i % 20000)-10000) for i in range(frames*channels))


def test_native_ring_context_and_exact_slice():
    rate=24000
    buf=NativeBuffer('first',rate,2,core_seconds=2,context_seconds=1,capacity_seconds=5,first_frame=100)
    raw=pcm(5*rate)
    buf.append(raw[:3*rate*4],start_frame=100)
    first=buf.pop_ready()
    assert (first.start,first.core_start,first.core_end,first.end)==(100,100,100+2*rate,100+3*rate)
    assert buf.pop_ready() is None
    buf.append(raw[3*rate*4:],start_frame=100+3*rate)
    second=buf.pop_ready()
    assert (second.start,second.core_start,second.core_end,second.end)==(100+rate,100+2*rate,100+4*rate,100+5*rate)
    assert second.slice(100+2*rate,100+4*rate)==raw[2*rate*4:4*rate*4]
    assert first.slice(100+rate,100+3*rate)==second.slice(100+rate,100+3*rate)
    assert buf.uncommitted_frames==rate
    assert buf.pop_ready() is None


def test_discontinuity_and_overflow_not_silent():
    b=NativeBuffer('epoch',8000,1,core_seconds=1,context_seconds=1,capacity_seconds=3)
    with pytest.raises(ValueError,match='discontinuity'):
        b.append(b'\0\0',start_frame=1)
    with pytest.raises(ValueError,match='complete'):
        b.append(b'\0',start_frame=0)
    with pytest.raises(BufferError):
        b.append(bytes(3*8000*2+2),start_frame=0)
    assert b.next_input==0
    b.append(bytes(16000),start_frame=0)
    assert b.pop_ready() is None
    assert NativeBuffer('new-epoch',44100,2).next_input==0


def test_wav_windows_preserve_stereo_clock(tmp_path):
    rate=44100
    path=tmp_path/'stereo.wav'; raw=pcm(rate*5)
    _write_wave(path,raw,rate,2)
    blocks=list(blocks_from_wav(path,'s',core_seconds=2,context_seconds=1))
    assert len(blocks)==2
    assert blocks[0].pcm==raw[:3*rate*4]
    assert blocks[1].pcm==raw[rate*4:]
    assert all(b.rate==rate and b.channels==2 for b in blocks)
    with pytest.raises(ValueError,match='outside'):
        blocks[0].slice(-1,4)


def test_bad_wav_is_rejected(tmp_path):
    path=tmp_path/'truncated.wav'
    _write_wave(path,bytes(24000*4),24000,2)
    path.write_bytes(path.read_bytes()[:-4])
    with pytest.raises(ValueError,match='Truncated'):
        wav_info(path)


def fixture_model(root):
    model=root/'model'; model.mkdir()
    for name in ('model.bin','config.json','tokenizer.json'):
        (model/name).write_bytes(b'fixture')
    return model


def fake_asr(path,model,device,*,vad_mode):
    assert wav_info(path)==(16000,1,48000)
    return {'device':device,'vad_mode':vad_mode,'language':'en',
            'repetition_diagnostics':{'suspicious_decoder_repetition':False},
            'segments':[{'start':.1,'end':2.9,'text':'Example words', 'words':[
                {'start':.1,'end':.4,'word':'Example','probability':.95},
                {'start':1.00001,'end':1.25001,'word':'words','probability':.91},
                {'start':2.8,'end':2.9,'word':'edge','probability':.99}]}]},'fixture'


def fake_convert(src,dest,exe):
    assert wav_info(src)==(44100,2,132300)
    _write_wave(dest,bytes(48000*2),16000,1)


def test_stemlab_word_clock_and_private_scratch(tmp_path):
    model=fixture_model(tmp_path); scratch=tmp_path/'scratch'; scratch.mkdir()
    rate=44100; block=Block('session',rate,2,100,100+rate,100+2*rate,pcm(rate*3))
    result=analyse_block(block,model,'cpu',scratch_root=scratch,executable='fixture',converter=fake_convert,analyser=fake_asr)
    assert result['native_pcm_sha256']==block.pcm_sha256
    assert result['words'][1]['start']==100+44100
    assert result['words'][1]['end']==100+55126
    assert result['words'][1]['inside_core']
    assert not result['words'][0]['inside_core'] and result['words'][0]['touches_block_edge']
    assert result['words'][2]['touches_block_edge']
    assert not result['independent_alignment_verified'] and not result['training_eligible']
    assert list(scratch.iterdir())==[]


def test_analysis_duration_mismatch(tmp_path):
    model=fixture_model(tmp_path); scratch=tmp_path/'scratch'; scratch.mkdir()
    b=Block('s',44100,2,0,0,44100,bytes(44100*4))
    def bad(src,dest,exe):
        _write_wave(dest,bytes(100*2),16000,1)
    with pytest.raises(ValueError,match='duration'):
        analyse_block(b,model,'cpu',scratch_root=scratch,executable='fixture',converter=bad,
                      analyser=lambda *a,**kw: pytest.fail('Inference on bad clock'))


@pytest.mark.skipif(shutil.which('ffmpeg') is None,reason='Local FFmpeg unavailable')
def test_real_native_decode_and_analysis_copy(tmp_path):
    ffmpeg=shutil.which('ffmpeg'); original=tmp_path/'original.wav'
    _write_wave(original,pcm(44100*3),44100,2)
    encoded=tmp_path/'broadcast.mp3'
    # Exercise actual codec decode, not just a mocked resampler.
    try:
        subprocess.run([ffmpeg,'-nostdin','-loglevel','error','-i',str(original),'-c:a','libmp3lame',str(encoded)],
                       check=True,timeout=30,capture_output=True)
    except subprocess.CalledProcessError:
        pytest.skip('Local FFmpeg lacks MP3 encoder')
    decoded=tmp_path/'decoded.wav'
    rate,ch,frames=decode_native(encoded,decoded,'mp3',3,ffmpeg)
    assert (rate,ch)==(44100,2)
    assert frames>2*rate
    analysis=tmp_path/'analysis.wav'
    analysis_copy(decoded,analysis,ffmpeg)
    r,c,n=wav_info(analysis)
    assert (r,c)==(16000,1) and abs(n-frames*16000/rate)<=1
    assert wav_info(decoded)==(rate,ch,frames)


def test_native_selector_uses_complete_owned_intervals():
    from dataclasses import replace
    from gobshite.synthesis_audio import propose_native, candidate_pcm
    from gobshite.synthesis_selection import Turn, Quality, Word
    rate=24000; first=100
    block=Block('session',rate,2,first,first+rate,first+7*rate,pcm(8*rate))
    words=tuple(Word(first+i*rate+2400,first+i*rate+20000,str(i),.97,('a',str(i))) for i in range(8))
    turn=Turn(first,first+8*rate,'session:anonymous',words)
    quality=Quality(first,first+8*rate,.9,.95,0.,0.,0.,10500,True)
    selected=propose_native(block,[turn],[quality],max_seconds=6.)
    assert selected and all(block.core_start<=c.start<c.end<=block.core_end for c in selected)
    for c in selected:
        assert c.source==block.session
        assert candidate_pcm(block,c)==block.pcm[(c.start-first)*4:(c.end-first)*4]
        with pytest.raises(ValueError,match='does not belong'):
            candidate_pcm(block,replace(c,source='different-session'))
    assert not propose_native(block,[turn],[replace(quality,aligned=False)])


def test_low_native_rate_not_promoted_to_wideband():
    from gobshite.synthesis_audio import propose_native
    block=Block('session',16000,1,0,0,16000,bytes(32000))
    assert propose_native(block,[],[])==[]


def test_bounded_sampling_permission_and_cleanup(tmp_path,monkeypatch):
    import sys
    from types import ModuleType
    from gobshite.synthesis_audio import sample_native
    capture=ModuleType('gobshite.radio_capture')
    capture.stations=lambda:[{'id':'fixture'}]
    capture.stream_url=lambda _:None
    capture.FORMATS={'audio/mpeg':'mp3'}
    capture.MAX_CAPTURE_BYTES=8*1024**2
    def receive(url,raw,seconds):
        raw.write_bytes(b'fixture')
        return 'mp3','start','end',7
    capture.receive=receive
    monkeypatch.setitem(sys.modules,'gobshite.radio_capture',capture)
    monkeypatch.setattr(shutil,'which',lambda _: 'fixture')
    seen=[]
    def decode(raw,native,fmt,seconds,exe,**kw):
        _write_wave(native,bytes(24000*10*4),24000,2)
        return 24000,2,24000*10
    kwargs=dict(scratch_root=tmp_path,on_block=seen.append,seconds=10,core_seconds=3,
                context_seconds=1,decoder=decode)
    with pytest.raises(PermissionError):
        sample_native('fixture','https://example.invalid/audio',synthesis_permission_evidence='',**kwargs)
    result=sample_native('fixture','https://example.invalid/audio',
                         synthesis_permission_evidence='Synthetic fixture permission only.',**kwargs)
    assert len(seen)==3 and result['windows']==3 and result['uncommitted_tail_frames']==24000
    assert not result['training_eligible'] and list(tmp_path.iterdir())==[]
