import json
from contextlib import closing
from types import SimpleNamespace

import pytest

from gobshite import preference_control as pc
from gobshite.dataset import write_jsonl
from gobshite.training_control import TrainingController, digest
from gobshite.cli import build_parser
from gobshite.training_cli import run
from test_training_control import controller


def test_policy_migrates_and_updates_live(owned_tmp):
    svc, ctl = controller(owned_tmp)
    old = {k:v for k,v in ctl.settings().items() if not k.startswith('dpo_')}
    with closing(svc.connect()) as db, db:
        db.execute('UPDATE training_policy SET record=? WHERE id=1', (json.dumps(old),))
    new = TrainingController(svc)
    assert new.settings()['dpo_enabled'] is False
    assert new.settings()['rank'] == old['rank']
    assert new.configure({'dpo_enabled':True, 'dpo_beta':.2})['dpo_beta'] == .2
    with pytest.raises(ValueError):
        new.configure({'dpo_min_eval_pairs':0})


def test_preference_identity_and_revocation(owned_tmp):
    a = {'source_id':'a', 'provenance':{'preference_id':1, 'chosen_revision':4}}
    b = {'source_id':'b', 'provenance':{'preference_id':2, 'chosen_revision':5}}
    write_jsonl(owned_tmp/'preferences.jsonl', [{**a, 'source_cluster':'a'}])
    assert pc.preference_subset(owned_tmp, ([], [a,b], 0))
    assert not pc.preference_subset(owned_tmp, ([], [b], 1))
    changed = {**a, 'provenance':{'preference_id':1, 'chosen_revision':7}}
    assert not pc.preference_subset(owned_tmp, ([], [changed,b], 0))
    assert pc.active_preferences(([],[a],0)) != pc.active_preferences(([],[a,b],0))


def test_plan_pins_joint_split_and_parent(owned_tmp, monkeypatch):
    svc, ctl = controller(owned_tmp)
    cfg = ctl.configure({'dpo_enabled':True, 'revision':'a'*40,
                         'dpo_min_train_pairs':1, 'dpo_min_eval_pairs':1})
    p = {'model':cfg['model'], 'revision':cfg['revision'], 'device':cfg['device'],
         'qlora':cfg['qlora'], 'rank':cfg['rank'], 'seed':cfg['seed'],
         'max_length':cfg['max_length'], 'train':'parent/train.jsonl',
         'eval':'parent/eval.jsonl', 'output_dir':'parent/run'}
    (owned_tmp/'parent/run').mkdir(parents=True)
    (owned_tmp/'parent/run/run.json').write_text('{}', encoding='utf-8')
    train, evaluation = [{'source_id':'a'}], [{'source_id':'b'}]
    write_jsonl(owned_tmp/p['train'], train)
    write_jsonl(owned_tmp/p['eval'], evaluation)
    row = {'id':'parent', 'corpus':'corpus', 'journal':cfg['journal'],
           'params':json.dumps(p), 'job_id':'job'}
    monkeypatch.setattr(ctl.preference, 'serving_trial', lambda:row)
    monkeypatch.setattr(ctl.qualification, '_current', lambda:{})
    monkeypatch.setattr(ctl.qualification, '_reference', lambda candidate,current:{'trial':'parent'})
    monkeypatch.setattr(ctl.qualification, '_verify_trial', lambda parent:(p,{}))
    monkeypatch.setattr(svc, 'get', lambda ident:{'status':'succeeded'})
    monkeypatch.setattr(pc, 'snapshot_data', lambda *a,**k:(
        {'train':train,'eval':evaluation}, {'counts':{'dpo-train':1,'dpo-eval':1}}))
    snap = ([],[{'id':1}],0)
    plan, reason = ctl.preference.plan(cfg,snap,'corpus')
    assert reason == 'ready'
    op, payload = pc.job_request(plan['record'])
    assert op == 'train-dpo'
    assert payload['sft_run'] == 'parent/run'
    assert payload['parent_report_sha256'] == pc.sha(owned_tmp/'parent/run/run.json')
    assert ctl.preference.plan(cfg,snap,'corpus')[0]['id'] == plan['id']
    assert ctl.preference.plan(cfg,([], [{'id':2}],0),'corpus')[0]['id'] != plan['id']
    assert ctl.preference.plan(cfg,snap,'different-corpus')[0] is None
    evaluation.append({'source_id':'changed'})
    assert ctl.preference.plan(cfg,snap,'corpus')[1] == 'joint-split-changed'


def test_managed_dpo_ready_receipt_reconciles(owned_tmp):
    svc, ctl = controller(owned_tmp)
    params = {'dpo':{'dataset_dir':'data','sft_run':'parent','output_dir':'run'}}
    with closing(svc.connect()) as db, db:
        db.execute('INSERT INTO training_trials VALUES (?,?,?,?,?,?,?,?,?,?)',
                   ('trial','cohort','corpus','review.sqlite',5e-6,json.dumps(params),'ready','{}',None,0))
    svc.enqueue('train-dpo',params['dpo'],'continuous-dpo:trial')
    new = TrainingController(svc)
    with closing(svc.connect()) as db:
        row = db.execute('SELECT * FROM training_trials WHERE id=?', ('trial',)).fetchone()
    assert row['state'] == 'submitted'
    assert row['job_id'] is not None


def test_cli_live_dpo_patch(capsys):
    class Client:
        def training_settings(self, patch):
            assert patch == {'dpo_enabled':True, 'dpo_beta':.2}
            return patch
    args = build_parser().parse_args(['training','configure','--dpo-enabled','--dpo-beta','.2'])
    assert run(args,client=Client()) == 0
    assert json.loads(capsys.readouterr().out)['dpo_enabled']
