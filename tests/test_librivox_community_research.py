"""Offline community lead matching: identity, work scope and nonpromotion."""
import json
import pytest
from gobshite import librivox_community_research as research
from gobshite import librivox_reader_discovery as discovery
from gobshite import librivox_reader_acquisition as acquisition
from gobshite import licensed_speech_pending as cv


def test_community_leads_match_only_exact_reader_and_work(owned_tmp,monkeypatch):
    def book(project,slug,tracks):
        return {'id':str(project),'language':'English','url_librivox':'https://librivox.org/'+slug+'/',
                'url_iarchive':'https://archive.org/details/book-'+str(project),'sections':[
                    {'id':str(ident),'language':'English','file_name':f'chapter-{ident}.mp3',
                     'readers':[{'reader_id':rid} for rid in readers]} for ident,readers in tracks]}
    raw=json.dumps({'books':[
        book(1,'other-work',[(1,['9331']),(2,['9331']),(3,['5304']),(4,['6094','9331'])]),
        book(2,'adventures-of-bindle-by-herbert-jenkins',[(5,['5304']),(6,['9999'])]),
        book(3,'another-work',[(7,['9331'])])
    ]}).encode()
    monkeypatch.setattr(discovery,'fetch',lambda offset,limit:raw)
    scan=owned_tmp/'scan'
    discovery.scan(scan,limit=4,pages=1)
    pin=cv.file_sha(scan/'scan.json')
    monkeypatch.setattr(discovery,'fetch',lambda *a,**kw:pytest.fail('Unexpected network'))
    result=research.report(scan,scan_sha256=pin,gaps={'scotland':1})
    assert result==research.report(scan,scan_sha256=pin,gaps={'scotland':1})
    rows={row['reader_id']:row for row in result['leads']}
    assert result['matched_readers']==2 and len(rows)==7
    assert rows['9331']['sections_observed']==3 and rows['9331']['projects_observed']==2
    assert rows['9331']['regional_weight']==4
    assert rows['5304']['sections_observed']==1
    assert rows['5304']['examples'][0]['publisher_source']==research.BINDLE
    assert rows['6094']['sections_observed']==0
    assert all(not row['accent_confirmed'] and not row['acquisition_eligible']
               and not row['training_eligible'] for row in rows.values())
    assert acquisition.candidate_pool(raw,0,4,10,combined=True)[1]==[]
    snapshot=scan/'catalogue-0000000.json'
    snapshot.write_bytes(raw+b' ')
    with pytest.raises(ValueError):
        research.report(scan,scan_sha256=pin)
