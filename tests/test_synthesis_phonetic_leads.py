"""Synthetic word-bound contrast opportunities and priority tests."""
import pytest

from gobshite import synthesis_phonetic_leads as leads

TARGETS={'foot':{'kind':'word-phones','tokens':['cut','ʊ'],'min_clips':2},
         'strut':{'kind':'word-phones','tokens':['cut','ʌ'],'min_clips':2},
         'exact':{'kind':'word-phones-exact','tokens':['hard','h','ɑː','d'],'min_clips':2},
         'phrase':{'kind':'phrase','tokens':['cut'],'min_clips':2}}


def phone(a,b,seq):
    return {'start':a,'end':b,'greedy_phones':seq}


def test_missing_sequences_do_not_count_as_hits():
    hits,opportunities=leads.word_evidence(TARGETS,{(1,2):'cut'},[])
    assert hits==set()
    assert opportunities=={'foot':leads.MISSING,'strut':leads.MISSING}


def test_matching_variant_is_not_opposite_variant_evidence():
    assert leads.word_evidence(TARGETS,{(1,2):'cut'},[phone(1,2,['k','ʊ','t'])])==({'foot'},{})
    assert leads.word_evidence(TARGETS,{(1,2):'cut'},[phone(1,2,['k','ʌ','t'])])==({'strut'},{})


def test_unmatched_and_additional_occurrences():
    hits,opportunities=leads.word_evidence(TARGETS,{(1,2):'cut',(2,3):'cut'},
        [phone(1,2,['k','ʊ','t']),phone(2,3,['k','ə','t'])])
    assert hits=={'foot'} and opportunities=={'strut':leads.UNMATCHED}
    assert leads.word_evidence(TARGETS,{(1,2):'cut',(2,3):'cut'},
        [phone(1,2,['k','ʊ','t'])])==({'foot'},{'strut':leads.MISSING})


def test_safe_scope_and_exact_sequence():
    assert leads.word_evidence(TARGETS,{(1,2):'heart'},[phone(1,2,['h','ɑː','d'])])==(set(),{})
    assert leads.word_evidence(TARGETS,{},[phone(1,2,['h','ɑː','d'])])==(set(),{})
    assert leads.word_evidence(TARGETS,{(1,2):'hard'},[phone(1,2,['h','ɑː','d','s'])])==(
        set(),{'exact':leads.UNMATCHED})
    assert leads.word_evidence(TARGETS,{(1,2):'hard'},[phone(1,2,['h','ɑː','d'])])==({'exact'},{})


def test_source_bonus_bounded_and_unknown():
    stats={'scanned_clips':4,'phonetic_opportunities':{'foot':4,'strut':2}}
    assert leads.source_bonus(stats,['foot','strut'],.5)==pytest.approx(.0375)
    assert leads.source_bonus(stats,['foot'],1.)==0.
    assert leads.source_bonus(stats,['other'],.5)==0.
    assert leads.source_bonus({'scanned_clips':1,'phonetic_opportunities':{'foot':2}},['foot'],.5)==0.


def test_review_credit_diminishes_without_consuming_quota():
    queue=leads.ReviewLeads()
    row={'region':'north','target_hits':[],'phonetic_opportunities':{
        'foot':leads.MISSING,'strut':leads.UNMATCHED,'phrase':leads.MISSING}}
    counts={'foot':2,'strut':0}
    score,reasons=queue.evaluate(row,TARGETS,counts,{'foot':.5})
    assert score==1.
    assert [r['target'] for r in reasons]==['foot','strut']
    queue.select(row,reasons)
    assert queue.evaluate(row,TARGETS,counts,{'foot':.5})[0]==.5
    assert counts=={'foot':2,'strut':0}
    assert queue.evaluate({**row,'region':'south'},TARGETS,counts,{'foot':.5})[0]==1.


def test_joint_opportunity_bonus_stays_bounded():
    stats={'scanned_clips':4,'phonetic_opportunities':{'foot':4},
           'prosodic_opportunities':{'rise':4}}
    assert leads.source_bonus(stats,['foot','rise'],.5)==pytest.approx(.05)
    stats['prosodic_opportunities']['foot']=4
    assert leads.source_bonus(stats,['foot','rise'],.5)==pytest.approx(.05)
    stats['prosodic_opportunities']['rise']=5
    assert leads.source_bonus(stats,['foot','rise'],.5)==0.
