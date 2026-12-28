import json
from types import SimpleNamespace

import pytest

from gobshite import radio_pipeline as pipeline
from gobshite import radio_asr_queue as queue
from gobshite import radio_plan_builder as builder
from test_radio_plan_builder import prepare


def setup(root):
    captures,inv,spool,heldout,policy,_=prepare(root)
    state=root/'state'; state.mkdir()
    receipts=root/'receipts'; receipts.mkdir()
    fingerprint=builder.model_fingerprint(policy,builder.model_files(root/'model'))
    config=root/'queue.json'
    config.write_text(json.dumps({'schema':queue.SCHEMA,'root':str(captures),'spool':str(spool),
        'receipts':str(receipts),'permissions':str(inv),'heldout':[str(heldout)],
        'model_fingerprint':fingerprint,'interval_seconds':900,'batch_limit':1,
        'timeout_seconds':60,'min_free_bytes':256*1024**2}))
    settings=root/'pipeline.json'
    settings.write_text(json.dumps({'schema':pipeline.SCHEMA,'interval_seconds':900,'plan_limit':1,
        'review_limit':1,'prior_plans':[],'review_index':None}))
    return state,config,settings,spool


def report(*a,**kw):
    return {'planned':1,'completed':0,'pending':0,'approved':0,'rejected':0,'new':0,
            'preserved':0,'missing':1,'next_action':'collect-remaining-transcripts'}


def test_automatic_planning_and_round_robin(owned_tmp,monkeypatch):
    state,cfg,settings,spool=setup(owned_tmp)
    scans=[]; ticks=[]
    def scan(root,plan,*a,**kw):
        scans.append(plan.name)
        return report()
    monkeypatch.setattr(pipeline,'review_status',scan)
    asr=SimpleNamespace(config=cfg,tick=lambda _:ticks.append(True) or False)
    p=pipeline.RadioPipeline(state,config=settings,asr=asr)
    p.tick(lambda:None)
    assert len(list(spool.glob('plan-*.json')))==1 and len(scans)==1
    saved=json.loads(p.path.read_text())
    restarted=pipeline.RadioPipeline(state,config=settings,asr=asr)
    restarted.tick(lambda:None)
    assert len(list(spool.glob('plan-*.json')))==1 and len(scans)==1
    monkeypatch.setattr(pipeline.time,'time',lambda:saved['next_due_epoch']+1)
    restarted.next_check=0
    restarted.tick(lambda:None)
    assert len(list(spool.glob('plan-*.json')))==2 and len(set(scans))==2
    assert len(json.loads(p.path.read_text())['reviews'])==2 and len(ticks)==3


def test_wrong_model_never_stages(owned_tmp,monkeypatch):
    state,cfg,settings,spool=setup(owned_tmp)
    obj=json.loads(cfg.read_text());obj['model_fingerprint']='b'*64;cfg.write_text(json.dumps(obj))
    p=pipeline.RadioPipeline(state,config=settings,asr=SimpleNamespace(config=cfg,tick=lambda _:False))
    p.tick(lambda:None)
    assert not list(spool.glob('plan-*.json'))
    assert json.loads(p.path.read_text())['planner']['status']=='blocked'


def test_invalid_configuration_does_not_run_queue(owned_tmp):
    state,cfg,settings,spool=setup(owned_tmp)
    settings.write_text('{}')
    p=pipeline.RadioPipeline(state,config=settings,asr=SimpleNamespace(config=cfg,tick=lambda _:pytest.fail('unexpected queue execution')))
    assert not p.tick(lambda:None) and not p.tick(lambda:None)
    assert not list(spool.glob('plan-*.json'))
