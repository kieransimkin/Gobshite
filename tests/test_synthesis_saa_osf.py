"""Network-free acquisition contracts; no real archive audio in CI."""
import copy
import io
import json
from urllib.error import URLError

import pytest

from gobshite import synthesis_saa_osf as osf
from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_qualification as q

RAW=b'synthetic audio'
TEXT=b'synthetic transcript'


def spec(fmt='flac',raw=RAW):
    return {'format':fmt,'project':osf.PROJECTS[fmt],'file_id':'a'*24,
            'version':2,'size':len(raw),'sha256':saa.digest(raw)}


def row(ident='a'):
    return {'id':ident,'source_group_sha256':q.digest(ident),'audio':spec(),
            'transcription':spec('txt',TEXT)}


def manifest(*rows):
    return {'schema':osf.SCHEMA,'rights_acknowledgement':
            'Synthetic private research fixtures only, no archive audio.',
            'items':list(rows)}


class Response(io.BytesIO):
    status=200
    def __init__(self,raw,location,headers=None):
        super().__init__(raw)
        self.location=location
        self.headers={} if headers is None else headers
    def geturl(self):
        return self.location


class Opener:
    def __init__(self,raw,headers=None,location=None):
        self.raw,self.headers,self.location=raw,headers,location
    def open(self,request,timeout):
        assert request.get_method()=='GET'
        assert timeout==osf.TIMEOUT
        return Response(self.raw,self.location or request.full_url,self.headers)


def test_only_official_projects_versions_and_pins():
    doc=manifest(row())
    assert osf.validate(doc)==doc['items']
    assert osf.url(spec())=='https://files.osf.io/v1/resources/e2j5y/providers/osfstorage/'+'a'*24+'?version=2&direct'
    for key,value in [('project','other'),('file_id','../../escape'),('version',0),
                      ('sha256',''),('size',0)]:
        bad=copy.deepcopy(doc)
        bad['items'][0]['audio'][key]=value
        with pytest.raises(ValueError):
            osf.validate(bad)
    with pytest.raises(ValueError):
        osf.validate(manifest(row(),row()))


def test_verified_download_and_no_overwrite(tmp_path):
    path=tmp_path/'file.flac'
    receipt=osf.download(spec(),path,opener=Opener(RAW))
    assert path.read_bytes()==RAW
    assert receipt['sha256']==saa.digest(RAW)
    assert receipt['version']==2
    with pytest.raises(FileExistsError):
        osf.download(spec(),path,opener=Opener(RAW))
    assert path.read_bytes()==RAW


@pytest.mark.parametrize('raw,headers,location,reason',[
    (RAW+b'x',None,None,'size-mismatch'),
    (RAW[:-1],None,None,'size-mismatch'),
    (b'x'*len(RAW),None,None,'sha256-mismatch'),
    (RAW,{'Content-Length':'1'},None,'response-size'),
    (RAW,{'Content-Encoding':'gzip'},None,'response-size'),
    (RAW,None,'https://elsewhere.invalid/file','unexpected-response'),
])
def test_unverified_download_removed(tmp_path,raw,headers,location,reason):
    path=tmp_path/'file.flac'
    with pytest.raises(osf.Rejected,match=reason):
        osf.download(spec(),path,opener=Opener(raw,headers,location))
    assert not path.exists()


def test_redirect_and_network_failure_are_not_followed(tmp_path):
    with pytest.raises(osf.Rejected,match='redirect-refused'):
        osf.NoRedirect().redirect_request(None,None,302,None,None,'https://elsewhere.invalid')
    class Offline:
        def open(self,*args,**kwargs):
            raise URLError('offline fixture')
    with pytest.raises(osf.Rejected,match='network-error'):
        osf.download(spec(),tmp_path/'file.flac',opener=Offline())


def test_acquire_hands_only_verified_complete_candidates_to_preparation(tmp_path):
    a,b=row('a'),row('b')
    b['transcription']['file_id']='b'*24
    def fetch(item,path):
        if item['file_id']=='b'*24:
            raise osf.Rejected('http-error')
        raw=TEXT if item['format']=='txt' else RAW
        path.write_bytes(raw)
        return {**item,'url':osf.url(item)}
    def prepare(root,doc,destination,*,limit):
        assert limit==2
        assert [r['id'] for r in doc['items']]==['a']
        assert (root/'a/original.flac').read_bytes()==RAW
        assert (root/'a/transcription.txt').read_bytes()==TEXT
        assert not (root/'b').exists()
        destination.mkdir()
        return {'selected_count':1}
    output=tmp_path/'bundle'
    report=osf.acquire(manifest(a,b),output,limit=2,fetch=fetch,prepare=prepare)
    assert report['status_counts']=={'acquired':1,'http-error':1}
    assert report['acquired_count']==report['selected_count']==1
    assert not report['training_authorized']
    assert json.loads((output/'report.json').read_text())==report


def test_all_failed_preserves_report_without_preparing(tmp_path):
    def fail(*args):
        raise osf.Rejected('network-error')
    def forbidden(*args,**kwargs):
        pytest.fail('No eligible download')
    report=osf.acquire(manifest(row()),tmp_path/'bundle',fetch=fail,prepare=forbidden)
    assert report['acquired_count']==report['selected_count']==0
    assert report['preparation_report_sha256'] is None
