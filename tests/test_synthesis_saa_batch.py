"""Bounded batch preparation, with synthetic files and an optional local decoder."""
import json
import shutil
import subprocess
import wave

import pytest

from gobshite import synthesis_saa_batch as batch
from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_qualification as q


def fixture_wav(path,rate=24000,channels=1,value=1,seconds=4):
    with wave.open(str(path),'wb') as stream:
        stream.setnchannels(channels)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes(value.to_bytes(2,'little')*(rate*seconds*channels))


def candidate(ident,group=None,transcription=None):
    return {'id':ident,'source_audio':ident+'.flac','transcription':transcription,
            'source_group_sha256':q.digest(group or ident)}


def manifest(rows):
    return {'schema':batch.SCHEMA,'rights_acknowledgement':'Synthetic private reference fixture, no real recordings.',
            'items':rows}


@pytest.fixture
def inputs(tmp_path):
    root=tmp_path/'source'
    root.mkdir()
    for ident,raw in [('a',b'one'),('b',b'one'),('c',b'other encoding'),
                      ('d',b'new'),('e',b'low-rate'),('f',b'fresh'),('g',b'extra')]:
        (root/(ident+'.flac')).write_bytes(raw)
    (root/'a.txt').write_text('Synthetic transcript',encoding='utf-8')
    return root


def fake_decoder(source,destination,tools):
    raw=source.read_bytes()
    if raw==b'low-rate':
        raise batch.Ineligible('unsupported-native-rate')
    fixture_wav(destination,value=1 if raw in (b'one',b'other encoding') else 2)
    info,_=saa.wav(destination.parent,destination.name)
    return info,{'policy':'synthetic-decoder-fixture'}


def test_batch_prepares_selection_and_preserves_all_outcomes(inputs,tmp_path):
    doc=manifest([candidate('a','group','a.txt'),candidate('b'),candidate('c'),
                  candidate('d','group'),candidate('e'),candidate('f'),candidate('g')])
    target=tmp_path/'bundle'
    report=batch.build(inputs,doc,target,limit=2,tools={},decoder=fake_decoder)
    assert report['selected_count']==2
    assert [x['status'] for x in report['private_outcomes']]==[
        'selected','duplicate-original','duplicate-decoded-pcm',
        'not-examined-group-already-selected','unsupported-native-rate','selected',
        'not-examined-batch-full']
    selection=json.loads((target/'selection.json').read_text())
    prepared=json.loads((target/'prepared.json').read_text())
    conversions=json.loads((target/'conversions.json').read_text())
    assert prepared==saa.prepare(target/'archive',selection)
    assert report['prepared_sha256']==q.digest(prepared)
    assert report['conversion_records_sha256']==q.digest(conversions)
    assert all(row['conversion_evidence_sha256']==q.digest(evidence)
               for row,evidence in zip(selection['items'],conversions))
    assert [row['id'] for row in selection['items']]==['a','f']
    assert sorted(p.name for p in (target/'archive').iterdir())==['a','f']
    assert (inputs/'a.flac').read_bytes()==b'one'
    assert not report['training_authorized']
    assert not report['source_group_independence_verified']


def test_zero_eligible_still_produces_exclusion_report(inputs,tmp_path):
    doc=manifest([candidate('e'),candidate('missing')])
    target=tmp_path/'bundle'
    report=batch.build(inputs,doc,target,tools={},decoder=fake_decoder)
    assert report['selected_count']==0
    assert report['status_counts']=={'unsupported-native-rate':1,'missing-or-invalid-input':1}
    assert report['prepared_sha256'] is None
    assert not (target/'selection.json').exists()
    assert not (target/'prepared.json').exists()
    assert (target/'report.json').is_file()


def test_byte_budget_and_missing_transcription(inputs,tmp_path,monkeypatch):
    monkeypatch.setattr(batch,'MAX_BUNDLE_BYTES',1)
    report=batch.build(inputs,manifest([candidate('a'),candidate('f',transcription='missing.txt')]),
                       tmp_path/'bundle',tools={},decoder=fake_decoder)
    assert report['status_counts']=={'bundle-byte-budget':1,'missing-or-invalid-input':1}
    assert report['selected_bytes']==0


def test_paths_and_fatal_failure_do_not_modify_sources(inputs,tmp_path):
    bad=candidate('a')
    bad['source_audio']='../escape.flac'
    target=tmp_path/'bundle'
    with pytest.raises(ValueError,match='below source root'):
        batch.build(inputs,manifest([bad]),target,tools={},decoder=fake_decoder)
    assert not target.exists()
    with pytest.raises(ValueError,match='outside input root'):
        batch.build(inputs,manifest([candidate('a')]),inputs/'new',tools={},decoder=fake_decoder)
    def fail(*args):
        raise RuntimeError('unexpected failure')
    with pytest.raises(RuntimeError):
        batch.build(inputs,manifest([candidate('a')]),target,tools={},decoder=fail)
    assert not target.exists()
    target.mkdir()
    with pytest.raises(ValueError,match='new private bundle'):
        batch.build(inputs,manifest([candidate('a')]),target,tools={},decoder=fake_decoder)
    assert target.is_dir()


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'),
                    reason='Local FFmpeg toolchain unavailable')
def test_real_flac_decoder_preserves_native_pcm_and_rejects_low_rate(tmp_path):
    root=tmp_path/'input'
    root.mkdir()
    for ident,rate,channels in [('mono',24000,1),('stereo',48000,2),('low',16000,1)]:
        wav=root/(ident+'.wav')
        fixture_wav(wav,rate,channels)
        subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(wav),str(root/(ident+'.flac'))],
                       check=True,timeout=30)
    report=batch.build(root,manifest([candidate('mono'),candidate('stereo'),candidate('low')]),tmp_path/'bundle')
    assert report['selected_count']==2
    assert report['status_counts']=={'selected':2,'unsupported-native-rate':1}
    prepared=json.loads((tmp_path/'bundle'/'prepared.json').read_text())
    for row in prepared['items']:
        original,_=saa.wav(root,row['id']+'.wav')
        assert row['rate']==original['rate']
        assert row['channels']==original['channels']
        assert row['frames']==original['frames']
        assert row['pcm_sha256']==original['pcm_sha256']


@pytest.mark.parametrize('rate,channels', [('0',1), ('24000',0), ('-1',1), ('24000',-1)])
def test_invalid_native_dimensions_are_not_policy_exclusions(tmp_path,monkeypatch,rate,channels):
    source=tmp_path/'invalid.flac'
    source.write_bytes(b'synthetic malformed stream')
    def probe(argv):
        assert argv[0]=='probe'
        return json.dumps({'streams':[{'codec_name':'flac','sample_rate':rate,
                                       'channels':channels}]}).encode()
    monkeypatch.setattr(batch,'checked_run',probe)
    with pytest.raises(batch.Ineligible,match='^invalid-audio-stream$'):
        batch.decode(source,tmp_path/'decoded.wav',{'ffprobe':('probe',{})})
    assert not (tmp_path/'decoded.wav').exists()


@pytest.fixture(scope='module')
def native_tools():
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Local FFmpeg toolchain unavailable')
    return batch.toolchain()


@pytest.mark.parametrize('fmt,rate,channels,seconds,reason', [
    ('flac',24000,1,4,None),
    ('flac',48000,2,4,None),
    ('flac',96000,2,4,None),
    ('flac',24000,1,3,None),
    ('flac',24000,1,90,None),
    ('flac',24000,1,92,'unsupported-decoded-duration-or-format'),
    ('flac',24000,1,2,'unsupported-decoded-duration-or-format'),
    ('flac',16000,1,4,'unsupported-native-rate'),
    ('flac',48000,3,4,'unsupported-channels'),
    ('mp3',24000,1,4,None),
    ('mp3',44100,2,4,None),
])
def test_native_decoder_boundary_matrix(tmp_path,native_tools,fmt,rate,channels,seconds,reason):
    import math
    import struct
    wav=tmp_path/'source.wav'
    # Nonconstant deterministic tones with distinct stereo channels.
    pcm=b''.join(struct.pack('<h',int(12000*math.sin(2*math.pi*(233+177*c)*i/rate)))
                 for i in range(rate) for c in range(channels))*seconds
    with wave.open(str(wav),'wb') as stream:
        stream.setparams((channels,2,rate,0,'NONE','not compressed'))
        stream.writeframes(pcm)
    source=tmp_path/('source.'+fmt)
    subprocess.run([str(native_tools['ffmpeg'][0]),'-nostdin','-v','error','-i',str(wav),
                    str(source)],check=True,timeout=30)
    target=tmp_path/'decoded.wav'
    if reason:
        with pytest.raises(batch.Ineligible,match='^'+reason+'$'):
            batch.decode(source,target,native_tools)
        return
    info,recipe=batch.decode(source,target,native_tools)
    assert (info['rate'],info['channels'])==(rate,channels)
    assert recipe['native_rate']==rate and recipe['native_channels']==channels
    if fmt=='flac':
        assert info['frames']==rate*seconds
        assert info['pcm_sha256']==saa.digest(pcm)
    else:
        assert_native_mp3_clock(source,target,info,recipe,native_tools)


def assert_native_mp3_clock(source,target,info,recipe,tools):
    # An MP3 encoder/decoder pair may expose encoder padding or remove it
    # using gapless metadata. The uncompressed fixture's nominal length is
    # not authoritative for the compressed stream's native decoded clock.
    # Establish its exact sample count independently from decoded frame
    # metadata, and require every decoded sample to survive the WAV handoff.
    probe=subprocess.run([str(tools['ffprobe'][0]),'-v','error','-select_streams','a:0',
                          '-show_frames','-show_entries','frame=nb_samples',
                          '-of','json',str(source)],capture_output=True,check=True,timeout=30)
    counts=[int(frame['nb_samples']) for frame in json.loads(probe.stdout)['frames']]
    assert counts and all(n>0 for n in counts)
    expected_frames=sum(counts)
    reference=subprocess.run([str(tools['ffmpeg'][0]),'-nostdin','-v','error',
                              '-i',str(source),'-map','0:a:0','-c:a','pcm_s16le',
                              '-f','s16le','pipe:1'],capture_output=True,check=True,timeout=30).stdout
    assert len(reference)==expected_frames*info['channels']*2
    assert info['frames']==expected_frames
    assert info['pcm_sha256']==saa.digest(reference)
    with wave.open(str(target),'rb') as stream:
        assert (stream.getframerate(),stream.getnchannels(),stream.getsampwidth(),
                stream.getnframes())==(info['rate'],info['channels'],2,expected_frames)
        assert stream.readframes(expected_frames)==reference
        assert stream.readframes(1)==b''
    assert recipe['toolchain']=={name:meta for name,(_,meta) in tools.items()}


def test_native_mp3_without_gapless_header_preserves_padding(tmp_path,native_tools):
    wav=tmp_path/'source.wav'
    fixture_wav(wav,rate=24000,channels=1,seconds=4)
    source=tmp_path/'no-xing.mp3'
    subprocess.run([str(native_tools['ffmpeg'][0]),'-nostdin','-v','error',
                    '-i',str(wav),'-write_xing','0',str(source)],check=True,timeout=30)
    target=tmp_path/'decoded.wav'
    info,recipe=batch.decode(source,target,native_tools)
    assert (info['rate'],info['channels'])==(24000,1)
    # Explicitly exercise a source where nominal and decoded durations differ.
    assert info['frames']>96000
    assert_native_mp3_clock(source,target,info,recipe,native_tools)


def test_corrupt_flac_reports_invalid_stream_or_decoder_failure(tmp_path,native_tools):
    source=tmp_path/'corrupt.flac'
    source.write_bytes(b'not an audio file')
    with pytest.raises(batch.Ineligible,match='^(invalid-audio-stream|decoder-error)$'):
        batch.decode(source,tmp_path/'decoded.wav',native_tools)
