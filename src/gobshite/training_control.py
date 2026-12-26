"""Opt-in local SFT controller: reviewed snapshots, durable trials, no auto-promotion."""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import re
import threading
import time

from .daemon_ops import workspace_path, cli_args
from .review import _snapshot, export_snapshot
from .dataset import prepare

DEFAULTS = {
    'intake_enabled': False,
    'enabled': False, 'journal': 'runs/review.sqlite', 'model': 'google/flan-t5-small',
    'revision': None, 'device': 'cpu', 'qlora': False, 'min_examples': 50,
    'interval_seconds': 21600, 'learning_rates': [1e-4, 5e-5, 2e-4],
    'rank': 16, 'epochs': 2, 'max_length': 1024, 'gradient_accumulation': 16,
    'seed': 42, 'eval_fraction': .2, 'min_free_mib': 4096,
    'incremental_enabled': False, 'incremental_min_new': 5,
    'incremental_interval_seconds': 900, 'incremental_replay_examples': 64,
    'incremental_learning_rate': 2e-5, 'incremental_epochs': 1,
    'dpo_enabled': False, 'dpo_min_train_pairs': 8, 'dpo_min_eval_pairs': 2,
    'dpo_interval_seconds': 1800, 'dpo_learning_rate': 5e-6, 'dpo_beta': .1,
    'dpo_epochs': 1, 'dpo_gradient_accumulation': 8,
}


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode('utf-8')).hexdigest()


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def validate_config(root, value):
    if not isinstance(value, dict) or set(value) != set(DEFAULTS):
        raise ValueError('Unexpected training settings')
    for key in ('enabled', 'qlora', 'incremental_enabled', 'dpo_enabled', 'intake_enabled'):
        if type(value[key]) is not bool:
            raise ValueError('Expected boolean training policy')
    for key, lo, hi in (
        ('min_examples', 2, 1000000), ('interval_seconds', 900, 604800),
        ('rank', 1, 128), ('max_length', 128, 8192), ('gradient_accumulation', 1, 256),
        ('seed', 0, 2**32-1), ('min_free_mib', 1024, 1000000),
        ('incremental_min_new', 1, 1000000), ('incremental_interval_seconds', 300, 604800),
        ('incremental_replay_examples', 1, 100000),
        ('dpo_min_train_pairs', 1, 1000000), ('dpo_min_eval_pairs', 1, 1000000),
        ('dpo_interval_seconds', 300, 604800), ('dpo_epochs', 1, 10),
        ('dpo_gradient_accumulation', 1, 256),
    ):
        if type(value[key]) is not int or not lo <= value[key] <= hi:
            raise ValueError('Invalid training parameter: ' + key)
    for key, lo, hi in [('epochs', .1, 10), ('eval_fraction', .1, .4),
                        ('incremental_learning_rate', 1e-7, 1e-2), ('incremental_epochs', .1, 10),
                        ('dpo_learning_rate', 1e-8, 1e-2), ('dpo_beta', .001, 10)]:
        x = value[key]
        if type(x) not in (int, float) or not math.isfinite(x) or not lo <= x <= hi:
            raise ValueError('Invalid training parameter: ' + key)
    rates = value['learning_rates']
    if not isinstance(rates, list) or not 1 <= len(rates) <= 5 or any(
            type(x) not in (int, float) or not math.isfinite(x) or not 1e-7 <= x <= 1e-2
            for x in rates) or len(set(rates)) != len(rates):
        raise ValueError('Choose one to five distinct bounded learning rates')
    if value['device'] not in ('cpu', 'cuda') or (value['device'] == 'cpu' and value['qlora']):
        raise ValueError('Choose CPU LoRA or explicit CUDA')
    if not isinstance(value['model'], str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*', value['model']):
        raise ValueError('Choose an explicit pinned Hub model ID')
    if workspace_path(root, value['model']).exists():
        raise ValueError('Managed training requires an immutable cached Hub model, not a local override')
    revision = value['revision']
    if revision is not None and (not isinstance(revision, str) or not re.fullmatch('[0-9a-f]{40}', revision)):
        raise ValueError('Use an exact model commit SHA')
    if value['enabled'] and revision is None:
        raise ValueError('Pin the base model commit before enabling training')
    journal = workspace_path(root, value['journal'])
    if (value['enabled'] or value['intake_enabled']) and not journal.is_file():
        raise ValueError('Choose an existing reviewed training journal')
    from .models import model_policy
    model_policy(value['model'], value['qlora'])
    return dict(value)


def approved_snapshot(path):
    snap = _snapshot(path)
    approved = [item['decision'] for item in snap[0] if item['status'] == 'approved']
    return snap, approved, digest(approved)


def recipe(cfg):
    return {k: cfg[k] for k in ('model', 'revision', 'device', 'qlora', 'rank', 'epochs',
                                'max_length', 'gradient_accumulation', 'seed', 'eval_fraction')}


class TrainingController:
    def __init__(self, service):
        self.s = service
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.wake = threading.Event()
        self.thread = None
        self.last = {'status': 'not-started'}
        with closing(self.s.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS training_policy (id INTEGER PRIMARY KEY CHECK(id=1), record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS training_trials (
                    id TEXT PRIMARY KEY, cohort TEXT NOT NULL, corpus TEXT NOT NULL,
                    journal TEXT NOT NULL, rate REAL NOT NULL, params TEXT NOT NULL,
                    state TEXT NOT NULL, hashes TEXT, job_id TEXT, created REAL NOT NULL);
            """)
            db.execute('INSERT OR IGNORE INTO training_policy VALUES (1,?)', (json.dumps(DEFAULTS),))
            previous = json.loads(db.execute('SELECT record FROM training_policy WHERE id=1').fetchone()[0])
            db.execute('UPDATE training_policy SET record=? WHERE id=1', (json.dumps({**DEFAULTS, **previous}),))
            # Never replay a partially written export after an interrupted controller.
            db.execute("UPDATE training_trials SET state='interrupted-export' WHERE state='preparing'")
            self._reconcile(db)
        from .training_qualification import Qualification
        self.qualification = Qualification(self)
        from .preference_control import PreferenceController
        self.preference = PreferenceController(self)
        from .training_intake import TrainingIntake
        self.intake = TrainingIntake(self.s.geezers) if hasattr(self.s,'geezers') else None

    @staticmethod
    def _reconcile(db):
        # A process may die after enqueue committed but before storing its receipt.
        db.execute("""UPDATE training_trials SET state='submitted',
            job_id=(SELECT j.id FROM jobs j WHERE j.idem IN ('continuous-sft:' || training_trials.id, 'continuous-dpo:' || training_trials.id))
            WHERE state='ready' AND EXISTS
            (SELECT 1 FROM jobs j WHERE j.idem IN ('continuous-sft:' || training_trials.id, 'continuous-dpo:' || training_trials.id))""")

    def settings(self):
        with closing(self.s.connect()) as db:
            return json.loads(db.execute('SELECT record FROM training_policy WHERE id=1').fetchone()[0])

    def configure(self, patch):
        if not isinstance(patch, dict) or not patch or set(patch) - set(DEFAULTS):
            raise ValueError('Expected a nonempty training settings patch')
        with self.lock, closing(self.s.connect()) as db, db:
            previous = json.loads(db.execute('SELECT record FROM training_policy WHERE id=1').fetchone()[0])
            config = validate_config(self.s.root, {**previous, **patch})
            db.execute('UPDATE training_policy SET record=? WHERE id=1', (json.dumps(config),))
        self.wake.set()
        return config

    def start(self):
        self.thread = threading.Thread(target=self._loop, name='gobshite-training-controller', daemon=False)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.wake.set()

    def close(self):
        self.stop()
        if self.thread is not None:
            self.thread.join()

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                self.last = self.tick()
            except Exception as exc:
                self.last = {'status': 'blocked', 'reason': type(exc).__name__}
            self.wake.wait(60)
            self.wake.clear()

    def _idle(self):
        return (not self.stop_event.is_set() and not self.s.stopping and
                not any(self.s.health()['jobs'].get(x, 0) for x in ('queued', 'running')))

    def _submit(self, row):
        with self.s.changed:
            if not self._idle():
                return {'status': 'busy'}
            params = json.loads(row['params'])
            from .preference_control import job_request
            operation, payload = job_request(params)
            prefix = 'continuous-dpo:' if operation == 'train-dpo' else 'continuous-sft:'
            job = self.s.enqueue(operation, payload, prefix + row['id'])
            with closing(self.s.connect()) as db, db:
                db.execute("UPDATE training_trials SET state='submitted',job_id=? WHERE id=?",
                           (job['id'], row['id']))
            return {'status': 'submitted', 'job_id': job['id'], 'trial_id': row['id']}

    def snapshot(self, path):
        snap, approved, corpus = approved_snapshot(path)
        if self.intake is not None:
            from .training_intake import filter_snapshot
            snap = filter_snapshot(self.intake.registry,snap)
            approved = [i['decision'] for i in snap[0] if i['status']=='approved']
            corpus = digest(approved)
        return snap, approved, corpus

    def tick(self):
        import shutil
        with self.lock:
            cfg = self.settings()
            if cfg['intake_enabled'] and self.intake is not None:
                validate_config(self.s.root,cfg)
                self.intake.transfer(workspace_path(self.s.root,cfg['journal']))
            if not cfg['enabled']:
                return {'status': 'disabled'}
            validate_config(self.s.root, cfg)
            if not self._idle():
                return {'status': 'busy'}
            if shutil.disk_usage(self.s.root).free < cfg['min_free_mib'] * 2**20:
                return {'status': 'low-disk-space'}
            snap, approved, corpus = self.snapshot(workspace_path(self.s.root, cfg['journal']))
            if len(approved) < cfg['min_examples']:
                return {'status': 'awaiting-reviewed-data', 'approved': len(approved),
                        'required': cfg['min_examples']}
            cohort = digest([cfg['journal'], corpus, recipe(cfg)])
            with closing(self.s.connect()) as db, db:
                self._reconcile(db)
                rows = db.execute('SELECT * FROM training_trials WHERE cohort=?', (cohort,)).fetchall()
                latest = db.execute("SELECT max(created) FROM training_trials WHERE json_extract(params,'$.parent_run') IS NULL AND json_type(params,'$.dpo') IS NULL").fetchone()[0]
                by_rate = {r['rate']: r for r in rows}
                # Recover a durable enqueue/receipt gap even if cadence has not elapsed.
                ready = next((r for r in rows if r['state'] == 'ready' and r['rate'] in cfg['learning_rates']), None)
            if ready is not None:
                return self._submit(ready)
            preference = None
            if cfg['dpo_enabled']:
                try:
                    preference = self.preference.tick(cfg, snap, corpus)
                except (OSError, ValueError, TypeError, KeyError, PermissionError) as exc:
                    preference = {'status': 'dpo-blocked', 'reason': type(exc).__name__}
                if preference['status'] in ('submitted', 'reference-submitted', 'candidate-submitted', 'promotion-submitted', 'busy'):
                    return preference
            # Qualify the best completed trial for the current reviewed corpus.
            # Review/failed gates do not prevent further tuning trials.
            best = next((t for t in self.status()['best_per_cohort'] if t['cohort'] == cohort), None)
            qualification = None
            if best is None and cfg['incremental_enabled']:
                # A different optimisation cohort: never compare its loss directly
                # to the full-corpus trials. Only consider the current parent.
                incremental = self._incremental_plan(cfg, approved, corpus)
                if incremental is not None:
                    best = next((t for t in self.status()['best_per_cohort']
                                 if t['cohort'] == incremental['cohort']), None)
            if (best is not None and not self.preference.protect_serving(corpus)
                    and (preference is None or preference['status'] != 'qualification-awaiting-review')):
                try:
                    qualification = self.qualification.tick(best['id'])
                except (OSError, ValueError, PermissionError, KeyError, TypeError) as exc:
                    qualification = {'status': 'qualification-blocked', 'reason': type(exc).__name__}
                if qualification['status'] in ('reference-submitted', 'candidate-submitted', 'promotion-submitted', 'busy'):
                    return qualification
            if latest is not None and time.time() < latest + cfg['interval_seconds']:
                if cfg['incremental_enabled']:
                    update = self._incremental_tick(cfg, snap, approved, corpus)
                    if update is not None:
                        return update
                if qualification is not None and qualification['status'] != 'already-serving':
                    return qualification
                if preference is not None:
                    return preference
                return {'status': 'cadence', 'next_after': latest + cfg['interval_seconds']}
            missing = [r for r in cfg['learning_rates'] if r not in by_rate]
            if not missing:
                if cfg['incremental_enabled'] and best is None:
                    update = self._incremental_tick(cfg, snap, approved, corpus)
                    if update is not None:
                        return update
                return (preference if qualification and qualification['status'] == 'already-serving' and preference else qualification) or preference or {'status': 'up-to-date', 'cohort': cohort, 'approved': len(approved)}
            # Validate source-disjoint split before reserving a trial.
            try:
                train, evaluation = prepare(approved, seed=cfg['seed'], eval_fraction=cfg['eval_fraction'])
            except ValueError:
                return {'status': 'reviewed-split-unavailable', 'approved': len(approved)}
            if not train or not evaluation:
                return {'status': 'insufficient-independent-sources'}
            if len(train) + len(evaluation) < cfg['min_examples']:
                return {'status': 'awaiting-distinct-reviewed-data', 'distinct': len(train) + len(evaluation),
                        'required': cfg['min_examples']}
            # On a new corpus, try the latest comparable cohort's best setting first.
            # This is a warm-start preference, not a cross-corpus loss comparison.
            incumbent = self.incumbent(cfg, cohort)
            rate = incumbent if incumbent in missing else missing[0]
            ident = digest([cohort, rate])
            base = 'continuous-training/' + ident
            params = {'train': base + '/dataset/train.jsonl', 'eval': base + '/dataset/eval.jsonl',
                      'output_dir': base + '/run', 'max_steps': -1, 'download': False,
                      'learning_rate': rate, **{k: v for k, v in recipe(cfg).items() if k != 'eval_fraction'}}
            return self._reserve(snap, cfg, corpus, cohort, rate, ident, base, params)

    def _reserve(self, snap, cfg, corpus, cohort, rate, ident, base, params):
        from .preference_control import job_request
        operation, payload = job_request(params)
        cli_args(self.s.root, operation, payload, allow_download=False, allow_hosted=False)
        with closing(self.s.connect()) as db, db:
            db.execute('INSERT INTO training_trials VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (ident, cohort, corpus, cfg['journal'], rate, json.dumps(params),
                        'preparing', None, None, time.time()))
        try:
            out = workspace_path(self.s.root, base + '/dataset')
            manifest = export_snapshot(snap, out, seed=cfg['seed'], eval_fraction=cfg['eval_fraction'])
            names = ('train', 'eval', 'dpo-train', 'dpo-eval', 'preferences') if 'dpo' in params else ('train', 'eval')
            hashes = {k: manifest['sha256'][k] for k in names}
        except Exception:
            with closing(self.s.connect()) as db, db:
                db.execute("UPDATE training_trials SET state='export-failed' WHERE id=?", (ident,))
            raise
        with closing(self.s.connect()) as db, db:
            db.execute("UPDATE training_trials SET state='ready',hashes=? WHERE id=?", (json.dumps(hashes), ident))
            row = db.execute('SELECT * FROM training_trials WHERE id=?', (ident,)).fetchone()
        return self._submit(row)

    def _incremental_plan(self, cfg, approved, corpus):
        from .incremental import verify_parent, select_replay
        # Only a currently serving verified managed adapter is a valid parent.
        # The qualification helper also verifies all prior approvals still exist.
        current = self.qualification._current()
        if not current['adapter']:
            return None
        try:
            reference = self.qualification._reference(cfg, current)
            if not reference or not reference['trial']:
                return None
            parent = self.qualification._trial(reference['trial'])
            if parent['corpus'] == corpus or parent['journal'] != cfg['journal']:
                return None
            parent_params = json.loads(parent['params'])
            if parent_params['rank'] != cfg['rank']:
                return None
            parent_run = reference['adapter_run']
            parent_export = reference['training_export']
            report_hash = sha(workspace_path(self.s.root, parent_run + '/run.json'))
            _, previous = verify_parent(workspace_path(self.s.root, parent_run),
                                        workspace_path(self.s.root, parent_export), report_hash,
                                        model=cfg['model'], revision=cfg['revision'],
                                        rank=cfg['rank'], qlora=cfg['qlora'])
            train, evaluation = prepare(approved, seed=cfg['seed'], eval_fraction=cfg['eval_fraction'])
            _, counts = select_replay(train, previous, limit=cfg['incremental_replay_examples'], seed=cfg['seed'])
            if counts['new_examples'] < cfg['incremental_min_new']:
                return None
        except (OSError, ValueError, TypeError, KeyError, PermissionError):
            # Changed split, incompatible parent, or revoked data: use fresh SFT.
            return None
        extra = {'parent_run': parent_run, 'parent_export': parent_export,
                 'parent_report_sha256': report_hash, 'replay_examples': cfg['incremental_replay_examples']}
        tuned = {**recipe(cfg), 'epochs': cfg['incremental_epochs']}
        rate = cfg['incremental_learning_rate']
        cohort = digest(['incremental-v1', cfg['journal'], corpus, tuned, extra, rate])
        return {'cohort': cohort, 'rate': rate, 'extra': extra, 'recipe': tuned, 'counts': counts}

    def _incremental_tick(self, cfg, snap, approved, corpus):
        plan = self._incremental_plan(cfg, approved, corpus)
        if plan is None:
            return None
        cohort, rate = plan['cohort'], plan['rate']
        ident = digest([cohort, rate])
        with closing(self.s.connect()) as db:
            row = db.execute('SELECT * FROM training_trials WHERE id=?', (ident,)).fetchone()
            latest = db.execute("SELECT max(created) FROM training_trials WHERE json_extract(params,'$.parent_run') IS NOT NULL").fetchone()[0]
        if row is not None:
            return self._submit(row) if row['state'] == 'ready' else None
        if latest is not None and time.time() < latest + cfg['incremental_interval_seconds']:
            return None
        base = 'continuous-training/' + ident
        params = {'train': base + '/dataset/train.jsonl', 'eval': base + '/dataset/eval.jsonl',
                  'output_dir': base + '/run', 'max_steps': -1, 'download': False,
                  'learning_rate': rate, **{k: v for k, v in plan['recipe'].items() if k != 'eval_fraction'},
                  **plan['extra']}
        return self._reserve(snap, cfg, corpus, cohort, rate, ident, base, params)

    def verify_job(self, params, job_id, operation='train'):
        # Called just before starting the ordinary leased training subprocess.
        # Direct/manual training jobs remain unaffected.
        with closing(self.s.connect()) as db:
            row = db.execute('SELECT * FROM training_trials WHERE job_id=? OR id=?',
                             (job_id, params.get('output_dir', '').removeprefix('continuous-training/').removesuffix('/run'))).fetchone()
        if row is None:
            return
        from .preference_control import job_request
        record = json.loads(row['params'])
        expected_operation, expected_params = job_request(record)
        if not row['hashes'] or expected_operation != operation or expected_params != params:
            raise ValueError('Managed trial parameters changed')
        cfg = self.settings()
        if not cfg['enabled']:
            raise PermissionError('Managed training disabled before launch')
        snapshot, approved, current = self.snapshot(workspace_path(self.s.root, row['journal']))
        if current != row['corpus']:
            raise PermissionError('Reviewed corpus changed before training; stale snapshot not launched')
        if operation == 'train-dpo':
            self.preference.verify_job(row, cfg, snapshot, current)
            return
        if params.get('parent_run'):
            if not cfg['incremental_enabled']:
                raise PermissionError('Incremental training disabled')
            plan = self._incremental_plan(cfg, approved, current)
            if plan is None or plan['cohort'] != row['cohort']:
                raise PermissionError('Incremental parent or recipe changed before launch')
        hashes = json.loads(row['hashes'])
        for key in ('train', 'eval'):
            if sha(workspace_path(self.s.root, params[key])) != hashes[key]:
                raise ValueError('Managed training dataset hash mismatch')

    def incumbent(self, cfg, current_cohort):
        expected = {k: v for k, v in recipe(cfg).items() if k != 'eval_fraction'}
        for trial in self.status()['best_per_cohort']:
            if (trial['mode'] == 'full' and trial['cohort'] != current_cohort and trial['journal'] == cfg['journal']
                    and trial['recipe'] == expected and trial['rate'] in cfg['learning_rates']):
                return trial['rate']
        return None

    def status(self):
        with closing(self.s.connect()) as db, db:
            self._reconcile(db)
            rows = db.execute('SELECT * FROM training_trials ORDER BY created DESC LIMIT 50').fetchall()
        trials = []
        for row in rows:
            out = {k: row[k] for k in ('id', 'cohort', 'corpus', 'rate', 'state', 'job_id', 'created')}
            out['journal'] = row['journal']
            record = json.loads(row['params'])
            out['mode'] = 'dpo' if 'dpo' in record else 'incremental' if record.get('parent_run') else 'full'
            if 'dpo' in record:
                out['preference_counts'] = record['preference_counts']
                out['parent_trial'] = record['dpo_parent_trial']
            out['recipe'] = {k: v for k, v in json.loads(row['params']).items()
                             if k in recipe(DEFAULTS) and k != 'eval_fraction'}
            if row['job_id']:
                job = self.s.get(row['job_id'])
                out['job_status'] = job['status']
                if job['status'] == 'running':
                    try:
                        progress_path = workspace_path(self.s.root, json.loads(row['params'])['output_dir']) / 'progress.json'
                        out['progress'] = json.loads(progress_path.read_text(encoding='utf-8'))
                    except (OSError, ValueError, TypeError, KeyError):
                        pass
                if job['status'] == 'succeeded':
                    try:
                        params = json.loads(row['params'])
                        report = json.loads((workspace_path(self.s.root, params['output_dir']) / 'run.json').read_text(encoding='utf-8'))
                        hashes = json.loads(row['hashes'])
                        if 'dpo' in params:
                            loss = report['eval_loss']
                            matching = all(report['dataset_sha256'][k] == hashes[k] for k in ('train','eval','dpo-train','dpo-eval'))
                            matching = matching and report.get('reference_run_sha256') == params['dpo']['parent_report_sha256']
                            if matching:
                                out['eval_preference_accuracy'] = report['eval_preference_accuracy']
                        else:
                            loss = report['eval_metrics']['eval_loss']
                            matching = report['train_sha256'] == hashes['train'] and report['eval_sha256'] == hashes['eval']
                        if math.isfinite(loss) and matching and report['learning_rate'] == row['rate']:
                            out['eval_loss'] = loss
                            out['adapter'] = params['output_dir'] + '/adapter'
                    except (OSError, ValueError, TypeError, KeyError):
                        out['report'] = 'missing-or-invalid'
            trials.append(out)
        # Never compare eval losses across different training recipes or splits.
        best = {}
        for t in trials:
            if 'eval_loss' in t and (t['cohort'] not in best or t['eval_loss'] < best[t['cohort']]['eval_loss']):
                best[t['cohort']] = t
        return {'settings': self.settings(), 'last_cycle': self.last, 'trials': trials,
                'best_per_cohort': list(best.values()), 'auto_promote': 'after-explicit-review',
                'qualifications': self.qualification.status(),
                'intake': self.intake.status(workspace_path(self.s.root,self.settings()['journal'])) if self.intake is not None else None}
