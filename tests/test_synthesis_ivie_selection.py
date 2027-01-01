"""Synthetic metadata selection; no real corpus labels or audio required."""
import copy
import pytest

from gobshite import synthesis_ivie_selection as selection
from gobshite import synthesis_prominence_benchmark as bench
from test_synthesis_ivie_import import fixture,build


def row(n,source,speaker,region='leeds',style='passage',people=None):
    result=dict(wav={'sha256':format(n,'064x')},source_group_sha256=source*64,
        speaker_group_sha256=speaker*64,region=region,style=style,start=0,end=72000)
    if people is not None:
        result['participant_group_sha256s']=[p*64 for p in people]
    return result


def inventory(rows):
    return dict(schema='gobshite.ivie-import-plan.v1',terms_acknowledged=True,
        training_authorized=False,cases=rows,excluded={
            k:[] for k in ('pcm_sha256','source_group_sha256','speaker_group_sha256')})


def pick(plan,budget,target=1):
    return selection.select(plan,plan_sha256=bench.digest(plan),
                            max_clips=budget,target_per_stratum=target)


def test_selection_prefers_distinct_strata_and_is_order_invariant():
    rows=[row(1,'a','a'),row(2,'b','b'),row(3,'c','c',region='london')]
    plan=inventory(rows)
    out=pick(plan,2)
    assert out['cases']==[rows[0],rows[2]]
    assert out['excluded']['speaker_group_sha256']==['b'*64]
    assert all(s['shortfall']==0 for s in out['selection']['strata'])
    reverse=pick(inventory(list(reversed(rows))),2)
    assert reverse['cases']==out['cases']
    assert reverse['selection']['strata']==out['selection']['strata']


def test_transitive_participant_and_source_groups_stay_together():
    rows=[row(1,'a','a',style='map-task',people=['a','b']),
          row(2,'b','b'),row(3,'b','c'),row(4,'d','d',region='london')]
    plan=inventory(rows)
    out=pick(plan,2)
    assert out['cases']==[rows[3]]
    assert out['selection']['component_count']==2
    assert out['excluded']['speaker_group_sha256']==[c*64 for c in 'abc']
    assert out['excluded']['source_group_sha256']==[c*64 for c in 'ab']
    assert any(s['shortfall'] for s in out['selection']['strata'])
    assert pick(plan,4)['cases']==rows


def test_excluded_secondary_participant_blocks_entire_component():
    rows=[row(1,'a','a',style='free-conversation',people=['a','b']),
          row(2,'c','a'),row(3,'d','d',region='london')]
    plan=inventory(rows)
    plan['excluded']['speaker_group_sha256']=['b'*64]
    out=pick(plan,3)
    assert out['cases']==[rows[2]]
    assert out['selection']['blocked_clips']==2


def test_paired_recording_requires_complete_declared_participants():
    for people in (None,['a'],['b','c'],['a','a']):
        with pytest.raises(ValueError,match='participant|Participant'):
            pick(inventory([row(1,'a','a',style='map-task',people=people)]),1)


def test_reject_changed_pin_and_inconsistent_original_source():
    plan=inventory([row(1,'a','a'),row(1,'b','b')])
    with pytest.raises(ValueError,match='pin'):
        selection.select(plan,plan_sha256='f'*64,max_clips=1,target_per_stratum=1)
    with pytest.raises(ValueError,match='different source'):
        pick(plan,1)


def test_no_fitting_component_is_not_a_partial_split():
    with pytest.raises(ValueError,match='No eligible'):
        pick(inventory([row(1,'a','a'),row(2,'b','a')]),1)


def test_import_and_evaluator_preserve_secondary_participants(tmp_path):
    plan,_=fixture(tmp_path)
    plan['cases'][0].update(style='map-task',participant_group_sha256s=['c'*64,'d'*64])
    ref=build(tmp_path,plan)
    assert ref['cases'][0]['participant_group_sha256s']==['c'*64,'d'*64]
    assert ref['ivie_import']['strata'][0]['speaker_groups']==2
    observations=dict(schema=bench.PREDICTIONS,reference_sha256=bench.digest(ref),
        pipeline_sha256=ref['pipeline_sha256'],training_authorized=False,cases=[])
    report=bench.evaluate(ref,observations,reference_sha256=bench.digest(ref),
        observations_sha256=bench.digest(observations),cluster=lambda *_:None)
    assert report['speaker_groups']==2
    plan['excluded']['speaker_group_sha256']=['d'*64]
    with pytest.raises(ValueError,match='participant overlaps'):
        build(tmp_path,plan)
