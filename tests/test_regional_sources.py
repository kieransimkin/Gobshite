import pytest

from gobshite.client import APIError, DaemonClient
from gobshite.regional_sources import catalogue, coverage, source_list
from gobshite.style import DIALECTS
from test_daemon import running


def test_source_catalogue_and_radio_coverage():
    rows = catalogue()['sources']
    assert len(rows) >= 100
    assert all(not r['enabled'] and r['training_rights'] == 'unverified' for r in rows)
    report = coverage()
    assert report['dialects_with_leads'] == len(DIALECTS)
    assert report['geographic_targets_with_radio_leads'] == len(DIALECTS) - 2
    assert report['geographic_targets_with_publisher_radio_leads'] > 40
    assert report['training_ready_count'] == 0
    assert all(r['verified_speaker_count'] is None for r in report['dialects'])
    assert {r['dialect'] for r in report['dialects'] if r['radio_status'] == 'not-geographic'} == {'general-british','rp'}
    assert {r['id'] for r in rows if r['status'] == 'archive-only'} >= {'wigan-one-archive', 'ocean-city-radio-archive'}
    assert {'radioreverb','radio-fred'} <= {r['id'] for r in source_list(dialect='brighton-town-boy',kind='radio',evidence='publisher')['sources']}
    with pytest.raises(ValueError): source_list(dialect='unknown')
    with pytest.raises(ValueError): source_list(kind='social-scraper')
    with pytest.raises(ValueError): source_list(evidence='certified')


def test_regional_research_readonly_rest(owned_tmp):
    with running(owned_tmp) as (client,service):
        routes=client.geezer_request('GET','/schema')['routes']
        assert 'GET /v1/geezers/intake/regional-sources' in routes
        result=client.geezer_request('GET','/intake/regional-sources',query={'dialect':'east-end-cockney','kind':'radio'})
        assert any(r['id']=='east-london-radio' for r in result['sources'])
        assert client.geezer_request('GET','/intake/regional-source-coverage')['dialects_with_leads']==len(DIALECTS)
        with pytest.raises(APIError) as error:
            client.geezer_request('GET','/intake/regional-sources',query={'kind':'invalid'})
        assert error.value.status==400
        with pytest.raises(APIError) as error:
            DaemonClient(port=client.port,token='x'*40).geezer_request('GET','/intake/regional-sources')
        assert error.value.status==401
        assert not client.jobs()['jobs']
        assert not client.geezer_request('GET','/intake/watches')


def test_rss_atom_and_rejected_feed():
    from gobshite.regional_pipeline import parse_feed
    rss=b'''<rss version="2.0"><channel><item><link>https://example.org/episode/1</link><pubDate>Fri, 25 Dec 2026 09:00:00 GMT</pubDate></item><item><link>http://example.org/2</link><pubDate>Fri, 25 Dec 2026 09:00:00 GMT</pubDate></item></channel></rss>'''
    rows,skipped=parse_feed(rss)
    assert skipped==1 and rows[0]['url']=='https://example.org/episode/1'
    atom=b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry><link href="https://www.youtube.com/watch?v=abcdefghijk"/><published>2026-12-25T09:00:00Z</published></entry></feed>'''
    assert parse_feed(atom)[0][0]['url'].endswith('abcdefghijk')
    with pytest.raises(ValueError): parse_feed(b'<!DOCTYPE rss [<!ENTITY a "x">]><rss/>')


def test_persistent_regional_watch_and_ingest(owned_tmp):
    import json
    from test_geezers import NOM,CERT,GRANT
    from gobshite.regional_pipeline import source_key
    url='https://example.org/episode/fixture'; source='east-london-radio'; ep=source_key(source,url)
    with running(owned_tmp) as (client,service):
        req=client.geezer_request
        req('POST',data=NOM); req('POST','/fixture/certifications',data=CERT)
        g=req('POST','/grants',data={**GRANT,'source_key':ep})
        seg=dict(id='s1',speaker='fixture',dialect='east-end-cockney',grant_id=g['id'],era='contemporary',register='street-pub',material_kind='conversation',context='Fixture',attribution_evidence='Reviewed fixture',speaker_confirmed=True,transcript='A right old palaver.')
        manifest={'schema':'gobshite.regional-manifest.v1','source_id':source,'episodes':[{'url':url,'published':'2026-12-25T09:00:00Z','segments':[seg]}]}
        (owned_tmp/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
        base='/intake/regional'
        # Stop the background scheduler for deterministic manual tick; same code path.
        service.regional.stop_event.set(); service.regional.thread.join(10); service.regional.stop_event.clear()
        w=req('POST',base+'/watches',data={'source_id':source,'access_evidence':'Synthetic local manifest','manifest_path':'manifest.json','auto_ingest':True})
        assert not w['enabled']; req('POST',base+'/watches/'+w['id']+'/enable',data={'enabled':True})
        service.regional.poll(w['id'])
        service.regional.schedule()
        plans=req('GET',base+'/plans')['rows']; assert len(plans)==1
        job=plans[0]['job_id']; assert job
        assert client.wait(job,timeout=15,interval=.05)['status']=='succeeded'
        sid=client.result(job)['value']['sample_id']
        assert req('GET','/samples/'+sid)['status']=='pending'
        assert req('GET',base+'/status')['episodes']==1
        assert service.regional.poll(w['id'])['status']=='not-due'
        assert service.regional.schedule()['status']=='idle'
        req('POST',base+'/watches/'+w['id']+'/enable',data={'enabled':False})
    with running(owned_tmp) as (client,service):
        assert client.geezer_request('GET','/intake/regional/plans')['rows'][0]['job_id']==job
        assert client.geezer_request('GET','/samples/'+sid)['record']['transcript']=='A right old palaver.'


def test_daemon_background_polls_enabled_manifest(owned_tmp):
    import json
    import time
    from gobshite.regional_pipeline import source_key
    from test_geezers import NOM,CERT,GRANT
    source='radioreverb'; url='https://example.org/regional/one'; ep=source_key(source,url)
    with running(owned_tmp) as (client,svc):
        req=client.geezer_request; req('POST',data=NOM); req('POST','/fixture/certifications',data=CERT)
        g=req('POST','/grants',data={**GRANT,'source_key':ep})
        seg=dict(id='speaker-1',speaker='fixture',dialect='east-end-cockney',grant_id=g['id'],era='contemporary',register='street-pub',material_kind='interview',context='Fixture',attribution_evidence='Reviewed fixture',speaker_confirmed=True,transcript='A right palaver.')
        manifest={'schema':'gobshite.regional-manifest.v1','source_id':source,'episodes':[{'url':url,'published':'2026-12-25T09:00:00Z','segments':[seg]}]}
        (owned_tmp/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
        watch=req('POST','/intake/regional/watches',data={'source_id':source,'access_evidence':'Fixture','manifest_path':'manifest.json','auto_ingest':True})
        req('POST','/intake/regional/watches/'+watch['id']+'/enable',data={'enabled':True})
        deadline=time.monotonic()+15
        job=None
        while time.monotonic()<deadline:
            plans=req('GET','/intake/regional/plans')['rows']
            if plans and plans[0]['job_id']:
                job=plans[0]['job_id'];break
            time.sleep(.1)
        assert job is not None
        assert client.wait(job,timeout=10,interval=.1)['status']=='succeeded'
        assert req('GET','/intake/regional/status')['episodes']==1
        assert len(req('GET','/samples')['samples'])==1


def test_targeted_research_expansion():
    from gobshite.collection_setup import feed_candidates
    from gobshite.research_plan import research_plan
    rows = {r['id']: r for r in catalogue()['sources']}
    assert len(rows) >= 139
    for source in ('cambridge-radio', 'chester-dee-radio', 'derby-sound',
                   'soar-sound', 'hull-107fm', 'herefordshire-lore',
                   'cheltenham-oral-history', 'emoha-lincolnshire'):
        assert source in rows
        assert rows[source]['training_rights'] == 'unverified'
        assert not rows[source]['enabled']
    candidates = {r['source_id'] for r in feed_candidates().values()}
    assert {'cambridge-radio', 'hull-say-it-best'} <= candidates
    plan = {r['dialect']: r for r in research_plan()['targets']}
    assert 'leeds-sed-lincolnshire' in plan['lincolnshire']['archive_source_ids']
    assert 'untold-hull' not in plan['hull']['unmonitored_publisher_ids']
