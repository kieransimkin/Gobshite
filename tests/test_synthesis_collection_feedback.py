"""Closed-loop ranking and private corpus feedback with synthetic fixtures."""
import json

import pytest

from gobshite import synthesis_collection_metrics as metrics
from gobshite import synthesis_collection_feedback as feedback
from gobshite import synthesis_collection_plan as plan
from gobshite import synthesis_schedule as schedule
from gobshite import synthesis_qualification as q
from test_synthesis_collection_metrics import row, SETTINGS
from test_synthesis_collection_plan import collection, tick
from test_synthesis_schedule import setup, write, counts
from test_synthesis_research_coverage import prepared, TARGET
from test_synthesis_corpus import export_args


def test_approved_gaps_steer_collection_even_before_pending_analysis():
    target={'kind':'pitch-rise','tokens':[],'min_clips':5}
    settings={**SETTINGS,'linguistic_targets':{'north':{'rise':target},'south':{'rise':target}}}
    a=row('a','north',900,0,.9)
    b=row('b','south',910,0,.1)
    assert metrics.rank([a,b],[a,b],settings,1000)[0]==a
    counts_by_region={'north':{'rise':5},'south':{'rise':0}}
    assert metrics.rank([a,b],[a,b],settings,1000,approved_counts=counts_by_region)[0]==b
    # A pending match can reduce outstanding discovery demand, but is not
    # included in the approved counts.
    b['stats']['linguistic']={'scanned_clips':5,'truncated':False,'hits':{'rise':5}}
    assert metrics.rank([a,b],[a,b],settings,1000,approved_counts=counts_by_region)[0]==a
    a['started']=1
    assert metrics.rank([a,b],[a,b],settings,1000,approved_counts=counts_by_region)[0]==a


def test_default_adaptive_without_configuration(collection):
    state,path,obj=collection
    _,_,rows=plan.inventory(path,state)
    from gobshite import synthesis_regional_targets as regional
    regions={'south-east','north-east','scotland'}
    targets, _=regional.build(regions)
    assert targets and set(targets)==regions
    assert all(r['adaptive']=={**metrics.defaults(regions),'linguistic_targets':targets} for r in rows)
    assert 'adaptive' not in obj


def test_real_index_feedback_and_pin(tmp_path):
    corpus,_,_,options=prepared(tmp_path)
    qualification=tmp_path/'qualification.json'
    qualification.write_text(json.dumps(options['qualification_report']),encoding='utf-8')
    binding={'registry':corpus.path,'qualification':qualification,
             'qualification_sha256':options['qualification_sha256']}
    status,approved=feedback.current(binding,TARGET)
    assert status['feedback_applied'] and status['status']=='ready'
    assert approved['south-east']['phrase-corrected']==1
    corpus.revoke(options['grant_id'])
    status,approved=feedback.current(binding,TARGET)
    assert approved['south-east']['phrase-corrected']==0
    with pytest.raises(PermissionError,match='changed'):
        feedback.current({**binding,'qualification_sha256':'a'*64},TARGET)
    missing=tmp_path/'absent.sqlite'
    with pytest.raises(ValueError):
        feedback.current({**binding,'registry':missing},TARGET)
    assert not missing.exists()


def test_plan_wires_feedback_and_falls_back(collection,monkeypatch):
    state,path,obj=collection
    root=path.parent
    directory=root/'research-registry'
    directory.mkdir()
    target={'kind':'pitch-rise','tokens':[],'min_clips':5}
    obj['adaptive']={**metrics.defaults({'south-east','north-east','scotland'}),
                     'linguistic_targets':{'south-east':{'rise':target},'north-east':{'rise':target}}}
    obj['research_corpus']={'registry':str(directory/'corpus.sqlite'),
                            'qualification':str(root/'qualification.json'),
                            'qualification_sha256':'a'*64}
    write(path,obj)
    now=schedule.time.time()
    for entry in obj['sources']:
        cfg=json.loads(open(entry['config'],encoding='utf-8').read())
        slot=q.digest({'config':entry['config']})
        write(state/f'synthesis-source-{slot}.json',{'schema':schedule.STATUS,
            'config_sha256':entry['config_sha256'],'status':'waiting',
            'started_epoch':now-120,'finished_epoch':now-90,
            'next_due_epoch':now-1,'counts':counts(cfg),'training_authorized':False})
    seen=[]
    def current(binding,targets,**kwargs):
        assert binding['registry']==directory/'corpus.sqlite'
        assert targets==obj['adaptive']['linguistic_targets']
        return {'status':'ready','feedback_applied':True}, {'south-east':{'rise':5},'north-east':{'rise':0}}
    monkeypatch.setattr(feedback,'current',current)
    def execute(self,cfg,stopping):
        seen.append(cfg['grant']['source_id'])
        return counts(cfg)
    monkeypatch.setattr(schedule.SynthesisSchedule,'execute',execute)
    assert tick(plan.CollectionPlan(state,config=path))
    assert seen==['fixture-2']
    report=json.loads((state/plan.COVERAGE).read_text())
    assert report['research_corpus']['feedback_applied']
    # Independent source selection remains available if feedback is lost.
    def unavailable(*a,**kwargs):
        raise PermissionError('fixture')
    monkeypatch.setattr(feedback,'current',unavailable)
    worker=plan.CollectionPlan(state,config=path)
    _,_,rows=plan.inventory(path,state)
    candidates=[]
    for entry in rows:
        child=schedule.SynthesisSchedule(state,config=entry['config'],expected_config_sha256=entry['pin'])
        child.path=state/f"synthesis-source-{entry['slot']}.json"
        candidates.append((entry,child,now-120))
    assert worker.adaptive_candidates(candidates,rows[0]['adaptive'],q.digest(obj),now,lambda:False,
                                       research=rows[0]['research_corpus'])
    report=json.loads((state/plan.COVERAGE).read_text())
    assert report['research_corpus']=={'status':'unavailable','feedback_applied':False}


def test_registry_must_be_outside_workspace(collection):
    state,path,obj=collection
    obj['adaptive']={**metrics.defaults({'south-east','north-east','scotland'}),
        'linguistic_targets':{'south-east':{'rise':{'kind':'pitch-rise','tokens':[],'min_clips':5}}}}
    obj['research_corpus']={'registry':str(state/'corpus.sqlite'),
        'qualification':str(path.parent/'qualification.json'),'qualification_sha256':'a'*64}
    write(path,obj)
    with pytest.raises(ValueError,match='separate'):
        plan.inventory(path,state)
