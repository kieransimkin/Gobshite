import hashlib
import json
import sqlite3
import threading
from contextlib import closing
from importlib.resources import files

import pytest

from gobshite import training_control as tc
from gobshite.cli import build_parser
from gobshite.review import init
from gobshite.training_cli import run


class Service:
    def __init__(self, root):
        self.root = root
        self.db = root / 'jobs.sqlite'
        self.changed = threading.Condition(threading.RLock())
        self.stopping = False
        self.enqueued = []
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE jobs(id TEXT, idem TEXT, status TEXT)')

    def connect(self):
        db = sqlite3.connect(self.db)
        db.row_factory = sqlite3.Row
        return db

    def health(self):
        with closing(self.connect()) as db:
            return {'jobs': dict(db.execute('SELECT status,count(*) FROM jobs GROUP BY status'))}

    def get(self, ident):
        with closing(self.connect()) as db:
            return dict(db.execute('SELECT * FROM jobs WHERE id=?', (ident,)).fetchone())

    def enqueue(self, operation, params, idem):
        assert operation in ('train', 'train-dpo')
        with closing(self.connect()) as db, db:
            prior = db.execute('SELECT * FROM jobs WHERE idem=?', (idem,)).fetchone()
            if prior:
                return dict(prior)
            ident = f'{len(self.enqueued)+1:032x}'
            db.execute('INSERT INTO jobs VALUES (?,?,?)', (ident, idem, 'queued'))
        self.enqueued.append(params)
        return {'id': ident}


def controller(root):
    svc = Service(root)
    ctl = tc.TrainingController(svc)
    init(root / 'review.sqlite')
    return svc, ctl


def test_opt_in_and_pinned_revision(owned_tmp):
    _, ctl = controller(owned_tmp)
    assert ctl.tick()['status'] == 'disabled'
    with pytest.raises(ValueError):
        ctl.configure({'enabled': True, 'journal': 'review.sqlite'})
    ctl.configure({'enabled': True, 'journal': 'review.sqlite', 'revision': 'a'*40})
    assert ctl.tick()['status'] == 'awaiting-reviewed-data'
    assert ctl.configure({'learning_rates': [5e-5]})['learning_rates'] == [5e-5]
    with pytest.raises(ValueError):
        ctl.configure({'learning_rates': [float('nan')]})
    assert tc.TrainingController(ctl.s).settings()['enabled'] is True


def test_schedules_distinct_full_snapshot_and_verifies_hashes(owned_tmp, monkeypatch):
    svc, ctl = controller(owned_tmp)
    ctl.configure({'enabled': True, 'journal': 'review.sqlite', 'revision': 'a'*40,
                   'min_examples': 2, 'learning_rates': [1e-4, 5e-5]})
    rows = [json.loads(line) for line in files('gobshite.data').joinpath('seed.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    rows = [r for r in rows if r['review'] == 'approved']
    snapshot = ([{'status':'approved', 'decision':r} for r in rows], [], 0)
    monkeypatch.setattr(tc, 'approved_snapshot', lambda path: (snapshot, rows, tc.digest(rows)))
    monkeypatch.setattr('shutil.disk_usage', lambda path: type('Disk', (), {'free': 2**40})())
    result = ctl.tick()
    assert result['status'] == 'submitted'
    params = svc.enqueued[0]
    assert params['max_steps'] == -1 and params['download'] is False
    assert params['learning_rate'] == 1e-4
    ctl.verify_job(params, result['job_id'])
    assert ctl.tick()['status'] == 'busy'
    with closing(svc.connect()) as db, db:
        db.execute("UPDATE jobs SET status='failed'")
        db.execute('UPDATE training_trials SET created=0')
    second = ctl.tick()
    assert second['status'] == 'submitted'
    assert svc.enqueued[1]['learning_rate'] == 5e-5
    assert tc.sha(owned_tmp / params['train']) == tc.sha(owned_tmp / svc.enqueued[1]['train'])
    with (owned_tmp / params['train']).open('a', encoding='utf-8') as f:
        f.write('tamper')
    with pytest.raises(ValueError, match='hash mismatch'):
        ctl.verify_job(params, result['job_id'])


def test_client_configuration_is_live_patch(capsys):
    class Client:
        def training_settings(self, patch):
            assert patch == {'enabled': False, 'learning_rates': [5e-5, 1e-4]}
            return patch
    args = build_parser().parse_args(['training','configure','--no-enabled','--learning-rates','0.00005','0.0001'])
    assert run(args, client=Client()) == 0
    assert json.loads(capsys.readouterr().out)['enabled'] is False
