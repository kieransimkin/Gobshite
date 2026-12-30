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


def test_direct_reviewer_agreement_separates_structural_exclusions(reference):
    prepared,plan,kwargs=fixture(*reference)
    # Both reviewers agree initially on every category, including native-rate
    # exclusions. The supported-only denominator is half the scheduled tasks.
    result=study.compare(prepared,plan,**kwargs)['metrics']['overall']['reviewer_agreement']
    assert result['all_tasks']['scheduled_tasks']==10
    assert result['all_tasks']['decision_category_matches']==10
    assert result['supported_only']['scheduled_tasks']==5
    assert result['supported_only']['decision_category_matches']==5
    row=kwargs['assisted']['review']['decisions'][0]
    row['reference']='b' if row['reference']=='a' else 'a'
    result=study.compare(prepared,plan,**kwargs)['metrics']['overall']['reviewer_agreement']
    assert result['supported_only']['jointly_annotated_tasks']==5
    assert result['supported_only']['label_matches_on_joint_annotations']==4
    assert result['supported_only']['decision_category_matches']==4
    assert result['supported_only']['status_matches']==5


def test_mixed_reviewer_agreement_counts():
    def ann(label):
        return {'status':'annotated','reference':label}
    def excluded(reason):
        return {'status':'excluded','reason':reason}
    keys=list(range(7))
    items={k:{'status':'annotation-required' if k<6 else 'unsupported-native-rate'} for k in keys}
    a=dict(enumerate([ann('a'),ann('b'),ann('other'),excluded('word-absent'),
                      excluded('unusable-audio'),ann('a'),excluded('unsupported-native-rate')]))
    u=dict(enumerate([ann('a'),ann('a'),ann('other'),excluded('word-absent'),
                      excluded('annotation-unavailable'),excluded('word-absent'),excluded('unsupported-native-rate')]))
    result=study.reviewer_agreement(keys,items,a,u)
    assert result['all_tasks']==dict(scheduled_tasks=7,status_matches=6,
        jointly_annotated_tasks=3,label_matches_on_joint_annotations=2,
        jointly_excluded_tasks=3,reason_matches_on_joint_exclusions=2,
        decision_category_matches=4)
    assert result['supported_only']==dict(scheduled_tasks=6,status_matches=5,
        jointly_annotated_tasks=3,label_matches_on_joint_annotations=2,
        jointly_excluded_tasks=2,reason_matches_on_joint_exclusions=1,
        decision_category_matches=3)
    assert result==study.reviewer_agreement(keys,items,u,a)


def test_workbench_stopwatch_handlers():
    import shutil
    import subprocess
    from pathlib import Path
    node=shutil.which('node')
    if not node:
        pytest.skip('Node.js 20+ unavailable for isolated workbench handlers')
    subprocess.run([node,'--test',str(Path(__file__).with_name('saa_effort_handlers.cjs'))],
                   check=True,timeout=30)
