"""Synthetic planning inputs, not actual regional coverage or recordings."""
import copy

import pytest

from gobshite import synthesis_saa_coverage_plan as planner
from gobshite import synthesis_saa_osf_catalogue as cat
from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_qualification as q


def fixture():
    ids = [str(i)*24 for i in range(1,7)]
    catalogue = {'schema':cat.SCHEMA,'project':'e2j5y',
                 'training_authorized':False,'rights_verified':False,
                 'traversal_complete':True,'candidate_count':len(ids),
                 'candidates':[dict(project='e2j5y',format='flac',file_id=i,name=i+'.flac')
                               for i in ids]}
    rows = []
    for i, (region, families, quality, group) in enumerate([
            ('north', ['goat'], 95, 'a'),
            ('south', ['saa-ask'], 70, 'b'),
            ('south', ['saa-ask'], 80, 'b'),
            ('north', ['saa-ask'], 100, 'c'),
            (None, [], None, 'd'),
            ('south', ['goat'], 100, 'e')]):
        rows.append(dict(id=f'candidate-{i}',source_group_sha256=group*64,
            group_evidence_sha256='f'*64,audio_id=ids[i],transcription_id=None,
            region=region,region_evidence_sha256='f'*64 if region else None,
            families=families,pronunciation_evidence_sha256='f'*64 if families else None,
            quality_score=quality,quality_evidence_sha256='f'*64 if quality is not None else None,
            estimated_bytes=100,size_evidence_sha256='f'*64,
            rights_status='withheld' if i==5 else 'research-reviewed',rights_evidence_sha256='f'*64))
    reviewed = dict(schema=planner.REVIEW,catalogue_sha256s=[q.digest(catalogue)],items=rows)
    plan = dict(schema=planner.PLAN,review_sha256=q.digest(reviewed),
                catalogue_sha256s=[q.digest(catalogue)],accept_partial_catalogues=False,
                rights_acknowledgement='Synthetic research fixture; no permission to train.',
                max_recordings=3,max_estimated_bytes=300,minimum_quality_score=60,
                seed_sha256='0'*64,
                regional_targets={'north':{'have':2,'target':2},'south':{'have':0,'target':2}},
                pronunciation_targets={'goat':{'have':0,'target':1},'saa-ask':{'have':0,'target':2}})
    return [catalogue],reviewed,plan


def select(catalogues, reviewed, plan):
    plan['review_sha256']=q.digest(reviewed)
    return planner.plan_selection(catalogues,reviewed,plan,plan_pin=q.digest(plan))


def test_deficits_quality_rights_and_group_gates(tmp_path):
    catalogues,reviewed,plan=fixture()
    report,choice=select(catalogues,reviewed,plan)
    assert report['selected_ids']==['candidate-0','candidate-2','candidate-3']
    assert report['regional_coverage']['south']['remaining_deficit']==1
    assert report['pronunciation_coverage']['saa-ask']['remaining_deficit']==0
    assert report['status_counts']=={'selected':3,'group-already-selected':1,
                                    'quality-gate':1,'research-rights-not-reviewed':1}
    assert report['estimated_selected_bytes']==300
    assert not report['coverage_verified'] and not report['training_authorized']
    assert len(cat.selection(catalogues,choice,choice_pin=q.digest(choice))['items'])==3
    out=tmp_path/'plan'
    assert planner.build(catalogues,reviewed,plan,out,plan_pin=q.digest(plan))==report
    assert (out/'proposed-choice.json').is_file()
    with pytest.raises(ValueError,match='new private'):
        planner.build(catalogues,reviewed,plan,out,plan_pin=q.digest(plan))


def test_order_independent_choice_and_unknowns():
    catalogues,reviewed,plan=fixture()
    first,_=select(catalogues,reviewed,plan)
    reviewed['items'].reverse()
    second,_=select(catalogues,reviewed,plan)
    assert first['selected_ids']==second['selected_ids']
    plan.update(minimum_quality_score=None,max_recordings=5,max_estimated_bytes=saa.MAX_AUDIO+300)
    row=next(r for r in reviewed['items'] if r['id']=='candidate-4')
    row.update(estimated_bytes=None,size_evidence_sha256=None)
    report,_=select(catalogues,reviewed,plan)
    assert report['unknown_size_selected_count']==1
    assert report['unknown_quality_selected_count']==1
    assert report['estimated_selected_bytes']==saa.MAX_AUDIO+300


def test_budget_and_empty_selection():
    catalogues,reviewed,plan=fixture()
    plan['max_estimated_bytes']=99
    report,choice=select(catalogues,reviewed,plan)
    assert report['selected_count']==0 and choice is None
    assert report['status_counts']['estimated-byte-budget']==4


@pytest.mark.parametrize('mutation', [
    lambda r:r.update(region_evidence_sha256=None),
    lambda r:r.update(quality_score=True),
    lambda r:r.update(rights_evidence_sha256=None),
    lambda r:r.update(audio_id='0'*24),
    lambda r:r.update(families=['unknown-family']),
])
def test_invalid_review_evidence_rejected(mutation):
    catalogues,reviewed,plan=fixture()
    mutation(reviewed['items'][0])
    with pytest.raises(ValueError):
        select(catalogues,reviewed,plan)


def test_changed_plan_pin_rejected():
    catalogues,reviewed,plan=fixture()
    pin=q.digest(plan)
    plan['max_recordings']=1
    with pytest.raises(ValueError,match='frozen'):
        planner.plan_selection(catalogues,reviewed,plan,plan_pin=pin)


def test_resolved_byte_check_rejects_over_budget_and_mismatched_selection():
    from gobshite import synthesis_saa_osf as osf
    catalogues, reviewed, plan = fixture()
    report, choice = select(catalogues, reviewed, plan)
    request = cat.selection(catalogues, choice, choice_pin=q.digest(choice))
    resolved = dict(schema=osf.SCHEMA, rights_acknowledgement=request['rights_acknowledgement'],
                    items=[])
    for row in request['items']:
        audio = row['audio']
        resolved['items'].append(dict(id=row['id'], source_group_sha256=row['source_group_sha256'],
            audio=dict(format=audio['format'], file_id=audio['file_id'], project='e2j5y',
                       version=1, size=101, sha256='f'*64), transcription=None))
    check = planner.verify_resolved(catalogues, reviewed, plan, resolved,
                                    plan_pin=q.digest(plan), resolved_pin=q.digest(resolved))
    assert not check['within_budget'] and check['resolved_declared_bytes']==303
    for row in resolved['items']:
        row['audio']['size']=100
    assert planner.verify_resolved(catalogues, reviewed, plan, resolved,
                                    plan_pin=q.digest(plan), resolved_pin=q.digest(resolved))['within_budget']
    resolved['items'].reverse()
    with pytest.raises(ValueError,match='differs from proposed'):
        planner.verify_resolved(catalogues, reviewed, plan, resolved,
                                plan_pin=q.digest(plan), resolved_pin=q.digest(resolved))
