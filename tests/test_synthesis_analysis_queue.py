"""Offline full-analysis queue and receipt lifecycle tests."""
import pytest

from gobshite import synthesis_analysis_queue as analysis
from gobshite import synthesis_schedule as schedule
from test_synthesis_handoff import prepared
from test_synthesis_pending import configured, queue
from test_synthesis_schedule import setup, write, receiver_result


def test_receipt_lifecycle_and_handoff(configured):
    spool,key,corpus,obs,review,args,_,_ = prepared(configured)
    pin = 'e'*64
    assert analysis.missing(spool,pin,1)==[key]
    assert analysis.store(spool,key,obs,pin)
    assert not analysis.store(spool,key,obs,pin)
    assert analysis.missing(spool,pin,1)==[]
    receipt=analysis.inspect(spool,key,expected_policy=pin)
    assert receipt['observation']==obs and not receipt['training_authorized']
    with pytest.raises(PermissionError,match='policy changed'):
        analysis.missing(spool,'f'*64,1)
    with pytest.raises(ValueError,match='Conflicting'):
        analysis.store(spool,key,{**obs,'extra':'changed'},pin)
    from gobshite.synthesis_handoff import transfer
    assert transfer(spool,key,corpus,receipt['observation'],review,**args)
    with spool.tx() as db:
        assert db.execute('SELECT count(*) FROM analyses').fetchone()[0]==0


def test_revocation_expiry_and_budget(configured,monkeypatch):
    spool,key,_,obs,_,_,_,_ = prepared(configured)
    pin='e'*64
    old=spool.retention['max_bytes']
    spool.retention['max_bytes']=1
    with pytest.raises(ValueError,match='storage budget'):
        analysis.store(spool,key,obs,pin)
    spool.retention['max_bytes']=old
    assert analysis.store(spool,key,obs,pin)
    _,_,expiry=spool.inspect(key)
    _,grant_path,grant=configured
    write(grant_path,{**grant,'revoked':True})
    with pytest.raises(PermissionError):
        analysis.inspect(spool,key,expected_policy=pin)
    monkeypatch.setattr(analysis.time,'time',lambda: expiry+1)
    assert spool.purge_expired()==1
    with spool.tx() as db:
        assert db.execute('SELECT count(*) FROM analyses').fetchone()[0]==0


def test_migrate_existing_v1_queue(configured):
    cfg,_,_=configured
    spool,key,_,obs,_,_,_,_=prepared(configured)
    with spool.tx() as db:
        db.execute('DROP TABLE analyses')
        db.execute('PRAGMA user_version=1')
    reopened=queue(cfg)
    assert reopened.pending()==[key]
    assert analysis.store(reopened,key,obs,'e'*64)


def test_run_bounded_idempotent(configured):
    cfg,_,_=configured
    spool,key,_,obs,_,_,_,_=prepared(configured)
    cfg['analysis']={'batch_limit':1}
    seen=[]
    def factory(cfg,event):
        seen.append('factory')
        return {'events':event}
    def analyser(queue,actual,**kwargs):
        assert actual==key
        seen.append('analyse')
        return obs
    assert analysis.run(spool,cfg,object(),factory=factory,analyser=analyser,verify=lambda c:None)==1
    assert analysis.run(spool,cfg,object(),factory=factory,analyser=analyser,verify=lambda c:None)==0
    assert seen==['factory','analyse']


def test_scheduler_analysis_counts(configured,monkeypatch):
    cfg,_,_=configured
    spool,key,_,obs,_,_,_,_=prepared(configured)
    cfg['analysis']={'batch_limit':1}
    def run(pending,actual,provider):
        assert pending.pending()==[key]
        return 1
    monkeypatch.setattr(analysis,'run',run)
    result=schedule.discover(cfg,receiver=lambda *a,**kw: receiver_result(0),
                             provider_factory=lambda *a,**kw:object(),observer=lambda *a,**kw:obs)
    assert result['analysed_clips']==1 and not result['training_authorized']
    with pytest.raises(ValueError,match='count'):
        schedule.validate_result({**result,'analysed_clips':2},cfg)
