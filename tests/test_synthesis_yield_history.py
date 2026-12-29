"""Offline source-yield history, restart and ranking regression tests."""
import json

import pytest

from gobshite import synthesis_yield_history as history
from gobshite import synthesis_schedule as schedule
from gobshite import synthesis_collection_metrics as metrics
from test_synthesis_schedule import setup, counts
from test_synthesis_collection_metrics import row, SETTINGS


def result(speech=3., retained=1, status='time-limit'):
    return {'screened_seconds':3.,'speech_event_seconds':speech,
            'retained_clips':retained,'status':status}


def test_history_deduplicates_and_bounds():
    now=40*86400
    samples=[]
    for i in range(80):
        start=now-1000+10*i
        samples=history.record(samples,start,start+1,result())
    assert len(samples)==history.MAX_SAMPLES
    assert history.record(samples,samples[-1]['started_epoch'],
                          samples[-1]['finished_epoch'],result())==samples
    assert history.record(samples,now-1,now,result(status='cancelled'))==samples
    assert history.record(samples,now-1,now,{'screened_seconds':0.,
        'speech_event_seconds':0.,'retained_clips':0})==samples
    assert history.forecast(samples,now+history.MAX_AGE+1)['estimated_yield'] is None
    with pytest.raises(ValueError,match='Conflicting'):
        history.record(samples,samples[-1]['started_epoch'],
                       samples[-1]['finished_epoch'],result(0,0))


def test_time_window_and_recency_forecast():
    base=40*86400
    samples=[]
    for day in range(5):
        t=base+day*86400
        samples=history.record(samples,t+60,t+61,result())
        samples=history.record(samples,t+12*3600,t+12*3600+1,result(0,0))
    early=history.forecast(samples,base+5*86400+60)
    late=history.forecast(samples,base+5*86400+12*3600)
    assert early['samples']==late['samples']==10
    assert early['time_bin_samples']==late['time_bin_samples']==5
    assert early['estimated_yield']>early['source_mean']
    assert late['estimated_yield']<late['source_mean']
    assert early['estimated_yield']>late['estimated_yield']
    old=history.record([],base,base+1,result(0,0))
    recent=history.record(old,base+14*86400,base+14*86400+1,result())
    assert history.forecast(recent,base+14*86400+2)['source_mean']>.75


def test_status_restart_and_legacy_import(setup,monkeypatch):
    state,path,cfg,_,_=setup
    clock=[schedule.time.time()]
    monkeypatch.setattr(schedule.time,'time',lambda:clock[0])
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',
                        lambda self,loaded,stopping:counts(cfg))
    first=schedule.SynthesisSchedule(state,config=path)
    assert first.tick(lambda:None)
    saved=json.loads(first.path.read_text())
    assert len(saved['yield_history'])==1
    # Older releases persisted only the latest completed result.
    del saved['yield_history']
    first.path.write_text(json.dumps(saved),encoding='utf-8')
    clock[0]+=901
    second=schedule.SynthesisSchedule(state,config=path)
    assert second.tick(lambda:None)
    updated=json.loads(second.path.read_text())
    assert len(updated['yield_history'])==2
    loaded=schedule.load(path,state)
    assert history.from_status(updated,loaded,now=clock[0])==updated['yield_history']
    def fail(*args):
        raise TimeoutError('fixture')
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',fail)
    clock[0]+=901
    assert schedule.SynthesisSchedule(state,config=path).tick(lambda:None)
    blocked=json.loads(second.path.read_text())
    assert blocked['status']=='blocked'
    assert blocked['yield_history']==updated['yield_history']


def test_forecast_influences_rank_without_overriding_exploration():
    a=row('a','north',900,0,.9)
    b=row('b','north',910,0,.1)
    a['yield_prediction']={'samples':10,'estimated_yield':.2}
    b['yield_prediction']={'samples':10,'estimated_yield':.8}
    assert metrics.rank([a,b],[a,b],SETTINGS,1000)[0]==b
    report=metrics.coverage_report([a,b],SETTINGS)['regions']['north']
    assert report['historical_yield_samples']==20
    assert report['mean_predicted_yield']==pytest.approx(.5)
    assert report['mean_recent_yield']==pytest.approx(.5)
    a['started']=0
    assert metrics.rank([a,b],[a,b],SETTINGS,1000)[0]==a


def test_invalid_or_cross_config_history_rejected(setup):
    state,path,cfg,_,_=setup
    loaded=schedule.load(path,state)
    status={'schema':schedule.STATUS,'config_sha256':'a'*64,
            'training_authorized':False,'status':'waiting'}
    with pytest.raises(ValueError,match='pin'):
        history.from_status(status,loaded,now=schedule.time.time())
    with pytest.raises(ValueError,match='sample'):
        history.validate([{'unexpected':'field'}])
