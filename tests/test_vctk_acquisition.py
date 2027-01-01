"""Synthetic local download/extraction contracts; no live publisher traffic."""
import hashlib
import io
from pathlib import Path
import stat
from types import SimpleNamespace
import zipfile

import pytest

from gobshite import vctk_acquisition as acq


class Response(io.BytesIO):
    def __init__(self,data,status,headers,url):
        super().__init__(data)
        self.status=status
        self.headers=headers
        self.url=url

    def geturl(self):
        return self.url


class Opener:
    def __init__(self,response):
        self.response=response
        self.requests=[]

    def open(self,request,timeout):
        self.requests.append(request)
        return self.response


@pytest.fixture
def download(owned_tmp,monkeypatch):
    payload=b'publisher fixture'
    ident=acq.FILES['README.txt'][0]
    monkeypatch.setattr(acq,'FILES',{'README.txt':(
        ident,hashlib.md5(payload,usedforsecurity=False).hexdigest(),1024)})
    monkeypatch.setattr(acq.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))
    return owned_tmp,payload,acq.BASE+ident+'/download'


def test_initial_download_and_verified_reuse(download):
    root,payload,url=download
    opener=Opener(Response(payload,200,{'Content-Length':str(len(payload))},url))
    result=acq.fetch(root,'README.txt',opener=opener)
    assert result['sha256']==hashlib.sha256(payload).hexdigest()
    assert (root/'README.txt').read_bytes()==payload
    assert not (root/'README.txt.part').exists()
    assert acq.fetch(root,'README.txt',opener=object())==result


def test_resume_confirmed_range(download):
    root,payload,url=download
    part=root/'README.txt.part'
    part.write_bytes(payload[:5])
    opener=Opener(Response(payload[5:],206,{'Content-Length':str(len(payload)-5),
        'Content-Range':f'bytes 5-{len(payload)-1}/{len(payload)}'},url))
    acq.fetch(root,'README.txt',opener=opener)
    assert opener.requests[0].get_header('Range')=='bytes=5-'
    assert (root/'README.txt').read_bytes()==payload


@pytest.mark.parametrize('status,range_header',[(200,None),(206,'bytes 0-16/17'),
                                                (206,'bytes 5-14/17')])
def test_invalid_resume_does_not_change_partial(download,status,range_header):
    root,payload,url=download
    part=root/'README.txt.part';part.write_bytes(payload[:5])
    headers={'Content-Length':str(len(payload)-5)}
    if range_header is not None:
        headers['Content-Range']=range_header
    with pytest.raises(ValueError):
        acq.fetch(root,'README.txt',opener=Opener(Response(payload[5:],status,headers,url)))
    assert part.read_bytes()==payload[:5]
    assert not (root/'README.txt').exists()


def test_truncation_and_checksum_failure_retain_partial(download):
    root,payload,url=download
    headers={'Content-Length':str(len(payload))}
    with pytest.raises(OSError,match='Interrupted'):
        acq.fetch(root,'README.txt',opener=Opener(Response(payload[:5],200,headers,url)))
    part=root/'README.txt.part'
    assert part.read_bytes()==payload[:5]
    with pytest.raises(ValueError,match='checksum mismatch'):
        acq.fetch(root,'README.txt',opener=Opener(Response(b'x'*(len(payload)-5),206,
            {'Content-Length':str(len(payload)-5),
             'Content-Range':f'bytes 5-{len(payload)-1}/{len(payload)}'},url)))
    assert part.exists() and not (root/'README.txt').exists()


def test_complete_partial_recovered_without_network(download):
    root,payload,_=download
    (root/'README.txt.part').write_bytes(payload)
    acq.fetch(root,'README.txt',opener=object())
    assert (root/'README.txt').read_bytes()==payload


def make_archive(path,extra=()):
    with zipfile.ZipFile(path,'w') as z:
        z.writestr('VCTK-Corpus-0.92/speaker-info.txt','fixture')
        z.writestr('VCTK-Corpus-0.92/txt/p225/p225_001.txt','fixture')
        z.writestr('VCTK-Corpus-0.92/wav48_silence_trimmed/p225/p225_001_mic2.flac','fixture')
        z.writestr('VCTK-Corpus-0.92/wav48_silence_trimmed/p225/p225_001_mic1.flac','skip')
        for name,data in extra:
            if isinstance(name,str):
                # ZipInfo normalizes Windows separators on construction.
                # Retain the literal malformed central-directory member.
                info=zipfile.ZipInfo(name)
                info.filename=name
                info.orig_filename=name
                name=info
            z.writestr(name,data)


def test_extract_selected_subset_and_preserve_original(owned_tmp,monkeypatch):
    archive=owned_tmp/'source.zip'
    make_archive(archive)
    for name in ('README.txt','license_text.txt'):
        (owned_tmp/name).write_text('fixture')
    monkeypatch.setattr(acq.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))
    monkeypatch.setattr(acq.vctk,'metadata',lambda root:assert_metadata(root))
    result=acq.extract(owned_tmp,archive)
    assert result['selected_members']==3
    assert archive.exists()
    assert (owned_tmp/'corpus'/'license_text.txt').exists()
    assert not list((owned_tmp/'corpus').rglob('*mic1.flac'))


def assert_metadata(root):
    assert (root/'speaker-info.txt').is_file()
    assert (root/'README.txt').is_file()


@pytest.mark.parametrize('name',['../escape','/absolute','a\\escape','a/../escape',
    'VCTK-Corpus-0.92/SPEAKER-INFO.TXT','speaker-info.txt'])
def test_unsafe_or_ambiguous_archive_rejected(owned_tmp,name):
    archive=owned_tmp/'source.zip'
    make_archive(archive,[(name,'bad')])
    with zipfile.ZipFile(archive) as z,pytest.raises(ValueError):
        acq.members(z)
    assert not (owned_tmp/'corpus').exists()


def test_symlink_member_rejected_even_if_not_selected(owned_tmp):
    archive=owned_tmp/'source.zip'
    info=zipfile.ZipInfo('unselected-link')
    info.create_system=3
    info.external_attr=(stat.S_IFLNK|0o777)<<16
    make_archive(archive,[(info,'/tmp')])
    with zipfile.ZipFile(archive) as z,pytest.raises(ValueError,match='member type'):
        acq.members(z)


def test_permission_required_before_directory_creation(owned_tmp):
    dest=owned_tmp/'new'
    with pytest.raises(PermissionError):
        acq.acquire(dest)
    assert not dest.exists()


def test_redirect_scope():
    with pytest.raises(ValueError):
        acq.official_url('https://example.com/file')
    ident=acq.FILES['README.txt'][0]
    assert acq.official_url(acq.BASE+ident+'/download')



def test_concurrent_download_disk_pressure_retains_partial(download,monkeypatch):
    root,payload,url=download
    free=iter([16*2**30,0])
    monkeypatch.setattr(acq.shutil,'disk_usage',lambda _:SimpleNamespace(free=next(free)))
    monkeypatch.setattr(acq,'CHUNK',5)
    clock=iter([0,11])
    monkeypatch.setattr(acq.time,'monotonic',lambda:next(clock))
    with pytest.raises(ValueError,match='Concurrent disk use reduced download'):
        acq.fetch(root,'README.txt',opener=Opener(Response(
            payload,200,{'Content-Length':str(len(payload))},url)))
    assert (root/'README.txt.part').read_bytes()==payload[:5]
    assert not (root/'README.txt').exists()


def test_concurrent_extraction_disk_pressure_never_publishes(owned_tmp,monkeypatch):
    archive=owned_tmp/'source.zip'
    make_archive(archive)
    for name in ('README.txt','license_text.txt'):
        (owned_tmp/name).write_text('fixture')
    free=iter([16*2**30,0])
    monkeypatch.setattr(acq.shutil,'disk_usage',lambda _:SimpleNamespace(free=next(free)))
    clock=iter([0,11])
    monkeypatch.setattr(acq.time,'monotonic',lambda:next(clock))
    with pytest.raises(ValueError,match='Concurrent disk use reduced extraction'):
        acq.extract(owned_tmp,archive)
    assert archive.exists()
    assert not (owned_tmp/'corpus').exists()
