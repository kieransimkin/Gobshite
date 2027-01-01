"""Synthetic alias targets; never infer independent people or accent identity."""
import json
import pytest

from gobshite import synthesis_target_diversity as diversity

PIN='a'*64
TARGETS={'scotland':{'phrase':{'kind':'phrase','min_clips':2},
                     'phone':{'kind':'word-phones-exact','min_clips':5}},
         'yorkshire':{'rise':{'kind':'pitch-rise','min_clips':1}}}


def item(alias,region='scotland',reviewed=None,provisional=None):
    return dict(region=region,diversity={'speaker':alias*64},
                reviewed=reviewed or [],provisional=provisional or [])


def regions():
    return {'scotland':{'approved_clips':8,'targets':{
        'phrase':{'target_clips':2,'count_basis':'reviewed-transcript','reviewed_phrase_clips':8},
        'phone':{'target_clips':5,'count_basis':'provisional-acoustic','provisional_acoustic_clips':8}}},
        'yorkshire':{'approved_clips':0,'targets':{
        'rise':{'target_clips':1,'count_basis':'provisional-acoustic','provisional_acoustic_clips':0}}}}


def test_repeated_clips_do_not_satisfy_alias_quota():
    coverage=diversity.Coverage(TARGETS)
    for _ in range(8):
        coverage.add(item('b',reviewed=['phrase'],provisional=['phone']))
    report=coverage.report(PIN)
    assert report['regions']['scotland']=={
        'phrase':{'alias_target':2,'observed_aliases_capped':1},
        'phone':{'alias_target':3,'observed_aliases_capped':1}}
    gaps=diversity.gaps(report,regions(),PIN)
    assert gaps['scotland']==pytest.approx((.5+2/3)/2)
    assert gaps['yorkshire']==1
    assert 'b'*64 not in json.dumps(report)


def test_distinct_aliases_saturate_and_are_order_invariant():
    clips=[item(c,reviewed=['phrase'],provisional=['phone']) for c in 'bcdefabc']
    outputs=[]
    for rows in (clips,list(reversed(clips))):
        coverage=diversity.Coverage(TARGETS)
        for clip in rows:
            coverage.add(clip)
        outputs.append(coverage.report(PIN))
    assert outputs[0]==outputs[1]
    assert diversity.gaps(outputs[0],regions(),PIN)=={'scotland':0.,'yorkshire':1.}
    assert outputs[0]['regions']['scotland']['phone']['observed_aliases_capped']==3


def test_acoustic_and_text_hits_remain_separate():
    coverage=diversity.Coverage(TARGETS)
    with pytest.raises(ValueError,match='evidence kind'):
        coverage.add(item('b',reviewed=['phone']))
    with pytest.raises(ValueError,match='evidence kind'):
        coverage.add(item('b',provisional=['phrase']))
    coverage.add(item('b',reviewed=['phrase']))
    assert coverage.report(PIN)['regions']['scotland']['phone']['observed_aliases_capped']==0


def test_invalid_or_unbound_report():
    coverage=diversity.Coverage(TARGETS)
    coverage.add(item('b',reviewed=['phrase'],provisional=['phone']))
    report=coverage.report(PIN)
    with pytest.raises(ValueError):
        diversity.gaps(report,regions(),'c'*64)
    report['regions']['scotland']['phrase']['observed_aliases_capped']=3
    with pytest.raises(ValueError):
        diversity.gaps(report,regions(),PIN)


def test_region_priority_preserves_duration_and_unknowns():
    assert diversity.combine({'scotland':0.,'yorkshire':.8},
        {'scotland':1.,'yorkshire':1.,'unknown':1.})=={'scotland':.5,'yorkshire':.8}
    assert diversity.combine({'scotland':.2},{})=={'scotland':.2}


def test_per_target_feedback_inventory_and_review_leads():
    coverage=diversity.Coverage(TARGETS)
    coverage.add(item('b',reviewed=['phrase'],provisional=['phone']))
    report={'training_authorized':False,'regions':regions(),
            'target_alias_coverage':coverage.report(PIN)}
    gaps=diversity.feedback_gaps(report,TARGETS,PIN)
    assert gaps['scotland']['phrase']==.5
    assert gaps['scotland']['phone']==pytest.approx(2/3)
    assert diversity.feedback_gaps(report,TARGETS,'f'*64) is None
    assert diversity.feedback_gaps(report,{'scotland':TARGETS['scotland']},PIN) is None
    leads=diversity.ReviewLeads(gaps)
    a={'region':'scotland','collection_permission_sha256':'a','target_hits':['phrase']}
    b={**a,'collection_permission_sha256':'b'}
    assert leads.evaluate(a)[0]==.5
    leads.select(a)
    assert leads.evaluate(a)[0]==.25
    assert leads.evaluate(b)[0]==.5
    assert gaps['scotland']['phrase']==.5
