"""Decoded source-clock tests, including real FFprobe of synthetic audio."""
import json
import subprocess
import shutil
from fractions import Fraction
import pytest
from gobshite import youtube_source_clock as clock
from gobshite import youtube_review_queue as queue
from gobshite import youtube_audio as audio


def receipt(rate=48000):
    return {'sample_rate':rate,'frames':rate*600,'video':{'id':'abcdefghijk'}}


@pytest.mark.parametrize('rate,a,b',[(48000,6480000,6720001),(44100,44101,176402),(96000,1,96001)])
def test_exact_source_position(rate,a,b):
    r=clock.position(receipt(rate),[a,b])
    for field,frame in [('start_seconds',a),('end_seconds',b)]:
        f=r[field]; assert Fraction(f['numerator'],f['denominator'])==Fraction(frame,rate)
    assert r['start_ms_floor']==a*1000//rate
    assert r['end_ms_ceil']==(b*1000+rate-1)//rate
    assert r['approximate_seek_url']==f'https://youtu.be/abcdefghijk?t={a//rate}'
    assert not r['original_video_playback_alignment_verified'] and r['original_video_offset_seconds'] is None
    assert r['encoded_audio_timing'] is None


@pytest.mark.parametrize('frames', [[-1,10],[10,10],[1,48000*601],[True,10],[0,1.1]])
def test_invalid_position(frames):
    with pytest.raises(ValueError):clock.position(receipt(),frames)


def test_timing_unknown_and_no_sensitive_tags():
    data={'streams':[{'time_base':'1/1000','start_pts':-7,'start_time':'-0.007000','duration_ts':None,'duration':'N/A','url':'secret'}], 'format':{'start_time':'-0.007000','duration':'3.008000','tags':{'secret':'secret'}}}
    t=clock.encoded_timing(data)
    assert t['stream']['start_pts']==-7 and t['stream']['duration'] is None
    assert 'secret' not in json.dumps(t)
    assert clock.position({**receipt(),'encoded_audio_timing':t},[1,48001])['original_video_offset_seconds'] is None


@pytest.mark.parametrize('key,value',[('time_base','1/0'),('start_pts',True),('duration_ts',-1),('duration','NaN'),('start_time','https://invalid')])
def test_invalid_timing(key,value):
    with pytest.raises(ValueError):clock.encoded_timing({'streams':[{key:value}]})


@pytest.mark.skipif(not (shutil.which('ffmpeg') and shutil.which('ffprobe')),reason='FFmpeg unavailable')
@pytest.mark.parametrize('extension,codec',[('webm','libopus'),('m4a','aac')])
def test_real_probe(tmp_path,extension,codec):
    source=tmp_path/f'fixture.{extension}'
    encoders=subprocess.check_output(['ffmpeg','-hide_banner','-encoders'],stderr=subprocess.STDOUT,text=True)
    if not any(line.split()[1:2]==[codec] for line in encoders.splitlines()):
        pytest.skip('Synthetic fixture encoder unavailable')
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=3','-c:a',codec,str(source)],check=True,timeout=30)
    raw=subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=codec_type,sample_rate,channels,time_base,start_pts,start_time,duration_ts,duration:format=start_time,duration','-of','json',str(source)],timeout=30)
    meta=clock.encoded_timing(json.loads(raw))
    assert meta['stream']['time_base'] and meta['container']['duration']


def proposal(**kw):
    return dict(pcm_sha256='a'*64,multiple_strongest_places=False,evidence_priority=0,contains_origin_claim=False,native_frames=[48000,240000],rate=48000,**kw)


def binding(p=None,full='f'*64):
    return queue.binding({'video_id':'abcdefghijk','plan_sha256':'b'*64,'config_sha256':'c'*64},{'first_block':0,'manifest_sha256':'d'*64},p or proposal(),full)


def write(path,obj):path.write_text(json.dumps(obj),encoding='utf-8')


def test_identity_stable_and_priority():
    a=binding(); b=binding(full='e'*64)
    assert a!=b and queue.item_id(a)==queue.item_id(b)
    p=proposal(); other={**p,'contains_origin_claim':True}; conflict={**p,'multiple_strongest_places':True}
    assert sorted([conflict,other,p],key=queue.priority)==[p,other,conflict]


@pytest.mark.parametrize('state',['running','blocked'])
def test_reservation_not_replayed(tmp_path,state):
    target=tmp_path/'item'; assert not queue.ready(target,binding());target.mkdir()
    write(target/'status.json',{'binding':binding(),'state':state})
    assert queue.ready(target,binding())
    with pytest.raises(ValueError,match='binding changed'):queue.ready(target,binding(full='e'*64))


@pytest.mark.parametrize('change',[None,'content','extra','symlink'])
def test_committed_files(tmp_path,change):
    target=tmp_path/'item';target.mkdir();files={}
    for n in ('candidate.wav','review-evidence.json','observation.json'):
        p=target/n;p.write_bytes(n.encode());files[n]=audio.file_sha(p)
    write(target/'status.json',{'binding':binding(),'state':'ready-for-review','files':files})
    assert queue.ready(target,binding())
    if change=='content':(target/'candidate.wav').write_bytes(b'changed')
    elif change=='extra':(target/'extra').write_bytes(b'x')
    elif change=='symlink':
        p=target/'candidate.wav'; other=tmp_path/'copy';shutil.copyfile(p,other);p.unlink()
        try:p.symlink_to(other)
        except OSError:pytest.skip('Symlink unavailable')
    if change:
        with pytest.raises(ValueError):queue.ready(target,binding())


def context():
    return {'origin':{'source_id':'youtube-abcdefghijk','capture_receipt_sha256':'a'*64},'claims':[
        {'field':'source-position','value':clock.position(receipt(),[48000,240000]),'evidence':{'sha256':'a'*64,'reference':'fixture'}},
        {'field':'capture-lineage','value':{'frames':receipt()['frames']},'evidence':{'sha256':'a'*64,'reference':'fixture'}}]}


def test_final_trim_position():
    c=context(); result=clock.final_clip_context(c,96001,192003,48000)
    assert c['claims'][0]['value']['native_frames']==[48000,240000]
    assert result['claims'][-1]['value']['native_frames']==[96001,192003]
    assert result['claims'][-1]['value']['approximate_seek_url'].endswith('?t=2')
    assert len(c['claims'])==2


@pytest.mark.parametrize('change',['out-of-range','altered-clock','altered-pin','duplicate'])
def test_final_position_rejects_inconsistent_context(change):
    c=context(); a=96000
    if change=='out-of-range':a=0
    elif change=='altered-clock':c['claims'][0]['value']['start_ms_floor']=1001
    elif change=='altered-pin':c['claims'][0]['evidence']['sha256']='0'*64
    else:c['claims'].append(c['claims'][0])
    with pytest.raises(ValueError):clock.final_clip_context(c,a,192000,48000)
