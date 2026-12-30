"""Paired review and adjudication contracts, using synthetic WAV fixtures."""
import copy
import pytest

from gobshite import synthesis_saa_agreement as paired
from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_qualification as q
from test_synthesis_saa_annotator import review
from test_synthesis_saa_reference import reference, ANNOTATION, R

LEFT='1'*64
RIGHT='2'*64
THIRD='3'*64
INDEPENDENCE='4'*64
EVIDENCE='5'*64


def comparison(prepared,a,b):
    return paired.compare(prepared,a,b,protocol_pin=ANNOTATION,
                          evidence_class='synthetic',left_reviewer=LEFT,
                          right_reviewer=RIGHT,independence_evidence=INDEPENDENCE)


def test_exact_agreement_preserves_exclusions_and_degenerate_kappa(reference):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    a=review(prepared)
    report=comparison(prepared,a,copy.deepcopy(a))
    overall=report['metrics']['overall']
    assert overall['scheduled_tasks']==10
    assert overall['source_groups']==2
    assert overall['paired_annotation_source_groups']==1
    assert overall['exact_decision_fraction']==1
    assert overall['same_exclusions']==5
    assert overall['reference_agreement']['n']==5
    assert overall['reference_agreement']['observed_agreement']==1
    assert overall['reference_agreement']['cohen_kappa'] is None
    assert overall['boundary_agreement']['median_interval_iou']==1
    assert not report['adjudication_required']
    assert not report['independence_verified']
    result=paired.resolve(prepared,a,a,report,report_pin=q.digest(report))
    ready,excluded=saa.annotations(prepared,result)
    assert len(ready)==5 and sum(excluded.values())==5


def test_label_timing_and_exclusion_disagreements_separate(reference):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    a=review(prepared)
    b=copy.deepcopy(a)
    a['decisions'][0]['reference']='a'
    b['decisions'][0].update(reference='b',start=R+R//10)
    b['decisions'][5]['reason']='annotation-unavailable'
    report=comparison(prepared,a,b)
    overall=report['metrics']['overall']
    assert overall['exact_decisions']==8
    assert overall['disagreement_counts']=={'reference':1,'boundaries':1,'exclusion-reason':1}
    assert overall['reference_agreement']['observed_agreement']==.8
    assert overall['boundary_agreement']['mean_absolute_start_ms']==20
    assert overall['boundary_agreement']['mean_absolute_end_ms']==0
    assert overall['boundary_agreement']['exact_boundaries']==4
    assert len(report['private_disputes'])==2
    assert report['metrics']['saa-brother']['exact_decisions']==0
    assert report['metrics']['saa-brother']['reference_agreement']['counts']['a']['b']==1
    assert 'source_group_sha256' not in str(report)


def test_status_disagreement_not_a_negative_pronunciation_label(reference):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    a=review(prepared)
    b=copy.deepcopy(a)
    row=b['decisions'][0]
    b['decisions'][0]={k:row[k] for k in ('id','family','wav_sha256')}
    b['decisions'][0].update(status='excluded',reason='word-absent')
    report=comparison(prepared,a,b)['metrics']['overall']
    assert report['status_agreement']['counts']['annotated']['excluded']==1
    assert report['reference_agreement']['n']==4
    assert report['boundary_agreement']['paired_annotations']==4


def test_explicit_third_decision_and_provenance(reference):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    a=review(prepared)
    b=copy.deepcopy(a)
    b['decisions'][0]['reference']='b'
    report=comparison(prepared,a,b)
    pin=q.digest(report)
    with pytest.raises(ValueError,match='third review'):
        paired.resolve(prepared,a,b,report,report_pin=pin)
    third={**a,'decisions':[dict(a['decisions'][0],reference='other')]}
    kwargs=dict(report_pin=pin,adjudication=third,adjudicator=THIRD,
                adjudication_evidence=EVIDENCE)
    result=paired.resolve(prepared,a,b,report,**kwargs)
    assert result['items'][0]['reference']=='other'
    assert result==paired.resolve(prepared,a,b,report,**kwargs)
    changed=paired.resolve(prepared,a,b,report,**{**kwargs,'adjudication_evidence':'6'*64})
    assert changed['items'][0]['annotation_sha256']!=result['items'][0]['annotation_sha256']
    assert changed['items'][1]['annotation_sha256']==result['items'][1]['annotation_sha256']
    for bad in ({**third,'decisions':[]},a):
        with pytest.raises(ValueError,match='exactly the disputed'):
            paired.resolve(prepared,a,b,report,**{**kwargs,'adjudication':bad})
    with pytest.raises(ValueError,match='distinct reviewer'):
        paired.resolve(prepared,a,b,report,**{**kwargs,'adjudicator':LEFT})
    with pytest.raises(ValueError,match='digest'):
        paired.resolve(prepared,a,b,report,**{**kwargs,'report_pin':'f'*64})


def test_combined_adjudication_cannot_overlap_agreed_word(reference):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    a=review(prepared)
    b=copy.deepcopy(a)
    b['decisions'][0]['reference']='b'
    report=comparison(prepared,a,b)
    third={**a,'decisions':[dict(a['decisions'][0],start=a['decisions'][1]['start'],
                                end=a['decisions'][1]['end'])]}
    with pytest.raises(ValueError,match='Overlapping'):
        paired.resolve(prepared,a,b,report,report_pin=q.digest(report),
                       adjudication=third,adjudicator=THIRD,adjudication_evidence=EVIDENCE)


def test_agreement_statistics_known_values():
    assert paired.agreement(paired.matrix(('a','b')))['cohen_kappa'] is None
    result=paired.agreement({'a':{'a':3,'b':1},'b':{'a':1,'b':3}})
    assert result['n']==8
    assert result['observed_agreement']==.75
    assert result['cohen_kappa']==.5
    assert paired.timing([])['median_interval_iou'] is None
