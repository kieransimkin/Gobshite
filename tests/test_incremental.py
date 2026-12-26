import json
from contextlib import closing

import pytest
from gobshite.dataset import source_id
from gobshite.incremental import row_id, select_replay
from gobshite.prompt import messages
from gobshite.style import Style
from gobshite.training_control import TrainingController
from test_training_control import Service


def example(n, dialect):
    source = f'Fixture text {n}.'
    return {'source_id': source_id(source), 'source_cluster': source_id(source),
            'prompt': messages(source, Style(dialect=dialect)),
            'completion': [{'role':'assistant','content':f'Example {n}.'}]}


def test_replay_preserves_new_and_balances_dialects():
    old = [example(i, 'scouse') for i in range(6)] + [example(7, 'cockney')]
    fresh = [example(8, 'brighton-town-boy'), example(9, 'geordie')]
    selected, report = select_replay(old + fresh, old, limit=2, seed=42)
    assert {row_id(r) for r in fresh} <= {row_id(r) for r in selected}
    assert (report['new_examples'], report['replay_examples']) == (2, 2)
    assert old[-1] in selected
    assert select_replay(list(reversed(old + fresh)), old, limit=2, seed=42) == (selected, report)


def test_parent_rows_must_remain_in_training_split():
    old = [example(1, 'scouse'), example(2, 'cockney')]
    with pytest.raises(ValueError, match='remain'):
        select_replay(old[:1] + [example(3, 'geordie')], old, limit=2, seed=42)
    with pytest.raises(ValueError, match='No new'):
        select_replay(old, old, limit=2, seed=42)


def test_policy_migration_preserves_existing_settings(owned_tmp):
    service = Service(owned_tmp)
    ctl = TrainingController(service)
    cfg = ctl.settings()
    cfg = {k: v for k, v in cfg.items() if not k.startswith('incremental_')}
    cfg['rank'] = 32
    with closing(service.connect()) as db, db:
        db.execute('UPDATE training_policy SET record=? WHERE id=1', (json.dumps(cfg),))
    new = TrainingController(service)
    assert new.settings()['rank'] == 32
    assert new.settings()['incremental_enabled'] is False
    assert new.configure({'incremental_enabled':True})['incremental_enabled']
    with pytest.raises(ValueError):
        new.configure({'incremental_replay_examples':0})
