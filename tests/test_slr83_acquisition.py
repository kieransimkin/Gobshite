"""Offline publisher provisioning fixtures; no real audio or HTTP traffic."""
import hashlib
import io
import json
from types import SimpleNamespace
import stat
import zipfile

import pytest

from gobshite import slr83_acquisition as slr
from gobshite import licensed_acquisition as manager
from gobshite import licensed_acquisition_schedule as scheduler


LICENSE=b'Attribution-ShareAlike 4.0 International\nfixture'
INDEX=b'line,opaque_id,transcript\n'
ABOUT=b'Midlands English female; line_index.csv'


def make_zip(extra=()):
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as archive:
        archive.writestr('LICENSE',LICENSE)
        archive.writestr('line_index.csv',INDEX)
        archive.writestr('fixture.wav',b'synthetic audio')
        for name,raw in extra:
            archive.writestr(name,raw)
    return stream.getvalue()


def assets():
    return {'about.html':ABOUT,'publisher-LICENSE':LICENSE,
            'line_index_all.csv':INDEX,slr.ARCHIVE:make_zip()}


def ample(monkeypatch):
    monkeypatch.setattr(slr.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))


def fake_fetch(monkeypatch):
    calls=[]
    files=assets()
    def fetch(root,name,*,progress):
        raw=files[name]
        (root/name).write_bytes(raw)
        calls.append(name)
        return {'url':slr.BASE+slr.REMOTE[name],'bytes':len(raw),
                'sha256':hashlib.sha256(raw).hexdigest()}
    monkeypatch.setattr(slr,'fetch',fetch)
    return calls


def test_acquisition_receipt_retains_original_metadata_and_reuses_bytes(owned_tmp,monkeypatch):
    root=owned_tmp/'source'
    ample(monkeypatch)
    calls=fake_fetch(monkeypatch)
    with pytest.raises(PermissionError):
        slr.acquire(root)
    assert not root.exists()
    result=slr.acquire(root,acknowledge=True)
    assert calls==list(slr.LIMITS)
    assert result['published_sha256'] is None and result['crc_verified'] is True
    assert result['training_eligible'] is False
    assert result['archive_members']==3
    assert (root/'LICENSE').read_bytes()==LICENSE
    assert (root/'line_index.csv').read_bytes()==INDEX
    assert not list(root.glob('*.wav'))
    assert slr.acquire(root,acknowledge=True)==result
    assert calls==list(slr.LIMITS)


def test_archive_same_size_mutation_is_detected_by_full_verify(owned_tmp,monkeypatch):
    root=owned_tmp/'source'
    ample(monkeypatch)
    fake_fetch(monkeypatch)
    slr.acquire(root,acknowledge=True)
    archive=root/slr.ARCHIVE
    raw=archive.read_bytes()
    archive.write_bytes(b'x'*len(raw))
    assert slr.receipt(root)['archive_members']==3
    with pytest.raises((ValueError,zipfile.BadZipFile)):
        slr.receipt(root,verify_bytes=True)


@pytest.mark.parametrize('name',['../escape.wav','a/child.wav','a\\child.wav',
                                 'FIXTURE.WAV','unexpected.txt'])
def test_reject_unsafe_or_unsupported_members(owned_tmp,name):
    archive=owned_tmp/'archive.zip'
    archive.write_bytes(make_zip([(name,b'fixture')]))
    with pytest.raises(ValueError):
        slr.inspect_archive(archive)


def test_reject_symlink_member(owned_tmp):
    info=zipfile.ZipInfo('link.wav')
    info.create_system=3
    info.external_attr=(stat.S_IFLNK|0o777)<<16
    archive=owned_tmp/'archive.zip'
    archive.write_bytes(make_zip([(info,b'outside')]))
    with pytest.raises(ValueError,match='Unsafe'):
        slr.inspect_archive(archive)


class Response(io.BytesIO):
    status=200
    def __init__(self,raw,url,expected=None):
        super().__init__(raw)
        self.url=url
        self.headers={'Content-Length':str(len(raw) if expected is None else expected)}
    def geturl(self):
        return self.url


class Opener:
    def __init__(self,response):
        self.response=response
    def open(self,request,timeout):
        assert request.full_url==slr.BASE+'about.html'
        return self.response


def test_download_pins_actual_bytes_and_preserves_partial_on_failure(owned_tmp,monkeypatch):
    ample(monkeypatch)
    root=owned_tmp/'source';root.mkdir()
    url=slr.BASE+'about.html'
    result=slr.fetch(root,'about.html',opener=Opener(Response(ABOUT,url)))
    assert result['sha256']==hashlib.sha256(ABOUT).hexdigest()
    other=owned_tmp/'other';other.mkdir()
    with pytest.raises(OSError,match='Interrupted'):
        slr.fetch(other,'about.html',opener=Opener(Response(ABOUT[:4],url,len(ABOUT))))
    assert (other/'about.html.part').read_bytes()==ABOUT[:4]
    assert not (other/'about.html').exists()
    with pytest.raises(ValueError,match='Incomplete'):
        slr.acquire(other,acknowledge=True)


def test_manager_and_schedule_use_distinct_source_adapter(owned_tmp,monkeypatch):
    root=owned_tmp/'source'
    inv=owned_tmp/'inventory.json'
    inv.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,
        'sources':[{'id':'midlands','kind':'slr83-source','directory':str(root)}]}))
    _,entries=manager.load(inv)
    entry=entries['midlands']
    assert manager.CATALOGUE['slr83']['intake']=='audit'
    assert manager.local_status(entry)['status']=='not-provisioned'
    monkeypatch.setattr(scheduler.shutil,'disk_usage',
                        lambda _:SimpleNamespace(free=scheduler.SLR83_FREE))
    assert scheduler.enough_space(entry)
    calls=fake_fetch(monkeypatch)
    assert manager.acquire(entry,acknowledge=True)['status']=='acquired'
    status=manager.local_status(entry)
    assert status['status']=='receipt-present'
    assert status['published_checksum_available'] is False
    assert manager.acquire(entry,acknowledge=True)['status']=='publisher-assets-verified'
    assert calls==list(slr.LIMITS)
    assert manager.intake_root(entry)==root
    assert manager.CATALOGUE['slr83-source']['intake']=='plan-prepare'



def test_regional_catalogue_and_authorized_archive_binding(owned_tmp,monkeypatch):
    assert len(slr.ARCHIVES)==11
    assert sum(count for _,_,count in slr.ARCHIVES.values())==17877
    names=[r['archives'] for r in manager.catalogue()['sources'] if r['kind']=='slr83-source'][0]
    assert {r['archive'] for r in names}==set(slr.ARCHIVES)
    root=owned_tmp/'source'
    archive='southern_english_male.zip'
    files={'about.html':b'Southern English male; line_index.csv',
           'publisher-LICENSE':LICENSE,'line_index_all.csv':INDEX,archive:make_zip()}
    calls=[]
    def fetch(root,name,*,progress):
        raw=files[name]
        (root/name).write_bytes(raw)
        calls.append(name)
        return {'url':slr.BASE+slr.remote(name),'bytes':len(raw),
                'sha256':hashlib.sha256(raw).hexdigest()}
    monkeypatch.setattr(slr,'fetch',fetch)
    ample(monkeypatch)
    inv=owned_tmp/'inventory.json'
    entry={'id':'south','kind':'slr83-source','directory':str(root),'archive':archive}
    def inventory(row):
        inv.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,'sources':[row]}))
        return manager.load(inv)[1]['south']
    item=inventory(entry)
    initial=manager.acquire(item,acknowledge=True)
    assert initial['archive']==archive
    assert initial['published_checksum_available'] is False
    assert calls==list(slr.limits(archive))
    verified=manager.local_status(item,verify_bytes=True)
    for key in ('archive','archive_members','archive_bytes','receipt_sha256','published_checksum_available'):
        assert initial[key]==verified[key]
    reused=manager.acquire(item,acknowledge=True)
    assert reused==verified
    assert calls==list(slr.limits(archive))
    with pytest.raises(ValueError,match='archive differs'):
        manager.local_status(inventory({**entry,'archive':slr.ARCHIVE}))
    with pytest.raises(ValueError,match='Unknown OpenSLR archive'):
        inventory({**entry,'archive':'../unauthorized.zip'})


def test_large_archive_storage_preflight(owned_tmp,monkeypatch):
    root=owned_tmp/'source'
    monkeypatch.setattr(scheduler.shutil,'disk_usage',
                        lambda _:SimpleNamespace(free=scheduler.SLR83_FREE))
    entry={'id':'regional','kind':'slr83-source','directory':root}
    assert scheduler.enough_space(entry)
    assert not scheduler.enough_space({**entry,'archive':'southern_english_male.zip'})
    monkeypatch.setattr(scheduler.shutil,'disk_usage',
                        lambda _:SimpleNamespace(free=15*2**30))
    assert scheduler.enough_space({**entry,'archive':'southern_english_male.zip'})
