"""Bound inventory enrichment and shortfall projection over synthetic SQLite."""
import copy
import json
import sqlite3

import pytest

from gobshite import panel_corpus_overview as panel
from gobshite import synthesis_coverage_index as index
from gobshite import synthesis_qualification as q
from test_panel_corpus_overview import registry,bind,add,item,pin,PROFILES

TARGETS={'north-west':{'phrase-one':{'kind':'phrase','tokens':['hello'],'min_clips':3},
                      'phones-one':{'kind':'phones','tokens':['ə'],'min_clips':2}},
         'south-east':{'unheard':{'kind':'pitch-rise','tokens':[],'min_clips':4}}}

def configure(path,*,legacy=False):
    policy=bind(path,schema=index.LEGACY_SCHEMA if legacy else index.SCHEMA)
    policy['targets_sha256']=q.digest(TARGETS)
    with sqlite3.connect(path) as db:
        db.execute('UPDATE coverage_policy SET body=?',(json.dumps(policy),))
    return {**policy,'schema':index.SCHEMA}

def enrich(path,policy):
    with sqlite3.connect(path) as db:
        index._check_policy(db,policy,TARGETS)

def targets(path):
    return panel.overview(path)['coverage']['target_coverage']

def test_enrich_existing_digest_only_policy_without_reindex(registry):
    policy=configure(registry)
    add(registry,1,entry=item())
    assert targets(registry)==dict(state='not-bound',targets_sha256=q.digest(TARGETS),regions=[])
    before=panel.overview(registry)['coverage']
    enrich(registry,policy)
    result=panel.overview(registry)['coverage']
    assert result['policy_sha256']==before['policy_sha256']==q.digest(policy)
    assert result['indexed_approved']==1 and not result['truncated']
    assert result['target_coverage']['state']=='available'
    enrich(registry,policy)
    with sqlite3.connect(registry) as db:
        stored=json.loads(db.execute('SELECT body FROM coverage_policy').fetchone()[0])
        assert index.unpack_policy(stored)==(policy,TARGETS)
        assert db.execute('SELECT count(*) FROM coverage_entries').fetchone()[0]==1
    assert targets(registry)==result['target_coverage']

def test_complete_targets_include_zero_hit_region_and_distinct_bases(registry):
    policy=configure(registry);enrich(registry,policy)
    add(registry,1,entry=item())
    out=targets(registry)
    assert out['state']=='available'
    nw,se=out['regions']
    assert nw['region']=='north-west' and se['region']=='south-east'
    assert nw['targets']==[
        dict(id='phones-one',kind='phones',count_basis='provisional-acoustic',target_clips=2,observed_clips=1,shortfall_clips=1),
        dict(id='phrase-one',kind='phrase',count_basis='reviewed-transcript',target_clips=3,observed_clips=1,shortfall_clips=2)]
    assert se['targets']==[dict(id='unheard',kind='pitch-rise',count_basis='provisional-acoustic',target_clips=4,observed_clips=0,shortfall_clips=4)]

@pytest.mark.parametrize('partial',['unindexed','unscanned','other'])
def test_incomplete_or_mixed_snapshot_never_claims_shortfall(registry,monkeypatch,partial):
    policy=configure(registry);enrich(registry,policy)
    add(registry,1,entry=item())
    if partial=='unindexed': add(registry,2)
    elif partial=='other': add(registry,2,entry={'status':'other'})
    else:
        add(registry,2,entry=item())
        monkeypatch.setattr(panel,'MAX_ROWS',1)
    out=targets(registry)
    assert out['state']=='partial'
    assert all(t['shortfall_clips'] is None for r in out['regions'] for t in r['targets'])
    assert out['regions'][0]['targets'][0]['observed_clips']==1

def test_expired_and_unassigned_excluded_from_complete_scope(registry):
    policy=configure(registry);enrich(registry,policy)
    add(registry,1,entry=item(),expired=True)
    add(registry,2,entry={'status':'unassigned'})
    out=targets(registry)
    assert out['state']=='available'
    assert all(t['observed_clips']==0 and t['shortfall_clips']==t['target_clips'] for r in out['regions'] for t in r['targets'])

def test_legacy_index_rebuild_still_invalidates_entries(registry):
    policy=configure(registry,legacy=True)
    add(registry,1,entry=item())
    enrich(registry,policy)
    assert targets(registry)['state']=='partial'
    assert panel.overview(registry)['coverage']['indexed_approved']==0

def test_tampered_inventory_and_changed_policy_fail_closed(registry):
    policy=configure(registry);enrich(registry,policy)
    altered=copy.deepcopy(TARGETS);altered['north-west']['phrase-one']['min_clips']=4
    with sqlite3.connect(registry) as db:
        with pytest.raises(ValueError,match='inventory differs'):
            index._check_policy(db,policy,altered)
        with pytest.raises(ValueError,match='policy changed'):
            index._check_policy(db,{**policy,'targets_sha256':q.digest(altered)},altered)
        db.execute('UPDATE coverage_policy SET body=?',(json.dumps({**policy,'target_inventory':altered}),))
    with pytest.raises(ValueError,match='inventory differs'): targets(registry)

@pytest.mark.parametrize('change',[{'reviewed':['phones-one']},{'provisional':['missing']},{'region':'south-east'}])
def test_cached_hits_must_match_bound_target_kinds_and_region(registry,change):
    policy=configure(registry);enrich(registry,policy)
    add(registry,1,entry={**item(),**change})
    with pytest.raises(ValueError,match='bound target inventory'): targets(registry)
