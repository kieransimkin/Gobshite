"""Synthetic local source-bound planner tests; no live recording or model inference."""
from datetime import datetime, timezone
import json

import pytest

from gobshite import radio_plan_builder as builder
from gobshite.geezer_media import file_hash
from gobshite.radio_transcription import load_plan
from test_radio_transcription import fixture
from test_radio_bootstrap import fake_capture, setup
from gobshite.radio_bootstrap import bootstrap
from gobshite.dataset import write_jsonl


def prepare(root):
    captures, original, plan = fixture(root)
    inventory = root/'permissions.json'
    config = {'schema':builder.SCHEMA, **{k:plan[k] for k in ('model','device','vad_mode')},
              'clips':[{k:r[k] for k in ('audio_sha256','receipt_sha256','bootstrap_sha256',
                                        'transcription_permission_evidence')} for r in plan['clips']],
              'capture_plans':[]}
    inventory.write_text(json.dumps(config),encoding='utf-8')
    heldout = root/'heldout.json'
    heldout.write_text(json.dumps({'schema':plan['schema'],'clips':[{'audio_sha256':'f'*64}]}))
    spool=root/'plans'; spool.mkdir()
    return captures,inventory,spool,heldout,config,plan


def test_incremental_spool_and_scheduler_identity(owned_tmp):
    root,inv,spool,heldout,_,original=prepare(owned_tmp)
    first=builder.build(root,inv,spool,heldout=[heldout],limit=1)
    assert first['planned']==1 and first['counts']['remaining_permissioned']==1
    from pathlib import Path
    assert first['plan_sha256']==file_hash(Path(first['plan']))
    cfg,rows=load_plan(Path(first['plan']),root)
    assert len(rows)==1 and rows[0][0]['audio_sha256']==original['clips'][0]['audio_sha256']
    assert first['model_fingerprint']==builder.model_fingerprint(cfg,builder.model_files(Path(cfg['model']['path'])))
    second=builder.build(root,inv,spool,heldout=[heldout],limit=1)
    assert second['planned']==1 and second['counts']['already_planned']==1
    assert second['plan_sha256']!=first['plan_sha256']
    third=builder.build(root,inv,spool,heldout=[heldout])
    assert third['status']=='no-new-permissioned-clips' and third['planned']==0
    assert len(list(spool.glob('plan-*.json')))==2
    assert not first['training_authorized']


def test_exclusion_and_no_permission_inference(owned_tmp):
    root,inv,spool,heldout,config,plan=prepare(owned_tmp)
    heldout.write_text(json.dumps({'schema':plan['schema'],'clips':[plan['clips'][0]]}))
    config['clips']=[]
    inv.write_text(json.dumps(config))
    result=builder.build(root,inv,spool,heldout=[heldout])
    assert result['planned']==0 and result['counts']=={'heldout':1,'unpermissioned':1}
    assert not list(spool.glob('plan-*.json'))


def test_existing_external_plan_excludes_audio(owned_tmp):
    root,inv,spool,heldout,_,_=prepare(owned_tmp)
    result=builder.build(root,inv,spool,heldout=[heldout],prior=[owned_tmp/'transcribe.json'])
    assert result['planned']==0 and result['counts']['already_planned']==2


def test_modified_permission_and_history_fail_closed(owned_tmp):
    root,inv,spool,heldout,config,_=prepare(owned_tmp)
    config['clips'][0]['receipt_sha256']='0'*64
    inv.write_text(json.dumps(config))
    with pytest.raises(ValueError,match='permission does not match'):
        builder.build(root,inv,spool,heldout=[heldout])
    assert not list(spool.glob('plan-*.json'))
    config['clips']=config['clips'][1:]
    inv.write_text(json.dumps(config))
    builder.build(root,inv,spool,heldout=[heldout])
    next(spool.glob('plan-*.json')).write_text('{}')
    with pytest.raises(ValueError,match='prior or held-out ASR plan|history changed'):
        builder.build(root,inv,spool,heldout=[heldout])


def test_bootstrap_scope_is_separately_authorized(owned_tmp):
    captures=owned_tmp/'radio'; plan=setup(owned_tmp)
    capture=fake_capture()
    def bound_capture(source,url,dest,**kwargs):
        receipt=capture(source,url,dest,**kwargs)
        receipt.update(stream_url=url,permission_evidence=kwargs['permission_evidence'])
        write_jsonl(dest/'receipt.jsonl',[receipt],overwrite=True)
        return receipt
    bootstrap(plan,captures,capture_fn=bound_capture,
              clock=lambda:datetime(2026,12,26,10,10,tzinfo=timezone.utc),sleep=lambda _:None)
    model=owned_tmp/'model'; model.mkdir()
    for name in ('model.bin','config.json','tokenizer.json'):
        (model/name).write_bytes(b'fixture')
    config={'schema':builder.SCHEMA,'device':'cpu','vad_mode':'speech','clips':[],
            'model':{'path':str(model),'model_id':'fixture','revision':'a'*40},
            'capture_plans':[{'path':str(plan),'sha256':file_hash(plan),
                              'transcription_permission_evidence':'Synthetic explicit permission for transcription and local retention.'}]}
    inv=owned_tmp/'permissions.json'; inv.write_text(json.dumps(config))
    heldout=owned_tmp/'heldout.json'; heldout.write_text(json.dumps({'schema':builder.PLAN_SCHEMA,'clips':[{'audio_sha256':'f'*64}]}))
    spool=owned_tmp/'plans'; spool.mkdir()
    result=builder.build(captures,inv,spool,heldout=[heldout])
    assert result['planned']==2
    from pathlib import Path
    obj,rows=load_plan(Path(result['plan']),captures)
    assert all('Capture-plan SHA-256 '+file_hash(plan) in permission for _,permission in rows)
    plan.write_text(plan.read_text()+' ')
    with pytest.raises(ValueError,match='plan changed'):
        builder.build(captures,inv,spool,heldout=[heldout])


def test_heldout_required_and_protected_spool(owned_tmp):
    root,inv,spool,heldout,_,_=prepare(owned_tmp)
    with pytest.raises(ValueError,match='held-out'):
        builder.build(root,inv,spool,heldout=[])
    with pytest.raises(ValueError,match='separate'):
        builder.build(root,inv,root,heldout=[heldout])
