"""Synthetic worklist ranking, bounded receipt inspection and persistence."""
import json
import sqlite3
import time

import pytest

from gobshite import synthesis_linguistic_coverage as lc
from gobshite import synthesis_research_worklist as worklist
from gobshite import synthesis_qualification as q
from test_synthesis_linguistic_coverage import populate, TARGETS, PIN, GRANT
from test_synthesis_pending import configured
from test_synthesis_schedule import setup


def test_candidate_scan_has_only_review_pins_and_target_ids():
    with sqlite3.connect(':memory:') as db:
        populate(db)
        report = lc.scan(db, TARGETS, PIN, GRANT, include_candidates=True)
    row, = report['candidates']
    assert set(row) == {'discovery_id', 'analysis_sha256', 'analysis_policy_sha256',
                        'collection_permission_sha256', 'expires_epoch',
                        'target_hits', 'duration_seconds'}
    assert row['target_hits'] == ['phone-a', 'phrase-a', 'rise-a']
    assert row['analysis_policy_sha256'] == PIN
    assert row['collection_permission_sha256'] == GRANT
    assert row['duration_seconds'] == 3


def test_candidate_scan_respects_budget(monkeypatch):
    with sqlite3.connect(':memory:') as db:
        populate(db)
        monkeypatch.setattr(lc, 'MAX_BYTES', 1)
        report = lc.scan(db, TARGETS, PIN, GRANT, include_candidates=True)
    assert report['candidates'] == [] and report['truncated']


def row(key, region, hits, source='a', expiry=100):
    return {'discovery_id':key, 'region':region, 'target_hits':hits,
            'collection_permission_sha256':source, 'expires_epoch':expiry}


def test_region_fairness_and_rare_target_priority():
    targets = {'north':TARGETS, 'south':TARGETS}
    candidates = [row('n1','north',['phrase-a']),
                  row('n2','north',['phrase-a']),
                  row('n3','north',['rise-a']),
                  row('s1','south',[],source='b')]
    chosen = worklist.rank(candidates, targets, limit=3)
    assert [r['discovery_id'] for r in chosen] == ['n3','s1','n1']
    assert [r['priority'] for r in chosen] == [1,2,3]
    assert worklist.rank(list(reversed(candidates)),targets,limit=3) == chosen


def test_satisfied_target_yields_to_unmet_target():
    targets = {'north': {'rise-a':TARGETS['rise-a'], 'fall-a':TARGETS['fall-a']}}
    candidates = [row('1','north',['rise-a'],expiry=1),
                  row('2','north',['rise-a'],expiry=2),
                  row('3','north',['fall-a'],expiry=3),
                  row('4','north',['fall-a'],expiry=4)]
    assert [r['discovery_id'] for r in worklist.rank(candidates,targets)] == ['1','3','2','4']


def test_duplicate_and_limit_rejected():
    candidate = row('x','north',[])
    with pytest.raises(ValueError,match='Duplicate'):
        worklist.rank([candidate,candidate],{})
    with pytest.raises(ValueError,match='Bound'):
        worklist.rank([],{},limit=0)


def test_snapshot_no_overwrite(tmp_path):
    report = {'schema':worklist.SCHEMA, 'training_authorized':False,
              'candidates':[], 'created_epoch':time.time()}
    dest = tmp_path / 'review.json'
    assert worklist.save_snapshot(dest,report) == q.digest(report)
    assert json.loads(dest.read_text()) == report
    with pytest.raises(ValueError,match='fresh'):
        worklist.save_snapshot(dest,report)


def test_build_uses_live_pinned_queue(configured, monkeypatch, tmp_path):
    from gobshite import synthesis_collection_plan as plan
    from gobshite import synthesis_schedule as schedule
    from gobshite import synthesis_analysis_queue as analysis
    from test_synthesis_handoff import prepared
    spool,key,_,obs,_,_,_,_ = prepared(configured)
    cfg,_,_ = configured
    pin = cfg['config_sha256']
    analysis.store(spool,key,obs,pin)
    # The real queue, receipt and scan are used. Supply a validated plan and
    # schedule through the existing loader seams rather than writing models.
    monkeypatch.setattr(plan,'inventory',lambda *a: ('f'*64,900,[
        {'region':'north','config':tmp_path/'schedule.json','pin':pin}]))
    monkeypatch.setattr(schedule,'load',lambda *a: cfg)
    # Synthetic handoff observations omit some real provenance fields,
    # so check the orchestration separately from the strict scan fixtures.
    def scan(db, entries, policy, grant, **kw):
        assert policy == pin and grant == spool.pin and kw['include_candidates']
        stored = db.execute('SELECT sha256 FROM analyses WHERE clip_id=?',(key,)).fetchone()[0]
        return {'scanned_clips':1,'truncated':False,'hits':{'rise-a':1},
                'candidates':[{'discovery_id':key,'analysis_sha256':stored,
                    'analysis_policy_sha256':policy,'collection_permission_sha256':grant,
                    'expires_epoch':time.time()+60,'target_hits':['rise-a'],'duration_seconds':8}]}
    monkeypatch.setattr(lc,'scan',scan)
    report = worklist.build(tmp_path/'plan.json',tmp_path,{'north':TARGETS})
    assert report['candidates'][0]['discovery_id'] == key
    assert report['targets_sha256'] == q.digest({'north':TARGETS})
    assert report['research_eligibility_verified'] is False
    assert spool.pending() == [key]

    # A normal corpus-aware worklist uses the incremental index with no opt-in.
    from gobshite import synthesis_coverage_index as index
    from gobshite import synthesis_research_coverage as coverage
    calls = []
    def current(corpus, targets, **options):
        calls.append((corpus, targets, options))
        return {'truncated':True, 'excluded_other_qualification':0}
    monkeypatch.setattr(index, 'current', current)
    def no_direct_scan(*a, **kw):
        raise AssertionError('default worklist must not run direct full scan')
    monkeypatch.setattr(coverage, 'measure', no_direct_scan)
    corpus = object()
    report = worklist.build(tmp_path/'plan.json', tmp_path, {'north':TARGETS},
                            research_corpus=corpus, qualification_report={},
                            qualification_sha256=PIN)
    assert calls == [(corpus, {'north':TARGETS},
                     {'qualification_report':{}, 'qualification_sha256':PIN})]
    assert report['approved_corpus_feedback_applied'] is False
    assert report['candidates'][0]['discovery_id'] == key


def test_alias_review_leads_diversify_grants_after_clip_quota():
    targets={'north':{'phone':{'kind':'phones','tokens':['a'],'min_clips':2}}}
    candidates=[row('a','north',['phone'],source='a',expiry=1),
                row('b','north',['phone'],source='a',expiry=2),
                row('c','north',['phone'],source='b',expiry=3)]
    result=worklist.rank(candidates,targets,approved_counts={'north':{'phone':2}},
                         alias_gaps={'north':{'phone':.5}})
    assert [r['discovery_id'] for r in result]==['a','c','b']
    assert [r['alias_review_priority'] for r in result]==[.5,.5,.25]
    assert all(r['alias_review_reasons'][0]['evidence']=='provisional-target-hit' for r in result)


def test_phonetic_opportunities_follow_matches_and_preserve_quota():
    targets={'north':{'probe':{'kind':'word-phones','tokens':['cut','ʌ'],'min_clips':2}}}
    hit=row('hit','north',['probe'],expiry=4)
    missing={**row('missing','north',[],expiry=3),
             'phonetic_opportunities':{'probe':'missing-phone-sequence'}}
    unmatched={**row('unmatched','north',[],expiry=2),
               'phonetic_opportunities':{'probe':'unmatched-phone-sequence'}}
    ordinary=row('ordinary','north',[],expiry=1)
    result=worklist.rank([ordinary,unmatched,missing,hit],targets)
    assert [r['discovery_id'] for r in result]==['hit','missing','unmatched','ordinary']
    assert result[1]['phonetic_review_priority']==.5
    assert result[2]['phonetic_review_priority']==.125
    assert not result[1]['target_hits'] and not result[2]['target_hits']


def test_partial_pitch_reviews_follow_matches_without_consuming_quotas():
    targets={'north':{'rise':{'kind':'pitch-rise','tokens':[],'min_clips':2}}}
    hit=row('hit','north',['rise'],expiry=4)
    a={**row('a','north',[],expiry=2),
       'prosodic_opportunities':{'rise':'incomplete-pitch-contour'}}
    b={**row('b','north',[],expiry=3),
       'prosodic_opportunities':{'rise':'incomplete-pitch-contour'}}
    ordinary=row('ordinary','north',[],expiry=1)
    result=worklist.rank([ordinary,a,b,hit],targets)
    assert [r['discovery_id'] for r in result]==['hit','a','b','ordinary']
    assert result[1]['prosodic_review_priority']==.25
    assert result[2]['prosodic_review_priority']==.125
    assert not result[1]['target_hits'] and not result[2]['target_hits']


def test_timing_variety_breaks_review_ties_without_filling_quotas():
    from gobshite import synthesis_word_timing as timing
    from test_synthesis_word_timing import fixture
    a={**row('a','north',[],expiry=1),'word_timing':timing.describe(fixture())}
    b={**a,'discovery_id':'b','expires_epoch':2}
    c={**a,'discovery_id':'c','expires_epoch':3,
       'word_timing':timing.describe(fixture((.1,.5,.1,.5,.1),gap=.3))}
    result=worklist.rank([b,c,a],{})
    assert [r['discovery_id'] for r in result]==['a','c','b']
    assert result[1]['timing_review_priority']>result[2]['timing_review_priority']
    assert not any(r['target_hits'] for r in result)


def test_approved_timing_baseline_prioritises_less_represented_bins():
    from gobshite import synthesis_word_timing as timing
    from test_synthesis_word_timing import fixture
    ordinary=timing.describe(fixture())
    varied=timing.describe(fixture((.1,.5,.1,.5,.1),gap=.3))
    a={**row('a','north',[],expiry=1),'word_timing':ordinary}
    b={**row('b','north',[],expiry=2),'word_timing':varied}
    baseline={'north':{field:{value:5} for field,value in timing.bins(ordinary).items()}}
    assert [r['discovery_id'] for r in worklist.rank([a,b],{})]==['a','b']
    result=worklist.rank([a,b],{},timing_baseline=baseline)
    assert [r['discovery_id'] for r in result]==['b','a']
    assert result[0]['timing_review_priority']>result[1]['timing_review_priority']


def test_vowel_occupancy_variety_breaks_review_ties():
    from gobshite import synthesis_vowel_occupancy as vowel
    from test_synthesis_vowel_occupancy import fixture, cluster
    a={**row('a','north',[],expiry=1),
        'vowel_occupancy':vowel.describe(fixture(),cluster=cluster)}
    b={**a,'discovery_id':'b','expires_epoch':2}
    c={**a,'discovery_id':'c','expires_epoch':3,
        'vowel_occupancy':vowel.describe(fixture(200),cluster=cluster)}
    result=worklist.rank([a,b,c],{})
    assert [r['discovery_id'] for r in result]==['a','c','b']
    assert result[0]['vowel_review_priority']==1.
    assert result[2]['vowel_review_priority']==.5
    assert not any(r['target_hits'] for r in result)


def test_vowel_occupancy_diversifies_comparable_review_leads():
    from gobshite import synthesis_vowel_occupancy as vowel
    from test_synthesis_vowel_occupancy import fixture,cluster
    a={**row('a','north',[],expiry=1),'vowel_occupancy':vowel.describe(fixture(),cluster=cluster)}
    b={**a,'discovery_id':'b','expires_epoch':2}
    c={**a,'discovery_id':'c','expires_epoch':3,
        'vowel_occupancy':vowel.describe(fixture(200),cluster=cluster)}
    result=worklist.rank([b,c,a],{})
    assert [r['discovery_id'] for r in result]==['a','c','b']
    assert [r['vowel_review_priority'] for r in result]==[1.,1.,.5]
    assert not any(r['target_hits'] for r in result)
