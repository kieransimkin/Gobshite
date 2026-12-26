"""Benchmark managed SFT candidates against a pinned incumbent; explicit review before deployment."""
from __future__ import annotations

from contextlib import closing
from dataclasses import asdict
import json
import re
from pathlib import Path

from .benchmark import cases, check_disjoint
from .dataset import read_jsonl, write_jsonl
from .daemon_ops import workspace_path
from .export import inspect_run
from .training_control import approved_snapshot, digest, sha


def compare_reports(candidate, reference, *, min_sources=1, min_structural_rate=.90, min_changed_rate=.80):
    """Structural floor only; never certify linguistic quality from these counts."""
    for key in ('fixture_sha256', 'generation_settings', 'model', 'revision', 'quantize', 'device'):
        if candidate.get(key) != reference.get(key):
            raise ValueError('Incomparable benchmark reports')
    if [r['case_id'] for r in candidate['cases']] != [r['case_id'] for r in reference['cases']]:
        raise ValueError('Benchmark cases differ')
    total = candidate['total']
    if type(total) is not int or total < 1 or total != reference['total'] or len(candidate['cases']) != total:
        raise ValueError('Incomplete benchmark coverage')
    for report in (candidate, reference):
        if any(type(report[k]) is not int or not 0 <= report[k] <= total
               for k in ('completed', 'structural_passes', 'changed_passes')):
            raise ValueError('Invalid benchmark counts')
    sources = len({r.get('source_id', r['case_id']) for r in candidate['cases']})
    passing = (sources >= min_sources and candidate['completed'] == total
               and candidate['structural_passes'] / total >= min_structural_rate
               and candidate['changed_passes'] / total >= min_changed_rate
               and candidate['structural_passes'] >= reference['structural_passes']
               and candidate['changed_passes'] >= reference['changed_passes']
               and candidate['changed_passes'] > 0)
    return {'passes_structural_gate': passing, 'total': total, 'distinct_sources': sources,
            'minimum_sources': min_sources, 'minimum_structural_rate': min_structural_rate,
            'minimum_changed_rate': min_changed_rate,
            'candidate_structural': candidate['structural_passes'],
            'reference_structural': reference['structural_passes'],
            'candidate_changed': candidate['changed_passes'],
            'reference_changed': reference['changed_passes'],
            'quality_certified': False}


class Qualification:
    def __init__(self, controller):
        self.c, self.s = controller, controller.s
        with closing(self.s.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS training_qualifications (
                id TEXT PRIMARY KEY, trial TEXT NOT NULL, record TEXT NOT NULL,
                approval TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)""")

    def _job(self, key):
        with closing(self.s.connect()) as db:
            row = db.execute('SELECT id FROM jobs WHERE idem=?', (key,)).fetchone()
        return self.s.get(row['id']) if row else None

    def _trial(self, ident):
        with closing(self.s.connect()) as db:
            row = db.execute('SELECT * FROM training_trials WHERE id=?', (ident,)).fetchone()
        if row is None:
            raise FileNotFoundError('Unknown training trial')
        return row

    def _plan(self, ident):
        if not isinstance(ident, str) or not re.fullmatch('[0-9a-f]{64}', ident):
            raise ValueError('Invalid qualification ID')
        with closing(self.s.connect()) as db:
            row = db.execute('SELECT * FROM training_qualifications WHERE id=?', (ident,)).fetchone()
        if row is None:
            raise FileNotFoundError('Unknown qualification')
        return row, json.loads(row['record'])

    def _path(self, path):
        return workspace_path(self.s.root, path)

    def _current(self):
        with self.s.changed:
            return asdict(self.s.settings)

    def _verify_trial(self, row):
        params = json.loads(row['params'])
        report, _, revision, hashes = inspect_run(self._path(params['output_dir']))
        if not row['hashes'] or not report.get('adapter_sha256') or hashes != report['adapter_sha256']:
            raise ValueError('Training adapter must have recorded hashes')
        split_hashes = json.loads(row['hashes'])
        if 'dpo' in params:
            self._verify_dpo(row, params, report, split_hashes)
        else:
            for key in ('train', 'eval'):
                if sha(self._path(params[key])) != split_hashes[key] or report[key + '_sha256'] != split_hashes[key]:
                    raise ValueError('Training data changed')
        if revision != params['revision'] or report['model'] != params['model'] or report['qlora'] != params['qlora']:
            raise ValueError('Training recipe differs from completed run')
        if params.get('parent_run'):
            lineage = report.get('incremental') or {}
            if lineage.get('parent_report_sha256') != params['parent_report_sha256']:
                raise ValueError('Incremental lineage differs from recorded recipe')
            from .incremental import verify_parent, select_replay
            _, previous = verify_parent(self._path(params['parent_run']), self._path(params['parent_export']),
                                        params['parent_report_sha256'], model=params['model'],
                                        revision=params['revision'], rank=params['rank'], qlora=params['qlora'])
            _, expected = select_replay(read_jsonl(self._path(params['train'])), previous,
                                        limit=params['replay_examples'], seed=params['seed'])
            if any(lineage.get(k) != v for k, v in expected.items()):
                raise ValueError('Incremental replay lineage mismatch')
        return params, hashes

    def _verify_dpo(self, row, params, report, split_hashes):
        from .dpo import load_review_export
        if report.get('stage') != 'dpo':
            raise ValueError('Expected completed DPO run')
        job = params['dpo']
        export = self._path(job['dataset_dir'])
        for key in ('train', 'eval', 'dpo-train', 'dpo-eval', 'preferences'):
            if sha(export / (key + '.jsonl')) != split_hashes[key]:
                raise ValueError('DPO reviewed export changed')
            if key != 'preferences' and report['dataset_sha256'][key] != split_hashes[key]:
                raise ValueError('DPO report dataset mismatch')
        load_review_export(export)
        parent = self._trial(params['dpo_parent_trial'])
        parent_record = json.loads(parent['params'])
        if ('dpo' in parent_record or parent['journal'] != row['journal']
                or parent['corpus'] != row['corpus'] or parent_record['output_dir'] != job['sft_run']):
            raise ValueError('Invalid DPO parent lineage')
        parent_params, parent_hashes = self._verify_trial(parent)
        parent_report_hash = sha(self._path(job['sft_run'] + '/run.json'))
        if (parent_report_hash != job['parent_report_sha256']
                or report['reference_run_sha256'] != parent_report_hash
                or report['reference_adapter_sha256'] != parent_hashes
                or any(sha(self._path(parent_params[k])) != split_hashes[k] for k in ('train','eval'))):
            raise ValueError('DPO parent reference or training split changed')
        if any(report[k] != job[k] for k in ('beta','learning_rate','epochs','gradient_accumulation','seed','max_length','max_steps')):
            raise ValueError('DPO tuning recipe mismatch')

    def _current_corpus(self, row):
        from .preference_control import active_preferences
        snapshot, _, corpus = approved_snapshot(self._path(row['journal']))
        params = json.loads(row['params'])
        return corpus == row['corpus'] and ('dpo' not in params or
                active_preferences(snapshot) == params['preference_digest'])

    def _reference(self, candidate, current):
        # Compare the actual pinned serving configuration or refuse. No silent
        # comparison against a different model or an unpinned incumbent.
        if (current['model'], current['revision'], current['device'], current['quantize']) != (
                candidate['model'], candidate['revision'], candidate['device'], candidate['qlora']):
            return None
        if not current['adapter']:
            return {'adapter_run': None, 'training_export': None, 'hashes': None, 'trial': None}
        # Only managed adapters have the immutable training split needed for
        # independent overlap checks. Do not guess provenance of manual adapters.
        target = Path(current['adapter']).resolve()
        with closing(self.s.connect()) as db:
            rows = db.execute("SELECT * FROM training_trials WHERE state='submitted'").fetchall()
        for row in rows:
            p = json.loads(row['params'])
            if target in (self._path(p['output_dir']).resolve(), self._path(p['output_dir'] + '/adapter').resolve()):
                p, hashes = self._verify_trial(row)
                # Growing corpora are allowed; revoked or edited prior approvals are not.
                snapshot, approved, _ = approved_snapshot(self._path(row['journal']))
                previous = read_jsonl(self._path(str(Path(p['train']).parent / 'approved.jsonl')))
                if digest(previous) != row['corpus'] or not {digest(x) for x in previous} <= {digest(x) for x in approved}:
                    return None
                if 'dpo' in p:
                    from .preference_control import preference_subset
                    if not preference_subset(self._path(p['dpo']['dataset_dir']), snapshot):
                        return None
                return {'adapter_run': p['output_dir'], 'training_export': str(Path(p['train']).parent.as_posix()),
                        'hashes': hashes, 'trial': row['id']}
        return None

    def _report(self, plan, name):
        path = self._path(plan[name]['output'])
        report = json.loads(path.read_text(encoding='utf-8'))
        if report['fixture_sha256'] != plan['fixture_hash'] or report.get('generation_settings', {}).get('protocol') != 'diagnostic-v2':
            raise ValueError('Benchmark fixture changed')
        expected = plan[name + '_hashes']
        if report.get('adapter_sha256') != expected:
            raise ValueError('Benchmark adapter differs from verified candidate')
        return report, sha(path)

    def _results(self, ident, plan):
        jobs = {name: self._job('qualification:' + ident + ':' + name) for name in ('reference', 'candidate', 'promotion')}
        result = {'id': ident, 'trial': plan['trial'], 'jobs': jobs}
        if all(jobs[n] and jobs[n]['status'] == 'succeeded' for n in ('reference', 'candidate')):
            candidate, ch = self._report(plan, 'candidate')
            reference, rh = self._report(plan, 'reference')
            result.update(compare_reports(candidate, reference, min_sources=40))
            result['report_hashes'] = {'candidate': ch, 'reference': rh}
        return result

    def _verify(self, ident, row, plan, *, approved=False):
        trial = self._trial(plan['trial'])
        if 'dpo' in json.loads(trial['params']) and not self.c.settings()['dpo_enabled']:
            raise PermissionError('Managed DPO disabled')
        if not self._current_corpus(trial):
            raise PermissionError('Approved corpus changed; qualification is stale')
        params, hashes = self._verify_trial(trial)
        if digest(read_jsonl(self._path(plan['fixture']))) != digest(cases()):
            raise ValueError('Qualification fixture is obsolete; rerun current independent benchmark')
        if hashes != plan['candidate_hashes'] or sha(self._path(plan['fixture'])) != plan['fixture_hash']:
            raise ValueError('Qualified artifacts changed')
        if self._current() != plan['incumbent']:
            raise PermissionError('Serving model changed; benchmark is stale')
        reference = self._reference(params, plan['incumbent'])
        if reference is None or reference['hashes'] != plan['reference_hashes']:
            raise ValueError('Reference adapter changed')
        if approved:
            result = self._results(ident, plan)
            review = json.loads(row['approval']) if row['approval'] else None
            if not review or not result.get('passes_structural_gate') or result['report_hashes'] != review['report_hashes']:
                raise PermissionError('Missing current independent benchmark and review')
        return params

    def _enqueue(self, ident, name, operation, params):
        with self.s.changed:
            if not self.c._idle():
                return {'status': 'busy'}
            job = self.s.enqueue(operation, params, 'qualification:' + ident + ':' + name)
        return {'status': name + '-submitted', 'qualification_id': ident, 'job_id': job['id']}

    def tick(self, trial_id):
        trial = self._trial(trial_id)
        params, hashes = self._verify_trial(trial)
        incumbent = self._current()
        reference = self._reference(params, incumbent)
        if reference is None:
            return {'status': 'qualification-needs-pinned-compatible-incumbent'}
        if reference['trial'] == trial_id:
            return {'status': 'already-serving'}
        fixture_rows = cases()
        fixture = 'continuous-training/benchmarks/' + digest(fixture_rows) + '.jsonl'
        path = self._path(fixture)
        if not path.exists():
            write_jsonl(path, fixture_rows)
        if digest(read_jsonl(path)) != digest(fixture_rows):
            raise ValueError('Independent benchmark fixture altered')
        check_disjoint(fixture_rows, self._path(str(Path(params['train']).parent.as_posix())))
        if reference['training_export']:
            check_disjoint(fixture_rows, self._path(reference['training_export']))
        identity = digest([trial_id, hashes, incumbent, reference, sha(path)])
        base = 'continuous-training/qualifications/' + identity
        shared = {'fixture': fixture, 'model': params['model'], 'revision': params['revision'],
                  'device': params['device'], 'quantize': params['qlora'], 'download': False,
                  'max_tokens': incumbent['max_tokens'], 'seed': incumbent['seed']}
        cand = {**shared, 'output': base + '/candidate.json', 'adapter_run': params['output_dir'],
                'training_export': str(Path(params['train']).parent.as_posix())}
        ref = {**shared, 'output': base + '/reference.json'}
        if reference['adapter_run']:
            ref.update(adapter_run=reference['adapter_run'], training_export=reference['training_export'])
        plan = {'trial': trial_id, 'fixture': fixture, 'fixture_hash': sha(path), 'incumbent': incumbent,
                'candidate': cand, 'reference': ref, 'candidate_hashes': hashes, 'reference_hashes': reference['hashes']}
        with closing(self.s.connect()) as db, db:
            db.execute('INSERT OR IGNORE INTO training_qualifications(id,trial,record) VALUES (?,?,?)',
                       (identity, trial_id, json.dumps(plan)))
        row, plan = self._plan(identity)
        self._verify(identity, row, plan)
        result = self._results(identity, plan)
        for name in ('reference', 'candidate'):
            job = result['jobs'][name]
            if job is None:
                return self._enqueue(identity, name, 'benchmark-run', plan[name])
            if job['status'] != 'succeeded':
                return {'status': 'qualification-' + job['status'], 'qualification_id': identity}
        if not result.get('passes_structural_gate'):
            return {'status': 'qualification-rejected', 'qualification_id': identity}
        if not row['approval']:
            return {'status': 'qualification-awaiting-review', 'qualification_id': identity}
        if result['jobs']['promotion'] is not None:
            return {'status': 'promotion-' + result['jobs']['promotion']['status'], 'qualification_id': identity}
        self._verify(identity, row, plan, approved=True)
        model = {**incumbent, 'adapter': params['output_dir'], 'download': False}
        return self._enqueue(identity, 'promotion', 'model-load', {'model': model})

    def approve(self, ident, reviewer, note):
        if not all(isinstance(x, str) and 0 < len(x.strip()) <= 2000 for x in (reviewer, note)):
            raise ValueError('Explicit reviewer and quality/rights review note required')
        with self.c.lock:
            row, plan = self._plan(ident)
            self._verify(ident, row, plan)
            result = self._results(ident, plan)
            if not result.get('passes_structural_gate'):
                raise PermissionError('Candidate has not passed the structural gate')
            approval = {'reviewer': reviewer.strip(), 'note': note.strip(), 'report_hashes': result['report_hashes']}
            with closing(self.s.connect()) as db, db:
                db.execute('UPDATE training_qualifications SET approval=? WHERE id=?', (json.dumps(approval), ident))
            self.c.wake.set()
        return {'id': ident, 'approved': True, 'promotion': 'pending-controller'}

    def verify_job(self, job_id, operation, params):
        with closing(self.s.connect()) as db:
            job = db.execute('SELECT idem FROM jobs WHERE id=?', (job_id,)).fetchone()
        key = job['idem'] if job else None
        if not key or not key.startswith('qualification:'):
            return
        _, ident, name = key.split(':')
        row, plan = self._plan(ident)
        if not self.c.settings()['enabled']:
            raise PermissionError('Continuous training disabled')
        trial_params = self._verify(ident, row, plan, approved=name == 'promotion')
        if name in ('candidate', 'reference'):
            if operation != 'benchmark-run' or params != plan[name]:
                raise ValueError('Benchmark job parameters changed')
        elif name == 'promotion':
            expected = {**plan['incumbent'], 'adapter': str(self._path(trial_params['output_dir'])), 'download': False}
            if operation != 'model-load' or params.get('model') != expected:
                raise ValueError('Promotion parameters changed')
        else:
            raise ValueError('Unknown qualification stage')

    def status(self):
        with closing(self.s.connect()) as db:
            rows = db.execute('SELECT * FROM training_qualifications ORDER BY rowid DESC LIMIT 20').fetchall()
        results = []
        for row in rows:
            try:
                plan = json.loads(row['record'])
                result = self._results(row['id'], plan)
                result.update(approved=bool(row['approval']), candidate_report=plan['candidate']['output'],
                              reference_report=plan['reference']['output'])
            except (OSError, ValueError, KeyError, TypeError):
                result = {'id': row['id'], 'status': 'invalid-artifact'}
            results.append(result)
        return results
