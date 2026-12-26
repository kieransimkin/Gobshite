from pathlib import Path
import wave
import pytest

from gobshite import radio_capture as rc
from gobshite.dataset import read_jsonl
from gobshite.geezer_media import file_hash


def test_capture_receipt_and_no_overwrite(owned_tmp, monkeypatch):
    monkeypatch.setattr(rc.shutil,'which',lambda name:'/fixture/ffmpeg')
    def receive(url,path,seconds):
        assert seconds==60
        path.write_bytes(b'fixture')
        return 'mp3','2026-12-26T10:00:00+00:00','2026-12-26T10:01:00+00:00',7
    def decode(raw,wav,fmt,seconds,exe):
        assert raw.read_bytes()==b'fixture'
        with wave.open(str(wav),'wb') as f:
            f.setparams((1,2,16000,0,'NONE','not compressed'))
            f.writeframes(b'\0\0'*16000)
    target=owned_tmp/'sample with spaces'
    args=dict(permission_evidence='Fixture permission for recording and retention',
              receiver=receive,decoder=decode)
    report=rc.capture('radioreverb','https://example.org/stream.mp3',target,**args)
    assert report['review']=='pending' and not report['training_eligible']
    assert not report['speech_confirmed'] and not report['speaker_confirmed']
    assert report['audio']['sha256']==file_hash(target/'sample.wav')
    assert read_jsonl(target/'receipt.jsonl')[0]['audio']==report['audio']
    assert sorted(p.name for p in target.iterdir())==['receipt.jsonl','sample.wav']
    with pytest.raises(FileExistsError):
        rc.capture('radioreverb','https://example.org/stream.mp3',target,**args)


@pytest.mark.parametrize('url',['http://example.org/a','https://user:pass@example.org/a',
                                'https://example.org/a?token=x','https://example.org:81/a',
                                'https://example.org/a#fragment'])
def test_unsupported_url(url):
    with pytest.raises(ValueError):
        rc.stream_url(url)


def test_private_destination_refused(owned_tmp, monkeypatch):
    monkeypatch.setattr(rc.socket,'getaddrinfo',lambda *a,**k:[(2,1,6,'',('127.0.0.1',443))])
    with pytest.raises(PermissionError):
        rc.receive('https://example.org/stream',owned_tmp/'raw',60)
    assert not (owned_tmp/'raw').exists()


def test_permission_and_duration_required(owned_tmp):
    with pytest.raises(PermissionError):
        rc.capture('radioreverb','https://example.org/a',owned_tmp/'bad',permission_evidence='')
    with pytest.raises(ValueError):
        rc.capture('radioreverb','https://example.org/a',owned_tmp/'bad',seconds=121,
                   permission_evidence='Fixture permission for recording and retention')
