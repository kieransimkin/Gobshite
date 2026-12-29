"""Publisher schedule evidence, never verified broadcast identity."""
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest

from gobshite import synthesis_programme_schedule as ps
from gobshite import synthesis_qualification as q
from gobshite import synthesis_schedule as schedule
from test_synthesis_schedule import setup, write, counts
from test_synthesis_stream import permission, Connection, frame, run


def snapshot(now, source='fixture'):
    now=now.astimezone(timezone.utc)
    return {'schema':ps.SCHEMA,'source_id':source,
            'published_reference':'https://example.invalid/schedule',
            'retrieved_utc':(now-timedelta(hours=1)).isoformat(),
            'valid_until_utc':(now+timedelta(hours=12)).isoformat(),
            'programmes':[{'title':'Fixture show','format':'interview',
                'start_utc':(now-timedelta(minutes=15)).isoformat(),
                'end_utc':(now+timedelta(minutes=15)).isoformat()}]}


def test_match_conflicts_boundaries_and_stale():
    now=datetime.now(timezone.utc)
    obj=snapshot(now)
    def match(t=now,title='Fixture show'):
        return ps.match(obj,'fixture',t.isoformat(),title)
    lead=match()
    assert lead['status']=='scheduled-lead'
    assert lead['programme']['format']=='interview'
    assert not lead['broadcast_identity_verified']
    assert match(title='Another show')['status']=='configured-title-conflict'
    assert match(now+timedelta(minutes=14))['status']=='near-boundary'
    assert match(now+timedelta(minutes=20))['status']=='no-match'
    assert match(now+timedelta(days=1))['status']=='snapshot-not-current'
    obj['programmes'].append(dict(obj['programmes'][0]))
    assert match()['status']=='ambiguous'


def test_timezone_validation_and_snapshot_pin(tmp_path):
    now=datetime.now(timezone.utc)
    obj=snapshot(now)
    path=tmp_path/'programmes.json'
    write(path,obj)
    assert ps.load(path,'fixture',q.digest(obj))==obj
    with pytest.raises(ValueError,match='digest'):
        ps.load(path,'fixture','a'*64)
    with pytest.raises(ValueError,match='source-bound'):
        ps.load(path,'other',q.digest(obj))
    obj['programmes'][0]['start_utc']='2026-12-29T10:00:00'
    with pytest.raises(ValueError,match='timezone'):
        ps.validate(obj,'fixture')


def test_response_metadata_bounded():
    headers={'icy-name':'Fixture FM','icy-genre':'Talk',
             'icy-description':'x'*301,'authorization':'secret'}
    assert ps.response_metadata(SimpleNamespace(getheader=headers.get))=={
        'icy-name':'Fixture FM','icy-genre':'Talk'}


def test_stream_carries_schedule_lead_not_verified_broadcast(permission):
    obj=snapshot(datetime.now(timezone.utc))
    received=[]
    def decoder(reader,fmt):
        for i in range(3):
            yield frame(i)
    run(permission,Connection(),decoder,lambda *args:received.append(args),
        programme_schedule=obj)
    block,receipt,context=received[0]
    assert receipt['published_programme']['snapshot_sha256']==q.digest(obj)
    assert receipt['published_programme']['status']=='scheduled-lead'
    claims={r['field']:r for r in context['claims']}
    assert claims['conversation-context']['value']=='interview'
    assert claims['conversation-context']['status']=='publisher-reported'
    assert claims['broadcast-utc']['status']=='unknown'
    assert claims['programme-verification']['value']=='review-required'
    assert claims['published-programme-lead']['evidence']['sha256']==q.digest(receipt)


def test_schedule_binding_protects_writer_tree(setup):
    state,path,cfg,_,_=setup
    obj=snapshot(datetime.now(timezone.utc))
    publisher=path.parent/'programmes.json'
    write(publisher,obj)
    cfg['programme_schedule']={'path':str(publisher),'sha256':q.digest(obj)}
    write(path,cfg)
    assert schedule.load(path,state)['programme_schedule']==cfg['programme_schedule']
    unsafe=state/'programmes.json'
    write(unsafe,obj)
    cfg['programme_schedule']['path']=str(unsafe)
    write(path,cfg)
    with pytest.raises(ValueError,match='outside'):
        schedule.load(path,state)


@pytest.mark.parametrize('basis,status',[
    ('recurring-weekly-template','weekly-template-lead'),
    ('publisher-day-heading','dated-page-lead'),
    ('recurring-rule-template','recurrence-template-lead'),
])
def test_template_format_context_retains_publisher_provenance(permission,basis,status):
    obj=snapshot(datetime.now(timezone.utc))
    obj['schedule_basis']=basis
    if basis=='recurring-rule-template':
        obj['recurrence_sha256']='a'*64
    received=[]
    def decoder(reader,fmt):
        for i in range(3):
            yield frame(i)
    run(permission,Connection(),decoder,lambda *args:received.append(args),
        programme_schedule=obj)
    block,receipt,context=received[0]
    claims={r['field']:r for r in context['claims']}
    assert receipt['published_programme']['status']==status
    assert claims['conversation-context']['value']=='interview'
    assert claims['conversation-context']['status']=='publisher-reported'
    assert claims['conversation-context']['evidence']['sha256']==q.digest(receipt)
    assert claims['published-programme-lead']['value']['schedule_basis']==basis
    assert claims['broadcast-utc']['status']=='unknown'
    assert claims['programme-verification']['value']=='review-required'


def test_nonmatching_schedule_does_not_supply_context(permission):
    obj=snapshot(datetime.now(timezone.utc))
    obj['programmes'][0]['title']='Another show'
    received=[]
    def decoder(reader,fmt):
        for i in range(3):
            yield frame(i)
    run(permission,Connection(),decoder,lambda *args:received.append(args),
        programme_schedule=obj)
    _,receipt,context=received[0]
    assert receipt['published_programme']['status']=='configured-title-conflict'
    assert 'conversation-context' not in {r['field'] for r in context['claims']}
