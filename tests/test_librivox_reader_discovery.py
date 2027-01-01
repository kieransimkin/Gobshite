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
