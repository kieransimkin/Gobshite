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


@pytest.mark.parametrize('field,value',[
    ('sha256','0'*64),('url','https://elsewhere.invalid/file'),
    ('version',2.0),('size',float(len(RAW))),('file_id','f'*24),
])
def test_contradictory_fetch_receipt_rejected(tmp_path,field,value):
    def fetch(item,path):
        path.write_bytes(TEXT if item['format']=='txt' else RAW)
        receipt={**item,'url':osf.url(item)}
        if item['format']=='flac':
            receipt[field]=value
        return receipt
    def forbidden(*args,**kwargs):
        pytest.fail('Contradictory receipt must not reach preparation')
    out=tmp_path/'acquisition'
    report=osf.acquire(manifest(row()),out,fetch=fetch,prepare=forbidden)
    assert report['status_counts']=={'receipt-mismatch':1}
    assert not (out/'downloads/a').exists()


def test_real_encoded_acquisition_and_second_local_preparation(tmp_path):
    import math
    import shutil
    import struct
    import subprocess
    import wave
    from gobshite import synthesis_saa_batch as batch
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Local FFmpeg toolchain unavailable')
    def encode(name,frequency=233,rate=24000,compression=5):
        wav=tmp_path/(name+'.wav')
        flac=tmp_path/(name+'.flac')
        pcm=b''.join(struct.pack('<h',int(12000*math.sin(2*math.pi*frequency*i/rate)))
                     for i in range(rate))*4
        with wave.open(str(wav),'wb') as w:
            w.setparams((1,2,rate,0,'NONE','not compressed'))
            w.writeframes(pcm)
        subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(wav),
                        '-compression_level',str(compression),str(flac)],check=True,timeout=30)
        return flac.read_bytes(),saa.digest(pcm)
    original,pcm=encode('base')
    other,pcm2=encode('other',frequency=311)
    alternate,_=encode('alternate',compression=0)
    assert alternate!=original
    low,_=encode('low',rate=16000)
    objects={}
    rows=[]
    def add(name,raw,actual,with_text=False):
        audio=dict(spec('flac',raw),file_id=f'{len(rows)+1:024x}')
        objects[osf.url(audio)]=actual
        text=dict(spec('txt',TEXT),file_id='f'*24) if with_text else None
        if text:
            objects[osf.url(text)]=TEXT
        rows.append(dict(id=name,source_group_sha256=q.digest(name),audio=audio,transcription=text))
    add('good',original,original,True)
    add('duplicate-original',original,original)
    add('duplicate-pcm',alternate,alternate)
    add('low',low,low)
    add('corrupt-hash',other,b'x'*len(other))
    add('network',other,None)
    add('deferred',other,other)
    calls=[]
    class Transport:
        def open(self,request,timeout):
            calls.append(request.full_url)
            raw=objects[request.full_url]
            if raw is None:
                raise URLError('synthetic failure')
            return Response(raw,request.full_url)
    def fetch(item,path):
        return osf.download(item,path,opener=Transport())
    out=tmp_path/'acquisition'
    report=osf.acquire(manifest(*rows),out,limit=1,fetch=fetch)
    assert report['status_counts']=={'acquired':5,'sha256-mismatch':1,'network-error':1}
    assert not (out/'downloads/corrupt-hash').exists()
    assert not (out/'downloads/network').exists()
    local=json.loads((out/'reference-bundle/candidates.json').read_text())
    target=tmp_path/'second-preparation'
    result=batch.build(out/'downloads',local,target)
    assert result['status_counts']=={'selected':2,'duplicate-original':1,
                                    'duplicate-decoded-pcm':1,'unsupported-native-rate':1}
    prepared=json.loads((target/'prepared.json').read_text())
    assert [r['pcm_sha256'] for r in prepared['items']]==[pcm,pcm2]
    assert prepared['items'][0]['transcription_sha256']==saa.digest(TEXT)
    assert len(calls)==8
    assert not report['training_authorized'] and not result['training_authorized']
