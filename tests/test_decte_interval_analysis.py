"""Synthetic evidence tests; no actual model inference or restricted corpus."""
import json
import wave

import pytest

from gobshite import decte_alignment_import as decte
from gobshite import decte_interval_analysis as analysis
from gobshite import licensed_speech_pending as cv
from gobshite import synthesis_acoustics as acoustics
from gobshite import synthesis_audio as native

ID='decten1tlsg01'
RATE=8000


def xml_bytes():
    return f'''<TEI xmlns="http://www.tei-c.org/ns/1.0" xml:id="{ID}">
    <teiHeader><profileDesc><particDesc><person xml:id="p1"/></particDesc></profileDesc></teiHeader>
    <text><group><text xml:id="{ID}necteortho"><body><u who="#p1">
    <anchor xml:id="{ID}necteortho0020"/>Publisher text only
    <anchor xml:id="{ID}necteortho0040"/></u></body></text></group></text></TEI>'''.encode()


def fake_observation(block,**kwargs):
    start=block.start
    rate=block.rate
    words=[{'start':start+rate+i*rate,'end':start+rate+(i+1)*rate,
            'text':'model','confidence':.95,'inside_core':True,'touches_block_edge':False}
           for i in range(5)]
    shared={'session':block.session,'native_pcm_sha256':block.pcm_sha256,
            'native_start':block.start,'native_end':block.end,'analysis_wav_sha256':'a'*64,
            'training_eligible':False}
    return {'schema':acoustics.SCHEMA,'session':block.session,'native_pcm_sha256':block.pcm_sha256,
            **{k:getattr(block,k) for k in ('start','end','rate','channels','core_start','core_end')},
            'analysis':{'wav_sha256':'a'*64},
            'events':{'intervals':[{'start':block.start,'end':block.end,
                                   'scores':{'Speech':.95,'Music':.01,'Singing':.01}}]},
            'asr':{**shared,'words':words,'flags':[]},
            'diarization':{**shared,'intervals':[{'start':block.start,'end':block.end,
                'activity':'single-cluster-detected','speakers':['speaker-0000']}]},
            'training_eligible':False}


@pytest.fixture
def local_pair(owned_tmp):
    xml=owned_tmp/'source.xml'
    audio=owned_tmp/'source.wav'
    alignment=owned_tmp/'alignment.json'
    scratch=owned_tmp/'scratch'
    scratch.mkdir()
    xml.write_bytes(xml_bytes())
    with wave.open(str(audio),'wb') as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(b'\x01\x00\x02\x00'*(40*RATE))
    decte.import_interview(xml,audio,alignment,interview=ID,xml_sha256=cv.file_sha(xml),
                            audio_sha256=cv.file_sha(audio),acknowledge=True)
    options={'alignment_sha256':cv.file_sha(alignment),'indices':[0],'scratch_root':scratch,
             'events':object(),'asr':object(),'diarizer':object(),'observer':fake_observation}
    return xml,audio,alignment,options


def test_native_clock_replay_and_provisional_proposals(local_pair,owned_tmp):
    xml,audio,alignment,opts=local_pair
    out=owned_tmp/'analysis.json'
    with pytest.raises(PermissionError):
        analysis.analyse(xml,audio,alignment,out,**opts)
    report=analysis.analyse(xml,audio,alignment,out,acknowledge=True,**opts)
    row=report['results'][0]
    assert row['observation']['start']==20*RATE and row['observation']['end']==40*RATE
    assert row['observation']['channels']==2
    assert row['publisher_interval_sha256']==analysis.q.digest(cv.read_json(alignment)['intervals'][0])
    assert len(row['proposals'])==1
    proposal=row['proposals'][0]
    assert (proposal['start'],proposal['end'])==(21*RATE,26*RATE)
    assert proposal['pcm_sha256']==cv.sha(b'\x01\x00\x02\x00'*(5*RATE))
    assert not proposal['speaker_verified'] and not proposal['alignment_verified']
    assert not proposal['training_eligible'] and not report['training_authorized']
    assert 'Publisher text only' not in out.read_text()
    assert cv.read_json(out)==report


@pytest.mark.parametrize('mode',['overlap','music','flagged','bad-clock','bad-input'])
def test_shared_evidence_veto_or_reject(local_pair,owned_tmp,mode):
    xml,audio,alignment,opts=local_pair
    def observer(block,**kwargs):
        obs=fake_observation(block)
        if mode=='overlap':
            obs['diarization']['intervals'][0].update(
                {'activity':'overlap-detected','speakers':['speaker-0000','speaker-0001']})
        elif mode=='music':
            obs['events']['intervals'][0]['scores']['Music']=.9
        elif mode=='flagged':
            obs['asr']['flags']=['unmappable-word-timing']
        elif mode=='bad-clock':
            obs['diarization']['intervals'][0]['end']-=1
        else:
            obs['asr']['analysis_wav_sha256']='b'*64
        return obs
    opts['observer']=observer
    out=owned_tmp/'analysis.json'
    if mode.startswith('bad-'):
        with pytest.raises(ValueError):
            analysis.analyse(xml,audio,alignment,out,acknowledge=True,**opts)
        assert not out.exists()
    else:
        result=analysis.analyse(xml,audio,alignment,out,acknowledge=True,**opts)
        assert result['results'][0]['proposals']==[]


def test_modified_publisher_interval_fails_replay(local_pair,owned_tmp):
    xml,audio,alignment,opts=local_pair
    doc=cv.read_json(alignment)
    doc['intervals'][0]['end_ms']-=1000
    alignment.write_text(json.dumps(doc))
    opts['alignment_sha256']=cv.file_sha(alignment)
    with pytest.raises(ValueError,match='replay differs'):
        analysis.analyse(xml,audio,alignment,owned_tmp/'analysis.json',acknowledge=True,**opts)
