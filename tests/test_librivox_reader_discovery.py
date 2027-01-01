"""Metadata-only catalogue fixtures, no HTTP traffic or audio."""
import json
import io

import pytest

from gobshite import librivox_reader_discovery as discovery


def track(ident,readers=('2487',),language='English',file='chapter.mp3'):
    return {'id':str(ident),'readers':[{'reader_id':r,'display_name':'not retained'} for r in readers],
            'language':language,'file_name':file,'listen_url':'https://example.invalid/untrusted.mp3'}


def book(ident,tracks,**kw):
    return {'id':str(ident),'language':'English','url_librivox':'http://librivox.org/fixture/',
            'url_iarchive':'https://archive.org/details/fixture_librivox','sections':tracks,**kw}


def raw(*books):
    return json.dumps({'books':books}).encode()


def test_single_reader_attribution_and_per_project_deduplication():
    doc=discovery.inspect(raw(book(1,[track(5),track(2),track(3,('7315',)),
        track(4,('2487','7315')),track(6,('999',)),track(7,language='French')])))
    rows=doc['source_rows']
    assert {r['section_id'] for r in rows}=={'2','3'}
    assert {r['reader_id'] for r in rows}=={'2487','7315'}
    assert all(not r['accent_confirmed'] and not r['original_verified'] and not r['training_eligible'] for r in rows)
    assert 'display_name' not in str(rows) and 'listen_url' not in str(rows)
    assert doc['audio_downloaded'] is False and doc['training_authorized'] is False


def test_unsafe_archive_and_file_references_are_not_leads():
    b=book(1,[track(1,file='../escape.mp3'),track(2,file='nested/file.mp3'),track(3)])
    b['url_iarchive']='https://archive.org.evil.test/details/fixture'
    assert not discovery.inspect(raw(b))['source_rows']
    b['url_iarchive']='https://archive.org/details/fixture'
    assert [r['section_id'] for r in discovery.inspect(raw(b))['source_rows']]==['3']
    b['url_librivox']='https://librivox.org@evil.test/fixture/'
    assert not discovery.inspect(raw(b))['source_rows']


def test_page_bounds_and_continuation():
    data=raw(book(1,[]),book(2,[]))
    assert discovery.inspect(data,offset=20,limit=2)['next_offset']==22
    assert discovery.inspect(data,offset=20,limit=3)['next_offset'] is None
    with pytest.raises(ValueError,match='bounded catalogue page'):
        discovery.query(0,51)
    with pytest.raises(ValueError,match='Invalid catalogue page'):
        discovery.inspect(data,limit=1)
    with pytest.raises(ValueError,match='Duplicate project'):
        discovery.inspect(raw(book(1,[]),book(1,[])))
    with pytest.raises(ValueError,match='Duplicate section'):
        discovery.inspect(raw(book(1,[track(1),track(1)])))


def test_snapshot_cli_without_network(owned_tmp,monkeypatch,capsys):
    inp=owned_tmp/'snapshot.json'
    inp.write_bytes(raw(book(1,[track(1)])))
    output=owned_tmp/'leads.json'
    monkeypatch.setattr(discovery,'fetch',lambda *a:pytest.fail('unexpected network'))
    discovery.main([str(output),'--snapshot',str(inp)])
    doc=json.loads(output.read_text())
    assert doc['response_origin']=='operator-supplied-snapshot'
    assert doc['source_rows'][0]['catalogue_filename']=='chapter.mp3'
    assert json.loads(capsys.readouterr().out)['leads']==1


def test_exact_api_response_and_byte_bound(monkeypatch):
    class Response(io.BytesIO):
        status=200
        headers={}
        def __init__(self,data,url):
            super().__init__(data)
            self.url=url
        def geturl(self):
            return self.url
    class Opener:
        def __init__(self,data,url):
            self.data=data;self.url=url
        def open(self,request,timeout):
            assert request.full_url==discovery.query(0,1)
            return Response(self.data,self.url)
    url=discovery.query(0,1)
    assert discovery.fetch(0,1,opener=Opener(b'{}',url))==b'{}'
    with pytest.raises(ValueError,match='Unexpected catalogue'):
        discovery.fetch(0,1,opener=Opener(b'{}','https://example.invalid/'))
    monkeypatch.setattr(discovery,'MAX_BYTES',4)
    with pytest.raises(ValueError,match='byte budget'):
        discovery.fetch(0,1,opener=Opener(b'12345',url))


def test_scan_retains_exact_pages_and_reader_counts(owned_tmp,monkeypatch,capsys):
    pages={10:raw(book(1,[])),11:raw(book(2,[track(2),track(3,('7315',))]))}
    calls=[]
    def fetch(offset,limit):
        calls.append((offset,limit))
        return pages[offset]
    monkeypatch.setattr(discovery,'fetch',fetch)
    root=owned_tmp/'scan'
    discovery.main([str(root),'--offset','10','--limit','1','--scan-pages','2'])
    result=json.loads((root/'scan.json').read_text())
    assert calls==[(10,1),(11,1)]
    assert result['next_offset']==12 and result['stop_reason']=='page-budget'
    assert result['leads']==2 and result['distinct_reader_leads']==2
    for p in result['pages']:
        snapshot=root/p['snapshot']
        assert snapshot.read_bytes()==pages[p['offset']]
        replay=discovery.inspect(snapshot.read_bytes(),offset=p['offset'],limit=p['limit'])
        assert replay['response_sha256']==p['response_sha256']
        assert len(replay['source_rows'])==p['leads']
    out=capsys.readouterr()
    assert json.loads(out.out)['pages_examined']==2
    assert 'Checking catalogue page 2/2' in out.err
    assert '2487' not in out.out and result['audio_downloaded'] is False


def test_scan_stops_at_short_page(owned_tmp,monkeypatch):
    calls=[]
    def fetch(offset,limit):
        calls.append(offset)
        return raw(book(1,[track(1)]))
    monkeypatch.setattr(discovery,'fetch',fetch)
    report=discovery.scan(owned_tmp/'scan',limit=2,pages=3)
    assert calls==[0]
    assert report['next_offset'] is None and report['stop_reason']=='no-continuation'


def test_scan_rejects_visible_overlap_and_preserves_partial_evidence(owned_tmp,monkeypatch):
    monkeypatch.setattr(discovery,'fetch',lambda *a:raw(book(1,[])))
    root=owned_tmp/'scan'
    with pytest.raises(ValueError,match='Overlapping catalogue pages'):
        discovery.scan(root,limit=1,pages=2)
    assert (root/'catalogue-0000000.json').is_file()
    assert not (root/'scan.json').exists()
    with pytest.raises(ValueError,match='fresh private scan directory'):
        discovery.scan(root,limit=1,pages=2)


def test_scan_rejects_budget_and_incompatible_snapshot_before_fetch(owned_tmp,monkeypatch):
    monkeypatch.setattr(discovery,'fetch',lambda *a:pytest.fail('unexpected fetch'))
    root=owned_tmp/'scan'
    for pages in (0,17,True):
        with pytest.raises(ValueError,match='page budget'):
            discovery.scan(root,pages=pages)
    assert not root.exists()
    with pytest.raises(SystemExit):
        discovery.main([str(root),'--scan-pages','2','--snapshot',str(owned_tmp/'source')])


def test_novel_narrators_from_retained_scan_without_changing_legacy_contract(owned_tmp,monkeypatch):
    from gobshite import librivox_narrator_exploration as exploration
    from gobshite import librivox_reader_priority as priority
    from gobshite import licensed_speech_pending as cv
    pages={0:raw(book(1,[track(1),track(2,('999',)),track(3,('999',)),
                         track(4,('1000',)),track(5,('1001','1002')),
                         track(6,('1003',),language='French')])),
           1:raw(book(2,[track(7,('999',)),track(8,('1004',),file='../bad.mp3')]))}
    monkeypatch.setattr(discovery,'fetch',lambda offset,limit:pages[offset])
    root=owned_tmp/'scan'
    legacy=discovery.scan(root,limit=1,pages=2)
    pin=cv.file_sha(root/'scan.json')
    assert legacy['leads']==1
    before=priority.replay(root,scan_sha256=pin,count=10)
    monkeypatch.setattr(discovery,'fetch',lambda *a:pytest.fail('unexpected network'))
    report=exploration.explore(root,scan_sha256=pin)
    assert report['known_reader_ids_observed']==1
    assert report['novel_reader_ids_observed']==2
    assert [r['reader_id'] for r in report['candidates']]==['999','1000']
    candidate=report['candidates'][0]
    assert candidate['projects_observed']==2 and candidate['example']['section_id']=='2'
    assert candidate['regional_lead'] is None and candidate['attribution_status']=='unresearched'
    assert not candidate['accent_confirmed'] and not candidate['training_eligible']
    assert report['audio_downloaded'] is False and report['training_authorized'] is False
    assert exploration.explore(root,scan_sha256=pin,limit=1)['omitted_novel_reader_ids']==1
    assert priority.replay(root,scan_sha256=pin,count=10)==before
    assert cv.file_sha(root/'scan.json')==pin
    snapshot=root/'catalogue-0000001.json'
    snapshot.write_bytes(snapshot.read_bytes()+b' ')
    with pytest.raises(ValueError):
        exploration.explore(root,scan_sha256=pin)


def test_novel_narrator_exploration_cli_is_offline(owned_tmp,monkeypatch,capsys):
    from gobshite import librivox_narrator_exploration as exploration
    from gobshite import licensed_speech_pending as cv
    monkeypatch.setattr(discovery,'fetch',lambda *a:raw(book(1,[track(1,('999',))])))
    root=owned_tmp/'scan'
    discovery.scan(root,limit=2,pages=1)
    pin=cv.file_sha(root/'scan.json')
    monkeypatch.setattr(discovery,'fetch',lambda *a:pytest.fail('unexpected network'))
    output=owned_tmp/'exploration.json'
    exploration.main([str(root),str(output),'--scan-sha256',pin])
    assert json.loads(capsys.readouterr().out)['novel_reader_ids_observed']==1
    assert json.loads(output.read_text())['candidates'][0]['reader_id']=='999'
    with pytest.raises(ValueError,match='fresh private'):
        exploration.main([str(root),str(output),'--scan-sha256',pin])
