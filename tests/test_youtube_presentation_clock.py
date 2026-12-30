"""Actual synthetic local audio decode and presentation-clock regressions."""
import hashlib
import shutil
import subprocess
import wave

import pytest

from gobshite import youtube_presentation_clock as clock
from gobshite import youtube_audio as audio

pytestmark=pytest.mark.skipif(not shutil.which('ffmpeg'),reason='FFmpeg unavailable')


@pytest.fixture(params=['opus','aac','gap'])
def media(tmp_path,request):
    kind=request.param
    ext,codec={'opus':('webm','libopus'),'aac':('m4a','aac'),'gap':('mkv','pcm_s16le')}[kind]
    source=tmp_path/f'fixture.{ext}'
    wav=tmp_path/'retained.wav'
    args=['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=3']
    if kind=='gap':
        args+=['-af',r'asetpts=PTS+gte(T\,1)*0.25/TB']
    subprocess.run(args+['-c:a',codec,str(source)],check=True,timeout=30)
    subprocess.run(['ffmpeg','-v','error','-i',str(source),'-map','0:a:0','-c:a','pcm_s16le',str(wav)],check=True,timeout=30)
    with wave.open(str(wav),'rb') as stream:
        receipt={'sample_rate':stream.getframerate(),'channels':stream.getnchannels(),'frames':stream.getnframes(),
                 'pcm_sha256':hashlib.sha256(stream.readframes(stream.getnframes())).hexdigest()}
    scratch=tmp_path/'scratch';scratch.mkdir()
    return kind,source,wav,receipt,scratch


def test_real_decode_and_projection(media):
    kind,source,wav,receipt,scratch=media
    report=clock.decode_map(source,wav,receipt,scratch)
    assert report['segments'][0]['pts_start']==0
    assert report['segments'][-1]['pcm_end']==receipt['frames']
    r=clock.project(report,receipt,[45000,55000],report_pin=audio.digest(report))
    assert sum(b-a for a,b in (x['native_frames'] for x in r['ranges']))==10000
    assert r['crosses_discontinuity']==(kind=='gap')
    assert not r['original_video_playback_alignment_verified']
    if kind=='gap':
        s=report['segments']; assert s[1]['pts_start']-s[0]['pcm_end']>=11800
    else:
        assert len(report['segments'])==1
    assert not list(scratch.iterdir())


def test_redecode_hash_rejects_changed_pcm_pin(media):
    _,source,wav,receipt,scratch=media
    with pytest.raises(ValueError,match='PCM SHA-256 differs'):
        clock.decode_map(source,wav,{**receipt,'pcm_sha256':'0'*64},scratch)
    assert not list(scratch.iterdir())


def test_frame_comparison_rejects_changed_retained_wav(media):
    _,source,wav,receipt,scratch=media
    raw=bytearray(wav.read_bytes());raw[-1]^=1;wav.write_bytes(raw)
    with pytest.raises(ValueError,match='frame differs'):
        clock.decode_map(source,wav,receipt,scratch)
    assert not list(scratch.iterdir())


def report_fixture():
    receipt={'sample_rate':48000,'frames':96000,'pcm_sha256':'a'*64}
    report={'schema':clock.SCHEMA,'receipt_sha256':audio.digest(receipt),'pcm_sha256':receipt['pcm_sha256'],
            'sample_rate':48000,'frames':96000,'clock':'local-ffmpeg-decoded-audio-pts',
            'time_base':clock.rational(1,48000),'original_video_playback_alignment_verified':False,'training_authorized':False,
            'segments':[{'pcm_start':0,'pcm_end':48000,'pts_start':-12},
                        {'pcm_start':48000,'pcm_end':96000,'pts_start':60000}]}
    return report,receipt


def test_exclusive_end_does_not_cross_next_segment():
    report,receipt=report_fixture()
    r=clock.project(report,receipt,[47999,48000],report_pin=audio.digest(report))
    assert len(r['ranges'])==1 and r['ranges'][0]['pts_end_exclusive']==clock.rational(47988,48000)
    r=clock.project(report,receipt,[48000,48001],report_pin=audio.digest(report))
    assert r['ranges'][0]['pts_start']==clock.rational(60000,48000)


@pytest.mark.parametrize('change',['gap','overlap','short','pin','wrong-source','claim-player'])
def test_invalid_projection(change):
    report,receipt=report_fixture()
    if change=='gap': report['segments'][1]['pcm_start']+=1
    elif change=='overlap': report['segments'][1]['pcm_start']-=1
    elif change=='short': report['segments'][1]['pcm_end']-=1
    elif change=='wrong-source': report['receipt_sha256']='0'*64
    elif change=='claim-player': report['original_video_playback_alignment_verified']=True
    pin='0'*64 if change=='pin' else audio.digest(report)
    with pytest.raises(ValueError):clock.project(report,receipt,[47999,48001],report_pin=pin)
