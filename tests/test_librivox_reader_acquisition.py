"""Synthetic reader plan, original transfer and replay tests."""
import hashlib
import io
import json
from types import SimpleNamespace

import pytest

from gobshite import librivox_acquisition as lv
from gobshite import librivox_reader_acquisition as acquisition
from gobshite import librivox_reader_discovery as discovery


def catalogue():
    def track(ident,reader,file):
        return {'id':str(ident),'language':'English','readers':[{'reader_id':reader}],
                'file_name':file}
    def book(ident,item,tracks):
        return {'id':str(ident),'language':'English',
                'url_librivox':f'https://librivox.org/book-{ident}/',
                'url_iarchive':f'https://archive.org/details/{item}','sections':tracks}
    return json.dumps({'books':[
        book(1,'one',[track(1,'2487','one.mp3'),track(2,'7315','two.mp3')]),
        book(2,'two',[track(3,'2487','three.mp3'),track(4,'4005','four.mp3')]),
    ]}).encode()


def metadata(item,files):
    return json.dumps({'metadata':{'identifier':item},'files':[
        {'name':name,'source':kind,'size':str(len(name.encode())),
         'md5':hashlib.md5(name.encode(),usedforsecurity=False).hexdigest(),
         'sha1':hashlib.sha1(name.encode(),usedforsecurity=False).hexdigest()}
        for name,kind in files]}).encode()


def snapshots():
    return {'one':metadata('one',[('one.mp3','original'),('two.mp3','derivative')]),
            'two':metadata('two',[('three.mp3','original'),('four.mp3','original')])}


def ample(monkeypatch):
    monkeypatch.setattr(acquisition.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))


def test_reader_rounds_and_exact_original_filter():
    report,chosen=acquisition.candidates(catalogue(),0,50,3)
    assert len(report['source_rows'])==4
    assert len({r['reader_id'] for r in chosen})==3
    plan=acquisition.build(catalogue(),snapshots(),offset=0,limit=50,count=4)
    assert {r['file'] for r in plan['source_rows']}=={'one.mp3','three.mp3','four.mp3'}
    assert plan['omitted']=={'not-original':1}
    assert all(r['original_verified'] and not r['accent_confirmed'] and not r['training_eligible']
               for r in plan['source_rows'])
    assert not plan['audio_downloaded']


def test_metadata_mismatch_and_missing_checksum():
    lead=acquisition.candidates(catalogue(),0,50,4)[1][0]
    with pytest.raises(ValueError,match='metadata differs'):
        acquisition.original(lead,metadata('wrong',[]))
    doc=json.loads(metadata(lead['archive_item'],[(lead['catalogue_filename'],'original')]))
    doc['files'][0].pop('md5')
    with pytest.raises(ValueError,match='integrity digests'):
        acquisition.original(lead,json.dumps(doc).encode())
    assert acquisition.original(lead,metadata(lead['archive_item'],[]))==(None,'missing-original')


class Response(io.BytesIO):
    status=200
    def __init__(self,raw,url):
        super().__init__(raw)
        self.url=url
        self.headers={'Content-Length':str(len(raw))}
    def geturl(self):
        return self.url


class Opener:
    def open(self,request,timeout):
        name=request.full_url.rsplit('/',1)[-1]
        return Response(name.encode(),request.full_url)


def test_dynamic_transport_requires_exact_scope():
    opener=Opener()
    with pytest.raises(ValueError,match='Unknown publisher'):
        lv.response('one','one.mp3',opener=opener)
    with pytest.raises(ValueError,match='Unknown authorized'):
        lv.response('one','unlisted.mp3',opener=opener,authorized={'one':{'one.mp3'}})
    with pytest.raises(ValueError,match='Unknown authorized'):
        lv.response('one','../escape.mp3',opener=opener,authorized={'one':{'../escape.mp3'}})
    with lv.response('one','one.mp3',opener=opener,authorized={'one':{'one.mp3'}}) as stream:
        assert stream.read()==b'one.mp3'


def test_plan_replay_acquire_and_offline_verification(owned_tmp,monkeypatch):
    ample(monkeypatch)
    root=owned_tmp/'source'
    meta=snapshots()
    calls=[]
    def fetch_metadata(item,*,authorized):
        assert item in authorized
        calls.append(item)
        return meta[item]
    monkeypatch.setattr(lv,'fetch_metadata',fetch_metadata)
    plan=acquisition.create_plan(root,catalogue(),count=4)
    assert set(calls)=={'one','two'} and len(calls)==2
    assert acquisition.read_plan(root)==plan
    pin=lv.cv.file_sha(root/'plan.json')
    with pytest.raises(PermissionError):
        acquisition.acquire(root,plan_sha256=pin)
    with pytest.raises(ValueError,match='authorization differs'):
        acquisition.acquire(root,plan_sha256='a'*64,acknowledge=True)
    fetch=lv.fetch_original
    def original(root,row,*,authorized,progress):
        calls.append(row['file'])
        return fetch(root,row,authorized=authorized,opener=Opener(),progress=progress)
    monkeypatch.setattr(lv,'fetch_original',original)
    result=acquisition.acquire(root,plan_sha256=pin,acknowledge=True)
    assert len(result['rows'])==3
    assert acquisition.receipt(root,plan_sha256=pin,verify_bytes=True)==result
    assert acquisition.acquire(root,plan_sha256=pin,acknowledge=True)==result
    assert len(calls)==5
    row=result['rows'][0]
    (root/row['file']).write_bytes(b'x'*row['size'])
    with pytest.raises(ValueError,match='checksum differs'):
        acquisition.receipt(root,plan_sha256=pin,verify_bytes=True)


def test_changed_metadata_and_partial_files_block_acquisition(owned_tmp,monkeypatch):
    ample(monkeypatch)
    root=owned_tmp/'source'
    monkeypatch.setattr(lv,'fetch_metadata',lambda item,**kw:snapshots()[item])
    acquisition.create_plan(root,catalogue(),count=4)
    pin=lv.cv.file_sha(root/'plan.json')
    path=root/acquisition.snapshot_name('one')
    original=path.read_bytes()
    path.write_bytes(original+b' ')
    with pytest.raises(ValueError,match='plan or metadata differs'):
        acquisition.acquire(root,plan_sha256=pin,acknowledge=True)
    path.write_bytes(original)
    (root/'one.mp3.part').write_bytes(b'partial')
    monkeypatch.setattr(lv,'fetch_original',lambda *a,**kw:pytest.fail('Unexpected transfer'))
    with pytest.raises(ValueError,match='Inspect incomplete'):
        acquisition.acquire(root,plan_sha256=pin,acknowledge=True)


def test_backfill_replaces_derivative_and_registered_original(owned_tmp,monkeypatch):
    ample(monkeypatch)
    root=owned_tmp/'backfill'
    meta=snapshots()
    original=acquisition.build(catalogue(),meta,offset=0,limit=50,count=4)
    exclusion=acquisition.original_key(next(r for r in original['source_rows'] if r['file']=='one.mp3'))
    calls=[]
    def fetch(item,*,authorized):
        calls.append(item)
        return meta[item]
    monkeypatch.setattr(lv,'fetch_metadata',fetch)
    plan=acquisition.create_plan(root,catalogue(),count=2,
                 excluded_originals=[exclusion],backfill_candidates=True)
    assert plan['schema']==acquisition.BACKFILL_PLAN
    assert plan['candidate_budget']==4 and plan['checked_leads']==4
    assert {r['file'] for r in plan['source_rows']}=={'three.mp3','four.mp3'}
    assert plan['omitted']=={'duplicate-registered-original':1,'not-original':1}
    assert len(calls)==2 and set(calls)=={'one','two'}
    assert acquisition.read_plan(root)==plan
    assert len(calls)==2
    plan['checked_leads']=3
    (root/'plan.json').write_text(json.dumps(plan))
    with pytest.raises(ValueError,match='plan or metadata differs'):
        acquisition.read_plan(root)


def test_backfill_stops_at_target_without_fetching_unused_archive(owned_tmp,monkeypatch):
    ample(monkeypatch)
    root=owned_tmp/'backfill'
    calls=[]
    def fetch(item,*,authorized):
        calls.append(item)
        assert item=='one'
        return snapshots()[item]
    monkeypatch.setattr(lv,'fetch_metadata',fetch)
    plan=acquisition.create_plan(root,catalogue(),count=1,
                 excluded_originals=[],backfill_candidates=True)
    assert plan['candidate_budget']==2 and plan['checked_leads']==1
    assert len(plan['source_rows'])==1 and calls==['one']
    assert acquisition.read_plan(root)==plan and calls==['one']


def test_backfill_exhausts_bounded_reserve_without_audio(owned_tmp,monkeypatch):
    ample(monkeypatch)
    root=owned_tmp/'backfill'
    calls=[]
    def fetch(item,*,authorized):
        calls.append(item)
        return metadata(item,[])
    monkeypatch.setattr(lv,'fetch_metadata',fetch)
    plan=acquisition.create_plan(root,catalogue(),count=1,
                 excluded_originals=[],backfill_candidates=True)
    assert plan['checked_leads']==plan['candidate_budget']==2
    assert plan['omitted']=={'missing-original':2}
    assert plan['source_rows']==[] and plan['original_bytes']==0
    assert acquisition.read_plan(root)==plan
    assert len(calls)<=2


def test_demonstration_plan_exact_recording_replay_and_acquisition(owned_tmp,monkeypatch):
    from gobshite import librivox_demonstration_acquisition as demo
    from gobshite import librivox_reader_priority as priority
    from gobshite import librivox_speech_pending as excerpt
    ample(monkeypatch)
    reader,item,name=demo.FILES[0]
    pub=lv.WORKS[item][0]
    def track(ident,r,f):
        return {'id':str(ident),'language':'English','readers':[{'reader_id':r}],
                'file_name':f}
    def book(ident,publisher,archive,tracks):
        return {'id':str(ident),'language':'English','url_librivox':publisher,
                'url_iarchive':'https://archive.org/details/'+archive,'sections':tracks}
    raw=json.dumps({'books':[
        book(1,pub,item,[track(1,reader,name),track(2,reader,'unrelated.mp3')]),
        book(2,'https://librivox.org/unrelated/',item,[track(3,reader,name)]),
        book(3,pub,'unrelated',[track(4,reader,name)]),
    ]}).encode()
    assert acquisition.candidates(raw,0,50,10)[1]==[]
    report,chosen=demo.candidates(raw,0,50,10)
    assert len(chosen)==len(report['source_rows'])==1
    assert chosen[0]['section_id']=='1' and demo.valid_source(chosen[0])
    assert not demo.valid_source({**chosen[0],'catalogue_filename':'unrelated.mp3'})
    assert not demo.valid_source({**chosen[0],'accent_lead':'changed'})
    root=owned_tmp/'demo'
    def fetch(archive,*,authorized):
        assert archive==item and authorized=={item:{name}}
        return metadata(item,[(name,'original')])
    monkeypatch.setattr(lv,'fetch_metadata',fetch)
    plan=acquisition.create_plan(root,raw,demonstrations=True)
    assert plan['schema']==acquisition.DEMONSTRATION_PLAN
    assert plan['registry']==demo.REGISTRY
    assert plan['training_authorized'] is False and plan['audio_downloaded'] is False
    pin=lv.cv.file_sha(root/'plan.json')
    assert acquisition.read_plan(root)==plan
    entry={'directory':str(root),'plan_sha256':pin}
    assert priority.planning_yield([entry])=={reader:{'checked':1,'accepted':1}}
    with pytest.raises(PermissionError):
        acquisition.acquire(root,plan_sha256=pin)
    original=lv.fetch_original
    monkeypatch.setattr(lv,'fetch_original',lambda root,row,**kw:original(root,row,opener=Opener(),**kw))
    receipt=acquisition.acquire(root,plan_sha256=pin,acknowledge=True)
    assert receipt['rows'][0]['reader_id']==reader
    assert priority.history_counts([{**entry,'receipt_sha256':lv.cv.file_sha(root/'acquisition.json')}])=={reader:1}
    assert excerpt.plan(root,1)['source_rows']==receipt['rows']
    assert acquisition.receipt(root,plan_sha256=pin,verify_bytes=True)==receipt
    plan['registry_sha256']='0'*64
    (root/'plan.json').write_text(json.dumps(plan))
    with pytest.raises(ValueError,match='Demonstration acquisition plan or metadata differs'):
        acquisition.read_plan(root)


def test_demonstration_reuses_pinned_fixed_original_without_network(owned_tmp,monkeypatch):
    from gobshite import librivox_demonstration_acquisition as demo
    ample(monkeypatch)
    reader,item,name=demo.FILES[0]
    raw=json.dumps({'books':[{'id':'1','language':'English',
        'url_librivox':lv.WORKS[item][0],
        'url_iarchive':'https://archive.org/details/'+item,
        'sections':[{'id':'1','language':'English','readers':[{'reader_id':reader}],
                     'file_name':name}]}]}).encode()
    snapshots={key:metadata(key,[(name,'original')] if key==item else [])
               for key in lv.WORKS}
    source=owned_tmp/'fixed'
    source.mkdir()
    for key,value in snapshots.items():
        lv.snapshot_path(source,key).write_bytes(value)
    discovery=lv.discover(snapshots)
    (source/'discovery.json').write_text(json.dumps(discovery))
    (source/name).write_bytes(name.encode())
    fixed={'schema':lv.SCHEMA,'discovery_sha256':lv.cv.file_sha(source/'discovery.json'),
           'rows':[{**row,'actual_sha256':hashlib.sha256(name.encode()).hexdigest()}
                   for row in discovery['source_rows']],'training_eligible':False}
    (source/'acquisition.json').write_text(json.dumps(fixed))
    fixed_pin=lv.cv.file_sha(source/'acquisition.json')
    monkeypatch.setattr(lv,'fetch_metadata',lambda key,**kw:snapshots[key])
    root=owned_tmp/'demo-reuse'
    acquisition.create_plan(root,raw,demonstrations=True)
    pin=lv.cv.file_sha(root/'plan.json')
    monkeypatch.setattr(lv,'fetch_original',lambda *a,**kw:pytest.fail('Unexpected network transfer'))
    options={'plan_sha256':pin,'acknowledge':True,'fixed_source':source,
             'fixed_receipt_sha256':fixed_pin}
    with pytest.raises(ValueError,match='must be paired'):
        acquisition.acquire(root,plan_sha256=pin,acknowledge=True,fixed_source=source)
    with pytest.raises(ValueError,match='receipt digest differs'):
        acquisition.acquire(root,**{**options,'fixed_receipt_sha256':'0'*64})
    (source/name).write_bytes(b'x'*len(name))
    with pytest.raises(ValueError,match='checksum differs'):
        acquisition.acquire(root,**options)
    assert not (root/name).exists() and not (root/'acquisition.json').exists()
    (source/name).write_bytes(name.encode())
    result=acquisition.acquire(root,**options)
    assert result['rows'][0]['reader_id']==reader
    assert result['rows'][0]['actual_sha256']==fixed['rows'][0]['actual_sha256']
    assert result['training_eligible'] is False
    assert acquisition.receipt(root,plan_sha256=pin,verify_bytes=True)==result
    (source/name).write_bytes(b'x'*len(name))
    assert (root/name).read_bytes()==name.encode()
    assert acquisition.receipt(root,plan_sha256=pin,verify_bytes=True)==result


def test_expanded_reader_plan_preserves_legacy_policy_and_replays(owned_tmp,monkeypatch):
    from gobshite import librivox_expanded_readers as extra
    from gobshite import librivox_demonstration_acquisition as demo
    from gobshite import librivox_reader_priority as priority
    from gobshite import licensed_acquisition as manager
    ample(monkeypatch)
    doc=json.loads(catalogue())
    doc['books'][0]['sections'].extend([
        {'id':'10','language':'English','readers':[{'reader_id':'2623'}],'file_name':'welsh.mp3'},
        {'id':'11','language':'English','readers':[{'reader_id':'2198'}],'file_name':'southeast.mp3'},
        {'id':'12','language':'English','readers':[{'reader_id':'296'},{'reader_id':'2623'}],
         'file_name':'ensemble.mp3'}])
    raw=json.dumps(doc).encode()
    assert discovery.inspect(raw)['source_rows']==discovery.inspect(catalogue())['source_rows']
    _,pool=acquisition.candidate_pool(raw,0,50,4,expanded=True)
    assert {r['reader_id'] for r in pool}=={'2623','2198'}
    assert all(demo.valid_source(row) and not row['accent_confirmed'] for row in pool)
    assert not demo.valid_source({**pool[0],'accent_evidence':discovery.EVIDENCE})
    meta=metadata('one',[('welsh.mp3','original'),('southeast.mp3','original')])
    calls=[]
    def fetch(item,*,authorized):
        calls.append(item)
        assert authorized=={'one':{'welsh.mp3','southeast.mp3'}}
        return meta
    monkeypatch.setattr(lv,'fetch_metadata',fetch)
    root=owned_tmp/'expanded'
    plan=acquisition.create_plan(root,raw,count=2,expanded=True,backfill_candidates=True,
                                 excluded_originals=[])
    assert plan['schema']==acquisition.EXPANDED_PLAN
    assert plan['registry_sha256']==extra.digest()
    assert len(plan['source_rows'])==2 and calls==['one']
    pin=lv.cv.file_sha(root/'plan.json')
    assert acquisition.read_plan(root)==plan
    entry={'directory':str(root),'plan_sha256':pin}
    assert priority.planning_yield([entry])=={
        '2623':{'checked':1,'accepted':1},'2198':{'checked':1,'accepted':1}}
    assert manager.reader_plan(entry)==plan
    with pytest.raises(PermissionError):
        acquisition.acquire(root,plan_sha256=pin)
    original=lv.fetch_original
    monkeypatch.setattr(lv,'fetch_original',lambda root,row,**kw:original(root,row,opener=Opener(),**kw))
    receipt=acquisition.acquire(root,plan_sha256=pin,acknowledge=True)
    assert receipt['training_eligible'] is False and len(receipt['rows'])==2
    assert priority.history_counts([{**entry,'receipt_sha256':lv.cv.file_sha(root/'acquisition.json')}])=={
        '2623':1,'2198':1}
    plan['registry_sha256']='0'*64
    (root/'plan.json').write_text(json.dumps(plan))
    with pytest.raises(ValueError,match='plan or metadata differs'):
        acquisition.read_plan(root)
