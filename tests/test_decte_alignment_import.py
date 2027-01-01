"""Synthetic DECTE anchor alignment and local import regression tests."""
import json
import wave

import pytest

from gobshite import decte_alignment_import as decte
from gobshite import licensed_speech_pending as cv

ID='decten1tlsg01'


def document(body):
    return f'''<TEI xmlns="http://www.tei-c.org/ns/1.0" xml:id="{ID}">
    <teiHeader><profileDesc><particDesc>
    <person xml:id="informantTLSG01"/><person xml:id="interviewerTLSG01"/>
    </particDesc></profileDesc></teiHeader>
    <text><group>
    <text xml:id="{ID}phonetic"><body><p>01234</p></body></text>
    <text xml:id="{ID}necteortho"><body>{body}</body></text>
    </group></text></TEI>'''.encode()


def anchor(n):
    return f'<anchor xml:id="{ID}necteortho{n:04d}"/>'


def utterance(text,who='informantTLSG01'):
    return f'<u who="#{who}">{text}</u>'


BODY=(utterance('unbounded '+anchor(0)+'First part '+anchor(20)+'second part')
      +utterance('question','interviewerTLSG01')
      +utterance('<incident><desc>interruption</desc></incident> response '+anchor(40)+'tail'))


def test_anchor_boundaries_preserve_mid_utterance_and_mixed_speakers():
    report=decte.parse(document(BODY),interview=ID)
    assert report['anchor_count']==3 and report['unbounded_prefix_words']==1
    assert report['unbounded_suffix_words']==1
    first,second=report['intervals']
    assert (first['start_ms'],first['end_ms'])==(0,20000)
    assert first['transcript_fragments'][0]['text']=='First part '
    assert first['speaker_count']==1 and not first['speaker_isolated']
    assert second['speaker_count']==2
    assert second['flags']==['multiple-transcribed-speakers','publisher-incident']
    assert [p['text'] for p in second['transcript_fragments']]==['second part','question',' response ']
    assert '01234' not in json.dumps(report)
    assert 'informantTLSG01' not in json.dumps(report)


@pytest.mark.parametrize('raw',[
    document(utterance(anchor(20)+anchor(0))),
    document(utterance(anchor(0)+anchor(0))),
    document(utterance(anchor(0)+anchor(20),'unknown')),
    document(utterance(anchor(0)+'<incident>'+anchor(20)+'</incident>')),
    b'<!DOCTYPE TEI SYSTEM "http://example.invalid/evil.dtd">'+document(BODY),
    document(BODY).replace(b'necteortho',b'phonetic'),
])
def test_invalid_alignment_rejected(raw):
    with pytest.raises(ValueError):
        decte.parse(raw,interview=ID)


def test_no_extrapolated_timing_without_anchors():
    report=decte.parse(document(utterance('untimed words')),interview=ID)
    assert report['intervals']==[]
    assert report['unbounded_prefix_words']==2
    assert report['alignment_status']=='no-closed-intervals'


def test_pinned_local_interview(owned_tmp):
    xml=owned_tmp/'interview.xml'
    xml.write_bytes(document(BODY))
    audio=owned_tmp/'interview.wav'
    with wave.open(str(audio),'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b'\x00\x00'*(8000*40))
    output=owned_tmp/'private.json'
    opts={'interview':ID,'xml_sha256':cv.file_sha(xml),'audio_sha256':cv.file_sha(audio)}
    with pytest.raises(PermissionError):
        decte.import_interview(xml,audio,output,**opts)
    report=decte.import_interview(xml,audio,output,acknowledge=True,**opts)
    assert report['audio_metadata']['duration_ms']==40000
    assert report['audio_metadata']['duration_basis']=='wav-header-only'
    assert report['pairing_basis']=='operator-supplied-pinned-pair'
    assert not report['audio_decoded'] and not report['training_eligible']
    assert cv.read_json(output,65536)==report
    assert str(audio) not in output.read_text()
    assert str(xml) not in output.read_text()
    with pytest.raises(ValueError):
        decte.import_interview(xml,audio,output,acknowledge=True,**opts)
    with wave.open(str(audio),'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b'\x00\x00'*8000)
    with pytest.raises(ValueError,match='Audio digest'):
        decte.import_interview(xml,audio,owned_tmp/'changed.json',acknowledge=True,**opts)
    opts['audio_sha256']=cv.file_sha(audio)
    with pytest.raises(ValueError,match='exceeds WAV'):
        decte.import_interview(xml,audio,owned_tmp/'short.json',acknowledge=True,**opts)
    assert not (owned_tmp/'short.json').exists()
