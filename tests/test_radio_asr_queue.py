"""Synthetic queue integration tests, without actual inference."""
import json
from pathlib import Path

import pytest

from gobshite import radio_asr_queue as queue
from gobshite import radio_asr_schedule as ras
from gobshite import radio_plan_builder as builder
from gobshite.geezer_media import file_hash
from test_radio_plan_builder import prepare


def setup_queue(root):
    captures,inv,spool,heldout,policy,_ = prepare(root)
    state=root/'state'; state.mkdir()
    receipts=root/'receipts'; receipts.mkdir()
    first=builder.build(captures,inv,spool,heldout=[heldout],limit=1)
    second=builder.build(captures,inv,spool,heldout=[heldout],limit=1)
    config=root/'queue.json'
    config.write_text(json.dumps({'schema':queue.SCHEMA,'root':str(captures),'spool':str(spool),
        'receipts':str(receipts),'permissions':str(inv),'heldout':[str(heldout)],
        'model_fingerprint':first['model_fingerprint'],'interval_seconds':900,
        'batch_limit':1,'timeout_seconds':60,'min_free_bytes':256*1024**2}),encoding='utf-8')
    return config,state,spool,inv,policy,heldout,first,second


def test_multi_plan_queue_and_restart(owned_tmp,monkeypatch):
    config,state,spool,*_ = setup_queue(owned_tmp)
    monkeypatch.setattr(ras,'resources',lambda *a,**kw:{'disk_free_bytes':10*1024**3})
    calls=[]
    def execute(self,cfg,report,start):
        assert json.loads(self.path.read_text())['status']=='running'
        calls.append(cfg['plan_sha256'])
        return {'existing':0,'transcribed':1,'failed':0,'remaining':0}
    monkeypatch.setattr(ras.RadioASRSchedule,'execute',execute)
    for _ in range(2):
        q=queue.RadioASRQueue(state,config=config)
        assert q.tick(lambda:None)
    assert len(set(calls))==2
    assert not queue.RadioASRQueue(state,config=config).tick(lambda:pytest.fail('Completed plan replayed'))
    report=json.loads((state/queue.FILENAME).read_text())
    assert report['counts']=={'complete':2} and not report['training_authorized']
    assert len(list(spool.glob('schedule-*.json')))==2


def test_current_permissions_and_holdout_rechecked(owned_tmp):
    config,state,spool,inv,policy,heldout,first,second=setup_queue(owned_tmp)
    q=queue.RadioASRQueue(state,config=config)
    jobs={h:job for h,job,_ in q.scan()}
    job=jobs[first['plan_sha256']]
    assert ras.load(job.config,state)['plan_sha256']==first['plan_sha256']
    # Appending unrelated permissions must not invalidate an unchanged grant.
    inv.write_text(json.dumps(policy,indent=2),encoding='utf-8')
    ras.load(job.config,state)
    plan=json.loads(Path(first['plan']).read_text())
    audio=plan['clips'][0]['audio_sha256']
    heldout.write_text(json.dumps({'schema':builder.PLAN_SCHEMA,'clips':[{'audio_sha256':audio}]}))
    with pytest.raises(PermissionError,match='held-out'):
        ras.load(job.config,state)
    heldout.write_text(json.dumps({'schema':builder.PLAN_SCHEMA,'clips':[{'audio_sha256':'f'*64}]}))
    policy['clips']=[r for r in policy['clips'] if r['audio_sha256']!=audio]
    inv.write_text(json.dumps(policy),encoding='utf-8')
    with pytest.raises(PermissionError,match='removed or changed'):
        ras.load(job.config,state)
    ras.load(jobs[second['plan_sha256']].config,state)


def test_interrupted_plan_does_not_prevent_other_plan(owned_tmp,monkeypatch):
    config,state,*_=setup_queue(owned_tmp)
    q=queue.RadioASRQueue(state,config=config)
    h,job,_=q.scan()[0]
    job.save({'schema':ras.STATUS,'config_sha256':file_hash(job.config),'status':'running'})
    monkeypatch.setattr(ras,'resources',lambda *a,**kw:{'disk_free_bytes':10*1024**3})
    monkeypatch.setattr(ras.RadioASRSchedule,'execute',lambda self,cfg,*args: (
        pytest.fail('Interrupted plan replayed') if cfg['plan_sha256']==h else
        {'existing':0,'transcribed':1,'failed':0,'remaining':0}))
    assert q.tick(lambda:None)
    assert json.loads(job.path.read_text())['status']=='running'
    assert json.loads(q.path.read_text())['counts']=={'running':1,'complete':1}


def test_tampered_plan_stops_queue(owned_tmp):
    config,state,spool,*_=setup_queue(owned_tmp)
    plan=next(spool.glob('plan-*.json'))
    plan.write_text(plan.read_text()+' ')
    q=queue.RadioASRQueue(state,config=config)
    assert not q.tick(lambda:pytest.fail('Tampered plan launched'))


def test_revoked_plan_blocked_before_model_load(owned_tmp):
    config,state,spool,inv,policy,*_=setup_queue(owned_tmp)
    policy['clips']=[]
    inv.write_text(json.dumps(policy),encoding='utf-8')
    q=queue.RadioASRQueue(state,config=config)
    assert not q.tick(lambda:pytest.fail('Revoked plan launched'))
    assert json.loads(q.path.read_text())['counts']=={'blocked':1,'pending':1}


def test_new_plan_discovered_without_restarting_queue(owned_tmp,monkeypatch):
    captures,inv,spool,heldout,policy,_ = prepare(owned_tmp)
    state=owned_tmp/'state'; state.mkdir()
    receipts=owned_tmp/'receipts'; receipts.mkdir()
    first=builder.build(captures,inv,spool,heldout=[heldout],limit=1)
    config=owned_tmp/'queue.json'
    config.write_text(json.dumps({'schema':queue.SCHEMA,'root':str(captures),'spool':str(spool),
        'receipts':str(receipts),'permissions':str(inv),'heldout':[str(heldout)],
        'model_fingerprint':first['model_fingerprint'],'interval_seconds':900,
        'batch_limit':1,'timeout_seconds':60,'min_free_bytes':256*1024**2}),encoding='utf-8')
    monkeypatch.setattr(ras,'resources',lambda *a,**kw:{'disk_free_bytes':10*1024**3})
    monkeypatch.setattr(ras.RadioASRSchedule,'execute',lambda *a: {
        'existing':0,'transcribed':1,'failed':0,'remaining':0})
    q=queue.RadioASRQueue(state,config=config)
    assert q.tick(lambda:None)
    builder.build(captures,inv,spool,heldout=[heldout],limit=1)
    q.next_check=0
    assert q.tick(lambda:None)
    assert json.loads(q.path.read_text())['counts']=={'complete':2}
