"""Synthetic review diversity, evidence filtering and fair ranking tests."""
from gobshite import synthesis_review_diversity as diversity
from gobshite import synthesis_research_worklist as worklist
from test_synthesis_research_worklist import row


def claim(field,value,status='operator-reported',interval=None):
    return {'field':field,'value':value,'status':status,'interval':interval}


def test_context_hints_preserve_evidence():
    record={'start':0,'end':100,'context':{'origin':{'source_kind':'radio'},
        'claims':[claim('delivery','read','publisher-reported'),
                  claim('delivery','animated','model-hypothesis'),
                  claim('recording-conditions','studio',interval=[0,20]),
                  claim('conversation-context','interview'),
                  claim('conversation-context','discussion','human-reviewed'),
                  claim('private-notes','private text')]}}
    result=diversity.hints(record)
    assert result=={'source-kind':{'value':'radio','evidence':'capture-origin'},
                   'delivery':{'value':'read','evidence':'publisher-reported'},
                   'conversation-context':{'value':'conflicting','evidence':'conflicting-reports'}}
    assert diversity.review_fields({'context_hints':result})[-1]=={
        'field':'recording-conditions','lead':'unknown'}


def candidate(key,label,expiry=100):
    return {**row(key,'north',[],expiry=expiry),'duration_seconds':15.,
            'context_hints':{'delivery':{'value':label,'evidence':'operator-reported'}}}


def baseline():
    return {'north':{'source_kind_seconds':{},
                     'reviewed_context_seconds':{'delivery':{'read':90.,'conversational':0.}}}}


def test_review_prefers_missing_delivery_within_linguistic_priority():
    a=candidate('a','read',1)
    b=candidate('b','conversational',2)
    assert worklist.rank([a,b],{})[0]['discovery_id']=='a'
    result=worklist.rank([a,b],{},approved_diversity=baseline())
    assert result[0]['discovery_id']=='b'
    assert result[0]['diversity_review_reasons'][0]['value']=='conversational'
    assert result[0]['diversity_review_priority']>0
    assert result[1]['diversity_review_priority']==0


def test_selected_leads_reduce_duplicate_review_demand():
    candidates=[candidate('a','conversational',1),candidate('b','conversational',2),
                candidate('c','animated',3)]
    result=worklist.rank(candidates,{},approved_diversity=baseline())
    assert [r['discovery_id'] for r in result]==['a','c','b']
    assert result[2]['diversity_review_priority']<result[0]['diversity_review_priority']


def test_unknown_and_conflicting_are_not_confirmed_coverage():
    a=candidate('a','conflicting',1)
    b=candidate('b','conversational',2)
    result=worklist.rank([a,b],{},approved_diversity=baseline())
    assert result[0]['discovery_id']=='b'
    assert result[1]['diversity_review_priority']==0
    assert result[1]['review_context_fields'][0]['lead']=='conflicting'


def test_linguistic_shortfall_takes_precedence_and_region_fairness():
    a={**candidate('a','read'), 'target_hits':['phrase']}
    b=candidate('b','conversational',1)
    c=row('c','south',[])
    targets={'north':{'phrase':{'kind':'phrase','tokens':['hello'],'min_clips':1}}}
    result=worklist.rank([b,c,a],targets,approved_diversity=baseline())
    assert [r['discovery_id'] for r in result]==['a','c','b']
