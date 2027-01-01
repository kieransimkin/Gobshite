"""Synthetic publisher metadata, transport and acquisition receipts."""
import hashlib
import io
import json
from types import SimpleNamespace

import pytest

from gobshite import librivox_acquisition as lv
from gobshite import licensed_acquisition as manager
from gobshite import licensed_acquisition_schedule as schedule


def metadata(item,*,derivative=False):
    files=[]
    for n,name in enumerate(lv.WORKS[item][1]):
        data=name.encode()
        files.append({'name':name,'source':'derivative' if derivative and n==0 else 'original',
                      'size':str(len(data)),
                      'md5':hashlib.md5(data,usedforsecurity=False).hexdigest(),
                      'sha1':hashlib.sha1(data,usedforsecurity=False).hexdigest()})
    files.append({'name':'unlisted.mp3','source':'original'})
    return json.dumps({'metadata':{'identifier':item},'files':files}).encode()


def snapshots(**kw):
    return {item:metadata(item,**kw) for item in lv.WORKS}


def test_discovery_filters_derivatives_and_unlisted_files():
    doc=lv.discover(snapshots(derivative=True))
    assert doc['publisher_leads']==10
    assert len(doc['source_rows'])==8
    assert doc['training_eligible'] is False
    assert all(r['accent_confirmed'] is False and r['training_eligible'] is False
               for r in doc['source_rows'])
    assert all(r['file'] in lv.WORKS[r['archive_item']][1] for r in doc['source_rows'])


def test_missing_hash_and_duplicate_records_fail_closed():
    item=next(iter(lv.WORKS))
    doc=json.loads(metadata(item))
    doc['files'][0].pop('md5')
    with pytest.raises(ValueError,match='integrity digests'):
        lv.parse_metadata(item,json.dumps(doc).encode())
    doc=json.loads(metadata(item))
    doc['files'].append(doc['files'][0])
    with pytest.raises(ValueError,match='Repeated publisher'):
        lv.parse_metadata(item,json.dumps(doc).encode())


def test_wrong_metadata_identifier_and_duplicate_json_keys():
    item=next(iter(lv.WORKS))
    doc=json.loads(metadata(item))
    doc['metadata']['identifier']='other'
    with pytest.raises(ValueError,match='Invalid publisher'):
        lv.parse_metadata(item,json.dumps(doc).encode())
    with pytest.raises(ValueError,match='Duplicate archive'):
        lv.parse_metadata(item,b'{"metadata":{},"metadata":{}}')


def test_restricted_archive_redirects():
    item=next(iter(lv.WORKS))
    name=next(iter(lv.WORKS[item][1]))
    suffix=item+'/'+name
    assert lv.destination(lv.BASE+suffix,item,name)
    assert lv.destination('https://ia123456.us.archive.org/20/items/'+suffix,item,name)
    assert lv.destination(lv.METADATA+item,item)
    for url in ('https://archive.org.evil.test/download/'+suffix,
                'http://www.archive.org/download/'+suffix,
                'https://ia123.us.archive.org/20/items/other/'+name,
                'https://archive.org/download/'+suffix+'?redirect=1',
                'https://archive.org/download/'+suffix+'/extra'):
        assert not lv.destination(url,item,name)


class Response(io.BytesIO):
    status=200
    def __init__(self,raw,url,size):
        super().__init__(raw)
        self.url=url
        self.headers={'Content-Length':str(size)}
    def geturl(self):
        return self.url


class Opener:
    def __init__(self,raw,url,size):
        self.response=Response(raw,url,size)
    def open(self,request,timeout):
        assert request.full_url==self.response.url
        return self.response


def ample(monkeypatch):
    monkeypatch.setattr(lv.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))


def test_checksum_verified_publication_and_partial_retention(owned_tmp,monkeypatch):
    ample(monkeypatch)
    row=lv.discover(snapshots())['source_rows'][0]
    good=owned_tmp/'good';good.mkdir()
    raw=row['file'].encode()
    result=lv.fetch_original(good,row,opener=Opener(raw,row['url'],len(raw)))
    assert result['actual_sha256']==hashlib.sha256(raw).hexdigest()
    assert (good/row['file']).read_bytes()==raw
    bad=owned_tmp/'bad';bad.mkdir()
    with pytest.raises(ValueError,match='checksum differs'):
        lv.fetch_original(bad,row,opener=Opener(b'x'*len(raw),row['url'],len(raw)))
    assert (bad/(row['file']+'.part')).is_file()
    assert not (bad/row['file']).exists()
    interrupted=owned_tmp/'interrupted';interrupted.mkdir()
    with pytest.raises(OSError,match='Interrupted'):
        lv.fetch_original(interrupted,row,opener=Opener(raw[:2],row['url'],len(raw)))
    assert (interrupted/(row['file']+'.part')).read_bytes()==raw[:2]


def test_manager_acquisition_receipt_and_reuse(owned_tmp,monkeypatch):
    ample(monkeypatch)
    calls=[]
    monkeypatch.setattr(lv,'fetch_metadata',metadata)
    def original(root,row,*,progress):
        raw=row['file'].encode()
        calls.append(row['id'])
        return fetch(root,row,opener=Opener(raw,row['url'],len(raw)),progress=progress)
    fetch=lv.fetch_original
    monkeypatch.setattr(lv,'fetch_original',original)
    root=owned_tmp/'source'
    inv=owned_tmp/'inventory.json'
    inv.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,
        'sources':[{'id':'regional-lv','kind':'librivox-source','directory':str(root)}]}))
    _,entries=manager.load(inv)
    entry=entries['regional-lv']
    assert manager.local_status(entry)['status']=='not-provisioned'
    assert schedule.enough_space(entry)
    with pytest.raises(PermissionError):
        manager.acquire(entry)
    assert not root.exists()
    assert manager.acquire(entry,acknowledge=True)['original_files']==10
    assert manager.local_status(entry)['status']=='receipt-present'
    assert manager.acquire(entry,acknowledge=True)['status']=='publisher-assets-verified'
    assert len(calls)==10
    assert manager.CATALOGUE['librivox']['intake']=='audit'
    assert manager.intake_root(entry)==root
    assert manager.CATALOGUE['librivox-source']['intake']=='plan-prepare'
    row=lv.receipt(root)['rows'][0]
    file=root/row['file']
    file.write_bytes(b'x'*row['size'])
    assert manager.local_status(entry)['status']=='receipt-present'
    with pytest.raises(ValueError,match='Retained original checksum'):
        manager.local_status(entry,verify_bytes=True)


def test_incomplete_acquisition_is_not_replayed(owned_tmp,monkeypatch):
    root=owned_tmp/'source';root.mkdir()
    (root/'file.part').write_bytes(b'fixture')
    monkeypatch.setattr(lv,'fetch_metadata',lambda *a:pytest.fail('Unexpected replay'))
    with pytest.raises(ValueError,match='Inspect incomplete acquisition'):
        lv.acquire(root,acknowledge=True)



def test_schedule_accepts_source_without_network(owned_tmp,monkeypatch):
    state=owned_tmp/'workspace'/'.gobshite';state.mkdir(parents=True)
    root=owned_tmp/'source'
    inv=owned_tmp/'inventory.json'
    inv.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,
        'sources':[{'id':'regional-lv','kind':'librivox-source','directory':str(root)}]}))
    cfg=owned_tmp/'schedule.json'
    cfg.write_text(json.dumps({'schema':schedule.SCHEMA,'inventory':str(inv),
        'inventory_sha256':lv.cv.file_sha(inv),'sources':['regional-lv'],
        'acknowledge_source_terms':True,'interval_seconds':900,'timeout_seconds':3600}))
    monkeypatch.setattr(lv,'fetch_metadata',lambda *a:pytest.fail('Unexpected network discovery'))
    parsed=schedule.load(cfg,state)
    assert parsed['entries']['regional-lv']['kind']=='librivox-source'
    assert manager.status(parsed['entries'])['sources'][0]['status']=='not-provisioned'
    assert not root.exists()
