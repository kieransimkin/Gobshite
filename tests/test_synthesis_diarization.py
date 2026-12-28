"""Anonymous overlap accounting and local diarizer contracts, not model qualification."""
import hashlib
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("stemlab.speech_diarization", reason="Requires released shared StemLab diarization API")

from gobshite import synthesis_diarization as sd
from gobshite.synthesis_audio import Block, _write_wave
from gobshite.synthesis_acoustics import observe


def block(rate=44100):
    return Block('fixture',rate,1,100,100,100+rate*4,bytes(rate*4*2))


def segment(a,b,s):
    return {'start':a,'end':b,'speaker':s}


def provenance():
    return {'backend':sd.BACKEND,'version':'fixture','segmentation_sha256':'a'*64,
            'embedding_sha256':'b'*64,'cluster_threshold':.5,'threads':2,'device':'cpu'}


def test_partition_includes_overlap_gaps_and_duplicate_cluster_segments():
    b=block()
    rows=sd.activity_intervals(b,[segment(1,2.5,9),segment(.5,2,7),segment(.7,1.5,7)],64000)
    assert [r['activity'] for r in rows]==['no-activity-detected','single-cluster-detected',
            'overlap-detected','single-cluster-detected','no-activity-detected']
    assert [(r['start']-b.start,r['end']-b.start) for r in rows]==[
        (0,22050),(22050,44100),(44100,88200),(88200,110250),(110250,176400)]
    assert rows[2]['speakers']==['speaker-0000','speaker-0001']
    assert sd.activity_intervals(b,list(reversed([segment(1,2.5,9),segment(.5,2,7),segment(.7,1.5,7)])),64000)==rows


def test_no_detection_is_unknown_not_verified_silence():
    b=block()
    result=sd.evidence(b,[],64000,provenance(),'c'*64)
    assert result['activity_frames']=={'no-activity-detected':b.frames}
    assert not result['diarization_verified'] and not result['training_eligible']
    assert result['cluster_scope']=='block-only'


@pytest.mark.parametrize('segments,frames',[
    ([segment(-.01,1,0)],64000),([segment(1,1,0)],64000),
    ([segment(1,4.01,0)],64000),([segment(1,2,'name')],64000),
    ([segment(1,2,True)],64000),([segment(1,float('nan'),0)],64000),
    ([segment(1,2,0)],63900),([{'start':1,'end':2,'speaker':0,'embedding':[1]}],64000),
])
def test_invalid_or_unbound_intervals_rejected(segments,frames):
    with pytest.raises(ValueError):
        sd.activity_intervals(block(),segments,frames)


def test_provenance_rejects_extra_biometric_data():
    with pytest.raises(ValueError,match='provenance'):
        sd.evidence(block(),[],64000,{**provenance(),'embedding':[.1]},'c'*64)


def test_diarizer_and_event_detector_share_analysis_not_mutable_samples(tmp_path):
    pytest.importorskip('numpy')
    b=block()
    calls=[]
    def convert(source,dest,exe):
        calls.append('convert')
        _write_wave(dest,bytes(64000*2),16000,1)
    class Events:
        def score(self,signal):
            calls.append('events')
            signal[:]=1
            return [{'start_sample':0,'end_sample':64000,'frames':64000,
                     'events':{'Speech':.95,'Music':.01,'Singing':.01}}],{
                     'backend':'stemlab.speech_events','version':'fixture','model_fingerprint':'c'*64,'device':'cpu'}
    class Diarizer:
        def score(self,signal):
            calls.append('diarizer')
            assert not signal.any()
            return [segment(.5,3,0),segment(2,3.5,1)],provenance()
    report=observe(b,scratch_root=tmp_path,events=Events(),diarizer=Diarizer(),
                   converter=convert,executable='fixture')
    assert calls==['convert','events','diarizer']
    assert report['diarization']['activity_frames']['overlap-detected']==b.rate
    assert report['diarization']['analysis_wav_sha256']==report['analysis']['wav_sha256']
    assert report['diarization']['native_pcm_sha256']==b.pcm_sha256
    assert not report['diarization_verified'] and not report['training_eligible']
    assert not list(tmp_path.iterdir())


def test_diarizer_failure_does_not_produce_empty_success(tmp_path):
    pytest.importorskip('numpy')
    def convert(source,dest,exe):
        _write_wave(dest,bytes(64000*2),16000,1)
    class Broken:
        def score(self,signal):
            raise RuntimeError('model failure')
    with pytest.raises(RuntimeError,match='model failure'):
        observe(block(),scratch_root=tmp_path,diarizer=Broken(),converter=convert,executable='fixture')
    assert not list(tmp_path.iterdir())
