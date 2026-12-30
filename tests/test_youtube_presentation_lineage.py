"""Local presentation lineage: real synthetic decode and bounded trimming."""
import copy
from pathlib import Path
import shutil

import pytest

from gobshite import youtube_audio as audio
from gobshite import youtube_presentation_clock as audit
from gobshite import youtube_source_clock as clock
from test_youtube_presentation_clock import media


def embed(base,report):
    return {**base,'presentation_audit':{'status':'verified-local','report':report,
                                         'report_sha256':audio.digest(report)}}


def context(receipt,frames):
    pin=audio.digest(receipt)
    return {'origin':{'source_id':'youtube-'+receipt['video']['id'],'capture_receipt_sha256':pin},
            'claims':[{'field':'source-position','value':clock.position(receipt,frames),
                       'evidence':{'sha256':pin,'reference':'fixture'}},
                      {'field':'capture-lineage','value':{'frames':receipt['frames']},
                       'evidence':{'sha256':pin,'reference':'fixture'}}]}


def fixture():
    base={'sample_rate':48000,'frames':144000,'pcm_sha256':'a'*64,
          'video':{'id':'abcdefghijk'},'tool_launcher_sha256s':{'ffmpeg':'b'*64}}
    report={'schema':audit.SCHEMA,'receipt_sha256':audio.digest(base),'pcm_sha256':base['pcm_sha256'],
            'sample_rate':48000,'frames':144000,'decoded_frame_count':3,
            'clock':'local-ffmpeg-decoded-audio-pts','time_base':audit.rational(1,48000),
            'ffmpeg_launcher_sha256':'b'*64,'original_video_playback_alignment_verified':False,
            'training_authorized':False,'segments':[{'pcm_start':0,'pcm_end':48000,'pts_start':0},
                {'pcm_start':48000,'pcm_end':144000,'pts_start':60000}]}
    return base,report


def test_real_audit_projects_and_trims(media):
    kind,source,wav,base,scratch=media
    exe=Path(shutil.which('ffmpeg')).resolve()
    base={**base,'video':{'id':'abcdefghijk'},'tool_launcher_sha256s':{'ffmpeg':audio.file_sha(exe)}}
    report=audit.decode_map(source,wav,base,scratch,executable=exe)
    receipt=embed(base,report)
    frames=[45000,55000]
    pos=clock.position(receipt,frames)
    assert pos['local_presentation']['status']=='verified-local'
    assert pos['local_presentation']['crosses_discontinuity']==(kind=='gap')
    assert not pos['original_video_playback_alignment_verified']
    ctx=context(receipt,frames)
    old=copy.deepcopy(ctx)
    final=clock.final_clip_context(ctx,50000,54000,48000)['claims'][-1]['value']
    assert final==clock.position(receipt,[50000,54000])
    assert ctx==old and not list(scratch.iterdir())


def test_trim_exclusive_boundary_and_gap():
    base,report=fixture(); receipt=embed(base,report)
    ctx=context(receipt,[47000,51000])
    assert ctx['claims'][0]['value']['local_presentation']['runs']==[[47000,48000,47000],[48000,51000,60000]]
    for a,b in ((47500,48000),(48000,50000),(47999,48001)):
        final=clock.final_clip_context(ctx,a,b,48000)['claims'][-1]['value']
        assert final==clock.position(receipt,[a,b])


@pytest.mark.parametrize('change',['report-pin','base','decoder','partition','claim-player'])
def test_invalid_audit_rejected(change):
    base,report=fixture(); receipt=embed(base,report)
    if change=='report-pin':receipt['presentation_audit']['report_sha256']='0'*64
    elif change=='base':receipt['video']['id']='zzzzzzzzzzz'
    else:
        if change=='decoder':report['ffmpeg_launcher_sha256']='0'*64
        elif change=='partition':report['segments'][1]['pcm_start']+=1
        else:report['original_video_playback_alignment_verified']=True
        receipt=embed(base,report)
    with pytest.raises(ValueError):clock.position(receipt,[0,48000])


def test_unavailable_legacy_and_range_limit(monkeypatch):
    base,report=fixture()
    assert 'local_presentation' not in clock.position(base,[0,48000])
    receipt={**base,'presentation_audit':{'status':'unavailable','reason':'RuntimeError','receipt_sha256':audio.digest(base)}}
    ctx=context(receipt,[0,48000])
    final=clock.final_clip_context(ctx,100,48000,48000)['claims'][-1]['value']
    assert final['local_presentation']=={'status':'unavailable','reason':'RuntimeError'}
    monkeypatch.setattr(clock,'MAX_CLIP_RUNS',1)
    receipt=embed(base,report)
    ctx=context(receipt,[47000,51000])
    assert ctx['claims'][0]['value']['local_presentation']['status']=='range-limit'
    final=clock.final_clip_context(ctx,48000,49000,48000)['claims'][-1]['value']
    assert final['local_presentation']['status']=='range-limit'


def test_invalid_trim_partition():
    base,report=fixture();ctx=context(embed(base,report),[47000,51000])
    ctx['claims'][0]['value']['local_presentation']['runs'][1][0]+=1
    with pytest.raises(ValueError):clock.final_clip_context(ctx,48000,50000,48000)


def test_decoder_pin_rejected(media):
    _,source,wav,base,scratch=media
    with pytest.raises(ValueError,match='launcher differs'):
        audit.decode_map(source,wav,{**base,'tool_launcher_sha256s':{'ffmpeg':'0'*64}},scratch)
