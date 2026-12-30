"""Synthetic ledger integration, using the real reconciliation pipeline."""
import copy
import json

import pytest

from gobshite import synthesis_saa_coverage_ledger as ledger
from gobshite import synthesis_saa_coverage_plan as planner
from gobshite import synthesis_saa_osf_catalogue as cat
from gobshite import synthesis_saa_osf as osf
from gobshite import synthesis_qualification as q
from test_synthesis_saa_coverage_reconcile import inputs, reconcile, reference


def genesis(plan):
    return {'schema':ledger.GENESIS,'evidence_class':'synthetic',
            'baseline_evidence_sha256':'f'*64,
            'prior_identities':{k:[] for k in ledger.IDENTITIES},
            **{k:copy.deepcopy(plan[k]) for k in ledger.DIMENSIONS}}


def state(args, report=None):
    g=genesis(args[2])
    report=reconcile(args,[reference(args)]) if report is None else report
    return ledger.replay(g,[(report,q.digest(report))],genesis_pin=q.digest(g))


def test_replay_and_next_inherits_baselines(tmp_path):
    args=inputs(tmp_path)
    data=state(args)
    assert data['round_count']==1
    assert data['baselines']['regional_targets']['north']['have']==3
    assert data['baselines']['pronunciation_targets']['goat']['have']==1
    assert data['seen_identities']['source_group_sha256']==['a'*64,'b'*64]
    assert len(data['seen_identities']['pcm_sha256'])==2
    assert ledger.validate_ledger(data,q.digest(data))==data
    catalogues,reviewed,plan=args[:3]
    result,filtered,next_plan,report,choice=ledger.next_round(
        data,catalogues,reviewed,plan,ledger_pin=q.digest(data),template_pin=q.digest(plan))
    assert result['blocked_count']==3
    assert {r['id'] for r in filtered['items']}=={'candidate-3','candidate-4','candidate-5'}
    assert next_plan['regional_targets']==data['baselines']['regional_targets']
    assert report['selected_ids']==['candidate-3']
    assert choice['items'][0]['id']=='candidate-3'
    out=tmp_path/'next'
    assert ledger.build_next(data,catalogues,reviewed,plan,out,
        ledger_pin=q.digest(data),template_pin=q.digest(plan))==result
    assert json.loads((out/'plan.json').read_text())==next_plan


def test_repeated_round_and_pending_reference_rejected(tmp_path):
    args=inputs(tmp_path)
    g=genesis(args[2])
    report=reconcile(args,[reference(args)])
    pair=(report,q.digest(report))
    with pytest.raises(ValueError,match='Repeated collection round'):
        ledger.replay(g,[pair,pair],genesis_pin=q.digest(g))
    pending=reconcile(args)
    with pytest.raises(ValueError,match='Finish all retained'):
        state(args,pending)


def test_tampered_baseline_and_credit_rejected(tmp_path):
    args=inputs(tmp_path)
    data=state(args)
    data['baselines']['regional_targets']['north']['have']+=1
    with pytest.raises(ValueError,match='replayed history'):
        ledger.validate_ledger(data,q.digest(data))
    report=reconcile(args,[reference(args)])
    report['regional_coverage']['north']['realised_additions']+=1
    with pytest.raises(ValueError,match='baseline or credit'):
        state(args,report)


def test_cross_round_original_and_pcm_duplicates(tmp_path):
    args=inputs(tmp_path)
    first=reconcile(args,[reference(args)])
    g=genesis(args[2])
    data=state(args,first)
    for key in ledger.IDENTITIES:
        second=copy.deepcopy(first)
        second['plan_sha256']='1'*64
        second['acquisition_report_sha256']='2'*64
        # Change all identities except the identity under test; the
        # duplicate check must run before any count/baseline arithmetic.
        for i,row in enumerate(second['acquired_identities']):
            for k in ledger.IDENTITIES:
                if k!=key:
                    row[k]=str(i+7)*(24 if k=='audio_id' else 64)
        with pytest.raises(ValueError,match='Previously acquired or repeated identity: '+key):
            ledger.replay(g,[(first,q.digest(first)),(second,q.digest(second))],
                          genesis_pin=q.digest(g))


def test_preflight_detects_reencoded_storage_id_with_same_original_bytes(tmp_path):
    args=inputs(tmp_path)
    data=state(args)
    catalogues,reviewed,plan=args[:3]
    _,filtered,next_plan,_,choice=ledger.next_round(
        data,catalogues,reviewed,plan,ledger_pin=q.digest(data),template_pin=q.digest(plan))
    request=cat.selection(catalogues,choice,choice_pin=q.digest(choice))
    row=request['items'][0]
    resolved={'schema':osf.SCHEMA,'rights_acknowledgement':request['rights_acknowledgement'],
              'items':[dict(id=row['id'],source_group_sha256=row['source_group_sha256'],
                   audio=dict(format='flac',project='e2j5y',file_id=row['audio']['file_id'],
                              version=1,size=100,sha256=data['seen_identities']['source_audio_sha256'][0]),
                   transcription=None)]}
    check=ledger.preflight(data,catalogues,filtered,next_plan,resolved,
                           ledger_pin=q.digest(data),plan_pin=q.digest(next_plan),
                           resolved_pin=q.digest(resolved))
    assert check['within_budget'] and not check['ready']
    assert check['private_duplicates']==[{'id':row['id'],'identity':'source_audio_sha256'}]
    resolved['items'][0]['audio']['sha256']='0'*64
    assert ledger.preflight(data,catalogues,filtered,next_plan,resolved,
                           ledger_pin=q.digest(data),plan_pin=q.digest(next_plan),
                           resolved_pin=q.digest(resolved))['ready']


def test_empty_next_round_and_baseline_identity_overlap(tmp_path):
    args=inputs(tmp_path)
    data=state(args)
    catalogues,reviewed,plan=args[:3]
    reviewed=copy.deepcopy(reviewed)
    reviewed['items']=[r for r in reviewed['items'] if r['source_group_sha256'] in
                       data['seen_identities']['source_group_sha256']]
    plan={**plan,'review_sha256':q.digest(reviewed)}
    result,filtered,next_plan,report,choice=ledger.next_round(
        data,catalogues,reviewed,plan,ledger_pin=q.digest(data),template_pin=q.digest(plan))
    assert not filtered['items'] and result['selected_count']==0
    assert next_plan is report is choice is None
    g=genesis(args[2])
    g['prior_identities']['source_group_sha256']=['a'*64]
    first=reconcile(args,[reference(args)])
    with pytest.raises(ValueError,match='Previously acquired'):
        ledger.replay(g,[(first,q.digest(first))],genesis_pin=q.digest(g))
