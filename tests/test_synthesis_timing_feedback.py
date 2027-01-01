"""Synthetic approved timing aggregates; no real speech or identity data."""
import pytest
from gobshite import synthesis_timing_feedback as feedback
from gobshite import synthesis_word_timing as timing
from test_synthesis_word_timing import fixture

PIN='a'*64


def item(obs=None):
    return {'region':'north','seconds':3.,'word_timing':timing.describe(obs or fixture())}


def report(coverage,total):
    return {'training_authorized':False,'targets_sha256':PIN,
            'regions':{'north':{'approved_clips':total}},
            'word_timing_coverage':coverage.report(PIN)}


def test_approved_extraction_requires_exact_clip_scope():
    obs=fixture()
    entry={'record':{'source':{'rate':obs['rate']},'candidate':{'start':0,'end':obs['end']},
        'observations':{**obs,'scope':[0,obs['end']]}}}
    assert feedback.extract(entry)==timing.describe(obs)
    entry['record']['observations']['scope']=[1,obs['end']]
    assert feedback.extract(entry) is None


def test_unenriched_unavailable_and_measured_distinct():
    c=feedback.Coverage(['north'])
    for _ in range(5):
        c.add(item())
    c.add({'region':'north','seconds':3.,'word_timing':None})
    c.add({'region':'north','seconds':3.})
    r=report(c,7)
    row=r['word_timing_coverage']['regions']['north']
    assert (row['measured'],row['unavailable'],row['unenriched'])==(5,1,1)
    assert feedback.baseline(r,PIN)=={}
    c.rows['north']['unenriched']=0
    assert feedback.baseline(report(c,6),PIN)=={'north':row['bins']}


def test_small_samples_and_wrong_binding_do_not_steer():
    c=feedback.Coverage(['north'])
    for _ in range(4):
        c.add(item())
    assert feedback.baseline(report(c,4),PIN)=={}
    c.add(item())
    r=report(c,5)
    assert feedback.baseline(r,'b'*64)=={}
    assert feedback.baseline(report(c,6),PIN)=={}
    r['word_timing_coverage']['regions']['north']['bins']['aligned-word-rate']['medium']=4
    assert feedback.baseline(r,PIN)=={}


def test_invalid_cached_descriptor_rejected():
    c=feedback.Coverage(['north'])
    with pytest.raises(ValueError,match='indexed word timing'):
        c.add({**item(),'seconds':1.})


def test_source_bonus_requires_measured_source_and_stays_bounded():
    c=feedback.Coverage(['north'])
    for _ in range(5):
        c.add(item())
    approved=feedback.baseline(report(c,5),PIN)['north']
    familiar={'word_timing_coverage':approved,'scanned_clips':5}
    rare={'word_timing_coverage':{'aligned-word-rate':{'slow':3},
         'inter-word-gap-share':{'high':3},'word-duration-variation':{'high':3}},
         'scanned_clips':5}
    assert feedback.source_bonus(familiar,approved,.5)==0.
    assert feedback.source_bonus(rare,approved,.5)==pytest.approx(.025)
    assert feedback.source_bonus(rare,approved,1.)==0.
    assert feedback.source_bonus({**rare,'scanned_clips':2},approved,.5)==0.
    assert feedback.source_bonus(rare,None,.5)==0.


def test_review_priority_uses_approved_counts_without_mutating_them():
    c=feedback.Coverage(['north'])
    for _ in range(5):
        c.add(item())
    baseline=feedback.baseline(report(c,5),PIN)
    p=timing.Priorities(baseline)
    common={'region':'north','word_timing':item()['word_timing']}
    varied={'region':'north','word_timing':item(fixture((.1,.5,.1,.5,.1),gap=.3))['word_timing']}
    assert p.evaluate(common)[0]==pytest.approx(1/6)
    assert p.evaluate(varied)[0]>p.evaluate(common)[0]
    p.select(common)
    assert p.evaluate(common)[0]==pytest.approx(1/7)
    assert p.evaluate({**common,'region':'south'})[0]==1.
    assert baseline['north']['aligned-word-rate']=={'medium':5}
