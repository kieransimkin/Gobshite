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


def acoustic(key, span, words=10, pattern='single-cluster', expiry=100):
    return {**row(key,'north',[],expiry=expiry),'acoustic_descriptors':{
        'evidence':'existing-acoustic-observations','duration_seconds':6.,
        'pitch':{'central_range_semitones':span,'high_confidence_frames':24},
        'word_rate':{'aligned_word_hypotheses':words,'words_per_clip_minute':10*words},
        'turn_pattern':{'evidence':'anonymous-clusters-only','pattern':pattern}}}


def test_acoustic_bins_and_unknown_evidence():
    a=acoustic('a',4,18,'alternating-clusters')
    assert diversity.acoustic_bins(a)=={'pitch-range':'medium','word-rate':'fast',
                                        'turn-pattern':'alternating-clusters'}
    a['acoustic_descriptors']['pitch']['high_confidence_frames']=23
    a['acoustic_descriptors']['word_rate']['words_per_clip_minute']=17
    a['acoustic_descriptors']['turn_pattern']['evidence']='unverified'
    assert diversity.acoustic_bins(a)=={}
    assert diversity.acoustic_bins(row('unknown','north',[]))=={}


def test_acoustic_variety_default_and_diminishing_credit():
    a=acoustic('a',2,8,expiry=1)
    b=acoustic('b',2,8,expiry=2)
    c=acoustic('c',10,20,'alternating-clusters',expiry=3)
    ranked=worklist.rank([a,b,c],{})
    assert [r['discovery_id'] for r in ranked]==['a','c','b']
    assert ranked[0]['acoustic_review_priority']==1.
    assert ranked[1]['acoustic_review_priority']==1.
    assert ranked[2]['acoustic_review_priority']==.5
    assert all(r['evidence']=='provisional-acoustic-descriptor'
               for r in ranked[2]['acoustic_review_reasons'])


def test_linguistic_targets_and_context_still_outrank_acoustic_bins():
    a={**candidate('a','conversational',2),'target_hits':['phrase']}
    b=acoustic('b',10,20,'alternating-clusters',expiry=1)
    targets={'north':{'phrase':{'kind':'phrase','tokens':['hello'],'min_clips':1}}}
    assert worklist.rank([b,a],targets)[0]['discovery_id']=='a'
    a['target_hits']=[]
    assert worklist.rank([b,a],{},approved_diversity=baseline())[0]['discovery_id']=='a'


def test_acoustic_priority_is_region_local():
    a=acoustic('a',2,8,expiry=1)
    b={**acoustic('b',2,8,expiry=2),'region':'south'}
    result=worklist.rank([a,b],{})
    assert [r['acoustic_review_priority'] for r in result]==[1.,1.]


def test_context_provenance_weights_and_unsupported_hints():
    reported=candidate('a','conversational',1)
    reviewed=candidate('b','conversational',2)
    reviewed['context_hints']['delivery']['evidence']='human-reviewed'
    unsupported=candidate('c','conversational',0)
    unsupported['context_hints']['delivery']['evidence']='model-hypothesis'
    priorities=diversity.Priorities(baseline())
    assert priorities.evaluate(reviewed)[0]==2*priorities.evaluate(reported)[0]
    assert priorities.evaluate(unsupported)==(0.,[])
    priorities.select(unsupported)
    assert priorities.evaluate(reviewed)[0]==.25
    priorities.select(reported)
    assert priorities.evaluate(reviewed)[0]==.1875
    result=worklist.rank([reported,reviewed,unsupported],{},approved_diversity=baseline())
    assert result[0]['discovery_id']=='b'
