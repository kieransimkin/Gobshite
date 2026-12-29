"""Approved outcome attribution and bounded positive evidence regression tests."""
from datetime import datetime

import pytest

from gobshite import synthesis_source_outcomes as outcomes
from gobshite import synthesis_coverage_index as index
from gobshite import synthesis_handoff as handoff
from gobshite import synthesis_collection_metrics as metrics
from gobshite import synthesis_qualification as q
from test_synthesis_research_handoff import setup_research
from test_synthesis_pending import configured
from test_synthesis_schedule import setup
from test_synthesis_corpus import approve, export_args
from test_synthesis_research_coverage import TARGET
from test_synthesis_collection_metrics import row, SETTINGS


def run(start, end):
    return {'started_epoch':start,'finished_epoch':end,'screened_seconds':30.,
            'speech_event_seconds':15.,'retained_clips':3}


def source(policy, grant, runs, region='south-east'):
    return {'policy':policy,'grant':grant,'history':runs,'region':region}


def test_approved_handoff_attribution_and_revocation(configured):
    spool,key,_,corpus,review,args,receipt=setup_research(configured)
    record,_,_=spool.inspect(key)
    received=datetime.fromisoformat(record['capture']['received_utc']).timestamp()
    sources={'slot':source(args['expected_analysis_policy'],spool.pin,
                           [run(received-5,received+5)])}
    ids=handoff.transfer_research(spool,key,corpus,review,**args)
    options=export_args(args)
    kwargs=dict(sources=sources,as_of=received+6,**options)
    assert not index.current(corpus,TARGET,**kwargs)['source_outcomes']
    approve(corpus,ids[0])
    report=index.current(corpus,TARGET,**kwargs)
    result=report['source_outcomes']['slot']
    assert result['matched_runs']==1
    assert 0<result['observed_approved_seconds']<=30
    assert 0<result['confirmed_fraction']<1
    assert index.current(corpus,TARGET,**kwargs)['source_outcomes']==report['source_outcomes']
    corpus.revoke(args['grant_id'])
    assert index.current(corpus,TARGET,**kwargs)['source_outcomes']=={}


def test_exact_pins_region_and_unique_time_match():
    p,g='a'*64,'b'*64
    sources={'slot':source(p,g,[run(100,200),run(150,250)])}
    item={'region':'south-east','seconds':10.,'attribution':{
        'analysis_policy_sha256':p,'collection_permission_sha256':g,'received_epoch':175}}
    result=outcomes.Outcomes(sources,300)
    result.add(item)
    assert result.report()=={}
    for change in ({'collection_permission_sha256':'c'*64},
                   {'analysis_policy_sha256':'d'*64},{'received_epoch':99}):
        result.add({**item,'attribution':{**item['attribution'],**change}})
    result.add({**item,'region':'north-east','attribution':{**item['attribution'],'received_epoch':110}})
    assert result.report()=={}
    result.add({**item,'seconds':100.,'attribution':{**item['attribution'],'received_epoch':110}})
    assert result.report()['slot']['observed_approved_seconds']==30.


def test_positive_outcomes_break_ties_but_not_exploration():
    a=row('a','north',900,0,.5)
    b=row('b','north',910,0,.5)
    b['approved_outcome']={'confirmed_fraction':.4,'matched_runs':2,
                           'observed_approved_seconds':8.}
    assert metrics.rank([a,b],[a,b],SETTINGS,1000)[0]==b
    report=metrics.coverage_report([a,b],SETTINGS)['regions']['north']
    assert report['matched_approved_runs']==2
    assert report['observed_approved_seconds']==8
    a['started']=0
    assert metrics.rank([a,b],[a,b],SETTINGS,1000)[0]==a


def test_legacy_cache_upgrades_without_manual_reset(configured):
    _,_,_,corpus,_,args,_=setup_research(configured)
    opts=export_args(args)
    index.initialize(corpus,TARGET,**opts)
    with corpus.tx() as db:
        import json
        body=json.loads(db.execute('SELECT body FROM coverage_policy').fetchone()[0])
        body['schema']=index.LEGACY_SCHEMA
        db.execute('UPDATE coverage_policy SET body=?',(json.dumps(body),))
    assert not index.current(corpus,TARGET,**opts)['truncated']
    with corpus.tx() as db:
        assert json.loads(db.execute('SELECT body FROM coverage_policy').fetchone()[0])['schema']==index.SCHEMA
