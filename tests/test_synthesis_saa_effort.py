"""Synthetic matched study fixtures; no empirical reviewer results."""
import copy
import pytest

from gobshite import synthesis_saa_effort as study
from gobshite import synthesis_saa_navigation as nav
from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_saa_annotator as ui
from gobshite import synthesis_qualification as q
from test_synthesis_saa_reference import reference, ANNOTATION, R
from test_synthesis_saa_annotator import review

A='1'*64
U='2'*64
REF='3'*64


def fixture(root,selection):
    prepared=saa.prepare(root,selection)
    a=review(prepared)
    a['annotation_protocol_sha256']=A
    u=copy.deepcopy(a)
    u['annotation_protocol_sha256']=U
    ref=copy.deepcopy(a)
    ref['annotation_protocol_sha256']=REF
    ref=ui.finalise(prepared,ref,REF,'synthetic')
    hints={'schema':nav.SCHEMA,'policy':nav.POLICY,'prepared_sha256':q.digest(prepared),
           'annotation_protocol_sha256':A,'evidence_class':'synthetic',
           'model_fingerprint':'4'*64,'settings_sha256':'5'*64,
           'fully_model_blind_boundaries':False,'training_authorized':False,'tasks':[]}
    for t in ui.metadata(prepared,A,'synthetic')['tasks']:
        hints['tasks'].append({'id':t['id'],'family':t['family'],'wav_sha256':t['wav_sha256'],
             'status':'available' if t['id']=='sample-a' else 'unsupported-native-rate',
             'viewport':[0,3*R] if t['id']=='sample-a' else None})
    pin=q.digest(hints)
    a['navigation_hints_sha256']=pin
    plan={'schema':study.PLAN,'evidence_class':'synthetic','prepared_sha256':q.digest(prepared),
          'assisted_protocol_sha256':A,'unaided_protocol_sha256':U,'reference_protocol_sha256':REF,
          'navigation_hints_sha256':pin,'assisted_reviewer_sha256':'6'*64,
          'unaided_reviewer_sha256':'7'*64,'reference_independence_sha256':'8'*64,
          'reference_annotations_sha256':q.digest(ref),'design_evidence_sha256':'9'*64}
    def timed(doc,ms,assisted):
        return {'schema':study.RECEIPT,'clock':study.CLOCK,'review':doc,
                'tasks':[{'id':t['id'],'family':t['family'],'elapsed_ms':ms,
                          'starts':1,'hint_uses':int(assisted and t['id']=='sample-a')}
                         for t in doc['decisions']]}
    return prepared,plan,dict(plan_pin=q.digest(plan),hints=hints,reference=ref,
                              assisted=timed(a,1000,True),unaided=timed(u,2000,False))


def test_matched_effort_and_reference_boundaries(reference):
    prepared,plan,kwargs=fixture(*reference)
    kwargs['assisted']['review']['decisions'][0]['start']+=R//10
    result=study.compare(prepared,plan,**kwargs)
    overall=result['metrics']['overall']
    assert overall['paired_timed_tasks']==10
    assert overall['paired_timed_groups']==2
    assert overall['mean_group_weighted_unaided_minus_assisted_seconds']==1
    assert overall['arms']['assisted']['total_seconds_if_complete']==10
    assert overall['arms']['unaided']['total_seconds_if_complete']==20
    assert overall['jointly_annotated_reference_tasks']==5
    assert overall['arms']['assisted']['mean_absolute_start_ms_joint_subset']==20
    assert overall['arms']['unaided']['mean_absolute_start_ms_joint_subset']==0
    assert overall['arms']['assisted']['hint_used_tasks']==5
    assert not result['causal_effect_established']


def test_missing_times_and_reference_abstentions_not_silently_dropped(reference):
    prepared,plan,kwargs=fixture(*reference)
    kwargs['assisted']['tasks'][0].update(elapsed_ms=None,starts=0)
    row=kwargs['assisted']['review']['decisions'][0]
    kwargs['assisted']['review']['decisions'][0]={k:row[k] for k in ('id','family','wav_sha256')}
    kwargs['assisted']['review']['decisions'][0].update(status='excluded',reason='word-absent')
    result=study.compare(prepared,plan,**kwargs)['metrics']['overall']
    assert result['paired_timed_tasks']==9
    assert result['arms']['assisted']['missing_time_tasks']==1
    assert result['arms']['assisted']['total_seconds_if_complete'] is None
    assert result['reference_annotated_tasks']==5
    assert result['jointly_annotated_reference_tasks']==4
    assert result['arms']['assisted']['label_matches_on_all_annotated_references']==4
    assert result['arms']['unaided']['label_matches_on_all_annotated_references']==5


@pytest.mark.parametrize('mutation',[
    lambda k:k['assisted']['tasks'].pop(),
    lambda k:k['assisted']['tasks'][0].update(elapsed_ms=-1),
    lambda k:k['unaided']['tasks'][0].update(hint_uses=1),
    lambda k:k['assisted']['tasks'][5].update(hint_uses=1),
    lambda k:k['assisted']['review'].pop('navigation_hints_sha256'),
    lambda k:k['reference']['items'][0].update(reference='a'),
    lambda k:k.update(plan_pin='f'*64),
])
def test_study_rejects_changed_bindings_and_invalid_receipts(reference,mutation):
    prepared,plan,kwargs=fixture(*reference)
    mutation(kwargs)
    with pytest.raises(ValueError):
        study.compare(prepared,plan,**kwargs)


def test_group_and_protocol_declarations_are_distinct(reference):
    prepared,plan,kwargs=fixture(*reference)
    plan['unaided_reviewer_sha256']=plan['assisted_reviewer_sha256']
    with pytest.raises(ValueError,match='distinct reviewer'):
        study.validate_plan(prepared,plan,q.digest(plan))


def test_workbench_effort_opt_in(reference):
    prepared,_,_=fixture(*reference)
    assert '"measure_effort":true' in ui.page(prepared,A,'synthetic',measure_effort=True)
    assert '"measure_effort":true' not in ui.page(prepared,A,'synthetic')


@pytest.mark.parametrize('start,end,expected', [
    (24000,36000,(0,0,1)),
    (26400,36000,(100,0,0.8)),
    (36000,48000,(500,500,0)),
    (18000,42000,(250,250,0.5)),
])
def test_native_boundary_arithmetic(start,end,expected):
    assert study.boundaries({'start':start,'end':end},
                            {'start':24000,'end':36000},24000) == pytest.approx(expected)


def test_reference_label_denominator_and_common_boundary_subset(reference):
    prepared,plan,kwargs = fixture(*reference)
    decisions = kwargs['assisted']['review']['decisions']
    first = decisions[0]
    decisions[0] = {k:first[k] for k in ('id','family','wav_sha256')}
    decisions[0].update(status='excluded',reason='word-absent')
    decisions[1]['reference'] = 'a'
    decisions[2]['start'] += R//10
    overall = study.compare(prepared,plan,**kwargs)['metrics']['overall']
    assert overall['reference_annotated_tasks'] == 5
    assert overall['jointly_annotated_reference_tasks'] == 4
    assert overall['arms']['assisted']['label_matches_on_all_annotated_references'] == 3
    assert overall['arms']['unaided']['label_matches_on_all_annotated_references'] == 5
    assert overall['arms']['assisted']['mean_absolute_start_ms_joint_subset'] == 25
    assert overall['arms']['assisted']['mean_interval_iou_joint_subset'] == pytest.approx(0.9)
    assert overall['arms']['unaided']['mean_interval_iou_joint_subset'] == 1
