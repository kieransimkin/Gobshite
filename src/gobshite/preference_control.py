"""Managed DPO jobs share the ordinary durable training trial journal."""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import time

from .dataset import read_jsonl
from .daemon_ops import workspace_path
from .review import snapshot_data
from .training_control import digest, sha


def is_dpo(params):
    return 'dpo' in params


def job_request(params):
    if is_dpo(params):
        return 'train-dpo', params['dpo']
    return 'train', params


def active_preferences(snapshot):
    return digest(snapshot[1])


def preference_subset(export, snapshot):
    # Export adds a source-cluster annotation and deduplicates comparisons.
    # Every previously used preference must retain its exact review revisions.
    current = {digest(r) for r in snapshot[1]}
    return all(digest({k: v for k, v in r.items() if k != 'source_cluster'}) in current
               for r in read_jsonl(export / 'preferences.jsonl'))


class PreferenceController:
    def __init__(self, controller):
        self.c, self.s = controller, controller.s

    def _path(self, name):
        return workspace_path(self.s.root, name)

    def serving_trial(self):
        current = self.c.qualification._current()
        if not current['adapter']:
            return None
        target = Path(current['adapter']).resolve()
        with closing(self.s.connect()) as db:
            rows = db.execute("SELECT * FROM training_trials WHERE state='submitted'").fetchall()
        for row in rows:
            params = json.loads(row['params'])
            if target in (self._path(params['output_dir']).resolve(),
                          self._path(params['output_dir'] + '/adapter').resolve()):
                return row
        return None

    def protect_serving(self, corpus):
        row = self.serving_trial()
        return bool(row is not None and row['corpus'] == corpus and is_dpo(json.loads(row['params'])))

    def plan(self, cfg, snapshot, corpus):
        if not cfg['dpo_enabled']:
            return None, 'disabled'
        serving = self.serving_trial()
        if serving is None:
            return None, 'awaiting-managed-serving-adapter'
        if serving['corpus'] != corpus or serving['journal'] != cfg['journal']:
            return None, 'awaiting-current-sft-corpus'
        current = self.c.qualification._current()
        reference = self.c.qualification._reference(cfg, current)
        if not reference or reference['trial'] != serving['id']:
            return None, 'incompatible-or-stale-serving-adapter'
        serving_params = json.loads(serving['params'])
        parent = (self.c.qualification._trial(serving_params['dpo_parent_trial'])
                  if is_dpo(serving_params) else serving)
        params, _ = self.c.qualification._verify_trial(parent)
        if is_dpo(params) or parent['corpus'] != corpus or parent['journal'] != cfg['journal']:
            return None, 'invalid-sft-parent'
        if (not parent['job_id'] or self.s.get(parent['job_id'])['status'] != 'succeeded'):
            return None, 'awaiting-completed-sft-parent'
        if any(params[k] != cfg[k] for k in ('model','revision','device','qlora','rank','seed','max_length')):
            return None, 'incompatible-sft-recipe'
        exports, manifest = snapshot_data(snapshot, seed=cfg['seed'], eval_fraction=cfg['eval_fraction'])
        for split in ('train', 'eval'):
            if digest(exports[split]) != digest(read_jsonl(self._path(params[split]))):
                return None, 'joint-split-changed'
        counts = manifest['counts']
        if (counts['dpo-train'] < cfg['dpo_min_train_pairs'] or
                counts['dpo-eval'] < cfg['dpo_min_eval_pairs']):
            return None, 'awaiting-reviewed-preference-pairs'
        parent_hash = sha(self._path(params['output_dir'] + '/run.json'))
        preferences = active_preferences(snapshot)
        tuning = {'device': cfg['device'], 'max_length': cfg['max_length'], 'seed': cfg['seed'],
                  'epochs': cfg['dpo_epochs'], 'beta': cfg['dpo_beta'],
                  'learning_rate': cfg['dpo_learning_rate'],
                  'gradient_accumulation': cfg['dpo_gradient_accumulation'], 'max_steps': -1,
                  'parent_report_sha256': parent_hash}
        cohort = digest(['dpo-v1', parent['id'], corpus, preferences, tuning])
        ident = digest([cohort, cfg['dpo_learning_rate']])
        base = 'continuous-training/' + ident
        job = {**tuning, 'dataset_dir': base + '/dataset', 'sft_run': params['output_dir'],
               'output_dir': base + '/run'}
        record = {'train': base + '/dataset/train.jsonl', 'eval': base + '/dataset/eval.jsonl',
                  'output_dir': job['output_dir'], 'model': cfg['model'], 'revision': cfg['revision'],
                  'device': cfg['device'], 'qlora': cfg['qlora'], 'rank': cfg['rank'],
                  'dpo': job, 'dpo_parent_trial': parent['id'], 'preference_digest': preferences,
                  'preference_counts': {k: counts[k] for k in ('dpo-train', 'dpo-eval')}}
        return {'id': ident, 'cohort': cohort, 'base': base, 'record': record}, 'ready'

    def tick(self, cfg, snapshot, corpus):
        plan, reason = self.plan(cfg, snapshot, corpus)
        if plan is None:
            return {'status': 'dpo-' + reason}
        with closing(self.s.connect()) as db:
            row = db.execute('SELECT * FROM training_trials WHERE id=?', (plan['id'],)).fetchone()
            latest = db.execute("SELECT max(created) FROM training_trials WHERE json_type(params,'$.dpo') IS NOT NULL").fetchone()[0]
        if row is not None:
            if row['state'] == 'ready':
                return self.c._submit(row)
            if row['job_id'] and self.s.get(row['job_id'])['status'] == 'succeeded':
                return self.c.qualification.tick(row['id'])
            return {'status': 'dpo-trial-' + (self.s.get(row['job_id'])['status'] if row['job_id'] else row['state']),
                    'trial_id': row['id']}
        if latest is not None and time.time() < latest + cfg['dpo_interval_seconds']:
            return {'status': 'dpo-cadence', 'next_after': latest + cfg['dpo_interval_seconds']}
        return self.c._reserve(snapshot, cfg, corpus, plan['cohort'], cfg['dpo_learning_rate'],
                               plan['id'], plan['base'], plan['record'])

    def verify_job(self, row, cfg, snapshot, corpus):
        plan, _ = self.plan(cfg, snapshot, corpus)
        if plan is None or plan['id'] != row['id'] or plan['record'] != json.loads(row['params']):
            raise PermissionError('DPO policy, parent, or reviewed preferences changed before launch')
        from .dpo import load_review_export
        record = plan['record']
        export = self._path(record['dpo']['dataset_dir'])
        hashes = json.loads(row['hashes'])
        for name in ('train','eval','dpo-train','dpo-eval','preferences'):
            if sha(export / (name + '.jsonl')) != hashes[name]:
                raise ValueError('Managed DPO export hash mismatch')
        load_review_export(export)
