from datetime import datetime, timedelta, timezone

import pytest

from gobshite.client import APIError, DaemonClient
from gobshite.dataset import read_jsonl
from gobshite.geezers import CHECKS, Registry, nominations
from gobshite.review import init, import_rows
from gobshite.source_clusters import source_family
from gobshite.style import DIALECTS, Style
from test_daemon import running

NOM = dict(id='fixture',name='Fixture volunteer',dialects=['east-end-cockney'],note='Synthetic test speaker')
CERT = dict(dialect='east-end-cockney',reviewer='test',evidence='Synthetic reviewed fixture')
GRANT = dict(speaker='fixture',source_key='recording-1',rights='consented',evidence='Fixture permission',reviewer='test',allow_training=True)
REVIEW = dict(status='approved',reviewer='test',expected_revision=0,checks=sorted(CHECKS),note='Fixture checked')
PAIR = dict(neutral_source='This plan is complicated.',neutral_rights='original',neutral_evidence='Written for test',style=Style(dialect='east-end-cockney').to_dict())

def args(g):
    return dict(speaker='fixture',dialect='east-end-cockney',grant_id=g['id'],source_key='recording-1',segment_id='s1',transcript='This plan is a right old palaver.',era='contemporary',register='street-pub',material_kind='conversation',context='Opt-in fixture recording')


def test_catalog(owned_tmp):
    rows=nominations()
    assert len(rows)==116 and len({x['id'] for x in rows})==len(rows)
    assert set(DIALECTS)=={d for row in rows for d in row['dialects']}
    assert all(row['status']=='nominated' and row['training_rights']=='unverified' for row in rows)
    assert all((row['references'] or row['evidence']=='lead-only') and all(url.startswith('https://') for url in row['references']) for row in rows)
    r=Registry(owned_tmp/'registry.sqlite')
    assert not any(x['certified_dialects'] or x['active_grant'] for x in r.list())
    assert 'Danny Dyer' in {x['name'] for x in r.list('east-end-cockney')}
    assert 'ArrDee' in {x['name'] for x in r.list('brighton-town-boy')}


def test_review_dedup_export(owned_tmp):
    r=Registry(owned_tmp/'registry.sqlite'); r.nominate(**NOM); g=r.grant(**GRANT)
    with pytest.raises(PermissionError): r.ingest(**args(g))
    c=r.certify('fixture',**CERT)
    with pytest.raises(PermissionError): r.ingest(**{**args(g),'source_key':'different-source'})
    with pytest.raises(PermissionError): r.ingest(**{**args(g),'grant_id':'bad'})
    s=r.ingest(**args(g)); assert s['status']=='pending' and 'record' not in s
    assert r.ingest(**args(g))['id']==s['id']
    with pytest.raises(FileExistsError): r.ingest(**{**args(g),'transcript':'Something else'})
    assert r.export(owned_tmp/'pending.jsonl',kind='speech')['count']==0
    with pytest.raises(ValueError): r.review(s['id'],**{**REVIEW,'checks':[]})
    a=r.review(s['id'],**REVIEW,**PAIR); assert a['revision']==1
    assert r.export(owned_tmp/'speech.jsonl',kind='speech')['count']==1
    assert r.export(owned_tmp/'pairs.jsonl',kind='pairs')['count']==1
    assert r.audit(owned_tmp/'pairs.jsonl',kind='pairs')['valid']
    row=read_jsonl(owned_tmp/'pairs.jsonl')[0]
    assert row['review']=='pending' and source_family(row['provenance'])=='geezer:fixture'
    init(owned_tmp/'review.sqlite'); assert import_rows(owned_tmp/'review.sqlite',[row])['added']==1
    with pytest.raises(FileExistsError): r.review(s['id'],**REVIEW)
    r.withdraw(c['id']); r.certify('fixture',**CERT)
    assert r.audit(owned_tmp/'pairs.jsonl',kind='pairs')['invalid']==1
    assert r.export(owned_tmp/'withdrawn.jsonl',kind='pairs')['count']==0
    with pytest.raises(FileExistsError): r.ingest(**args(g))
    r.delete(s['id']); assert 'record' not in r.sample(s['id'])
    with pytest.raises(FileExistsError): r.ingest(**args(g))


def test_expiry_revocation(owned_tmp):
    r=Registry(owned_tmp/'registry.sqlite'); r.nominate(**NOM); r.certify('fixture',**CERT)
    with pytest.raises(ValueError): r.grant(**GRANT,expires_at='2000-01-01T00:00:00+00:00')
    with pytest.raises(PermissionError): r.grant(**{**GRANT,'allow_training':False})
    g=r.grant(**GRANT,expires_at=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat())
    s=r.ingest(**args(g)); r.review(s['id'],**REVIEW)
    with r.transaction() as db: db.execute('UPDATE grants SET expires=? WHERE id=?',('2000-01-01T00:00:00+00:00',g['id']))
    assert r.export(owned_tmp/'expired.jsonl',kind='speech')['count']==0
    g2=r.grant(**GRANT); s2=r.ingest(**{**args(g2),'segment_id':'s2'}); r.review(s2['id'],**REVIEW)
    r.revoke(g2['id'])
    assert r.export(owned_tmp/'revoked.jsonl',kind='speech')['count']==0
    with pytest.raises(PermissionError): r.ingest(**{**args(g2),'segment_id':'s3'})


def test_http_persistence(owned_tmp):
    with running(owned_tmp) as (client,service):
        assert len(client.geezers())==116
        assert client.operations()['resources']['geezers']=='/v1/geezers/schema'
        assert client.geezer_request('GET','/schema')['routes']
        bad=DaemonClient(port=client.port,token='x'*40)
        with pytest.raises(APIError) as err: bad.geezers()
        assert err.value.status==401
        client.geezer_request('POST',data=NOM)
        client.geezer_request('POST','/fixture/certifications',data=CERT)
        g=client.geezer_request('POST','/grants',data=GRANT)
        s=client.geezer_request('POST','/samples',data=args(g))
        client.geezer_request('POST','/samples/'+s['id']+'/review',data=REVIEW)
        with pytest.raises(APIError) as err: client.geezer_request('POST','/export',data={'path':'.gobshite/o.jsonl','kind':'speech'})
        assert err.value.status==400
        assert client.geezer_request('POST','/export',data={'path':'speech.jsonl','kind':'speech'})['count']==1
        assert client.geezer_request('POST','/audit',data={'path':'speech.jsonl','kind':'speech'})['valid']
        assert not client.jobs()['jobs']
        with pytest.raises(APIError): client.files('.gobshite/geezers.sqlite')
    with running(owned_tmp) as (client,service):
        assert client.geezer_request('GET','/samples/'+s['id'])['record']['transcript']==args(g)['transcript']
        assert client.geezer_request('GET','/samples',query={'dialect':'east-end-cockney','limit':1})['samples'][0]['id']==s['id']
        client.geezer_request('DELETE','/samples/'+s['id'])
        assert 'record' not in client.geezer_request('GET','/samples/'+s['id'])
