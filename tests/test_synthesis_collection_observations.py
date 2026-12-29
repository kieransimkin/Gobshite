"""Offline collection observation journal and matched exposure contracts."""
import json
import sqlite3

import pytest

from gobshite import synthesis_collection_observations as obs

A='a'*64
B='b'*64
C='c'*64
D='d'*64
E='e'*64
F='f'*64


def run(arm='adaptive', start=100, *, state='waiting', screened=30., retained=2,
        budget=60, comparison=C, declared=True, stop='time-limit'):
    plan=A if arm=='adaptive' else B
    study={'id':D,'arm':arm,'screened_budget_seconds':budget} if declared else None
    return {'schema':obs.SCHEMA,**obs.context(plan,comparison,E,'north',study),
            'config_sha256':F,'started_epoch':start,
            'finished_epoch':None if state=='running' else start+10,
            'status':state,'counts':{'status':stop,'screened_seconds':screened,
                'speech_event_seconds':screened/2,'retained_clips':retained} if state=='waiting' else None,
            'training_authorized':False}


def reserve(ledger, row):
    ledger.record({**row,'status':'running','finished_epoch':None,'counts':None})


def test_reservation_and_immutable_final_outcome(tmp_path):
    ledger=obs.Ledger(tmp_path/'observations.sqlite')
    row=run()
    with pytest.raises(ValueError,match='Missing'):
        ledger.record(row)
    reserve(ledger,row)
    assert ledger.read()[0]['status']=='running'
    ledger=obs.Ledger(ledger.path)
    ledger.record(row)
    ledger.record(row)
    assert ledger.read()==[row]
    with pytest.raises(ValueError,match='Repeated'):
        reserve(ledger,row)
    with pytest.raises(ValueError,match='Conflicting'):
        ledger.record(run(retained=3))
    assert ledger.read()==[row]


def test_changed_bytes_rejected(tmp_path):
    ledger=obs.Ledger(tmp_path/'observations.sqlite')
    row=run()
    reserve(ledger,row)
    ledger.record(row)
    with sqlite3.connect(ledger.path) as db:
        db.execute('UPDATE observations SET sha256=?',(A,))
    with pytest.raises(ValueError,match='digest'):
        ledger.read()


def test_full_ledger_preserves_existing_outcome(tmp_path,monkeypatch):
    ledger=obs.Ledger(tmp_path/'observations.sqlite')
    monkeypatch.setattr(obs,'MAX_RUNS',1)
    first=run()
    reserve(ledger,first)
    with pytest.raises(ValueError,match='full'):
        reserve(ledger,run(start=200))
    ledger.record(first)
    assert ledger.read()==[first]


def test_read_does_not_create_ledger(tmp_path):
    ledger=obs.Ledger(tmp_path/'absent.sqlite')
    with pytest.raises(FileNotFoundError):
        ledger.read()
    assert not ledger.path.exists()


def test_exact_budget_uses_whole_runs_and_is_not_causal():
    rows=[run(start=100),run(start=120,retained=3),run(start=140,state='running'),
          run('rotation',start=200,screened=60,retained=3)]
    report=obs.compare(rows,A,B)
    assert report['status']=='ready'
    assert report['arms']['adaptive']['successful_runs']==2
    assert report['arms']['adaptive']['retained_clips']==5
    assert report['arms']['rotation']['retained_clips']==3
    assert report['retained_clips_per_screened_hour_difference']==120
    assert not report['approved_yield_measured']
    assert not report['causal_effect_established']
    assert E not in json.dumps(report)


@pytest.mark.parametrize('row,expected',[
    (run(start=120,state='running'),'unknown-exposure'),
    (run(start=120,state='blocked'),'unknown-exposure'),
    (run(start=120,stop='cancelled'),'unknown-exposure'),
    (run(start=120,screened=45),'budget-overshot'),
    (run(start=105),'overlapping-runs'),
])
def test_comparison_rejects_uncertain_or_unmatched_prefix(row,expected):
    result=obs.compare([run(),row,run('rotation',start=200,screened=60)],A,B)
    assert result['status']=='incomplete'
    assert result['arms']['adaptive']['status']==expected
    assert result['retained_clips_per_screened_hour_difference'] is None


def test_insufficient_exposure_and_zero_screening():
    result=obs.compare([run(),run(start=120,screened=0,retained=0),
                        run('rotation',start=200,screened=60)],A,B)
    assert result['arms']['adaptive']['status']=='insufficient-exposure'
    assert result['arms']['adaptive']['observed_screened_seconds']==30


@pytest.mark.parametrize('row',[
    run('rotation',comparison=F),run('rotation',budget=90),
    {**run('rotation'), 'study':None,'arm':'adaptive'},
])
def test_nonmatching_study_rejected(row):
    with pytest.raises(ValueError):
        obs.compare([run(),row],A,B)


def test_private_context_only_and_unknown_exposure():
    body=run(declared=False,state='blocked')
    assert body['counts'] is None and body['study'] is None
    assert set(body)=={'schema','plan_sha256','comparison_sha256','source_slot_sha256',
        'region','study','arm','config_sha256','started_epoch','finished_epoch','status',
        'counts','training_authorized'}


def test_prospective_study_progress_and_duplicate_reservation():
    declared=run()['study']
    assert obs.study_progress([],A,declared,C)['status']=='insufficient-exposure'
    assert obs.study_progress([run()],A,declared,C)['status']=='insufficient-exposure'
    assert obs.study_progress([run(),run(start=120)],A,declared,C)['status']=='ready'
    assert obs.study_progress([run(),run()],A,declared,C)['status']=='duplicate-run'
    assert obs.study_progress([run(),run(start=120,state='running')],A,declared,C)['status']=='unknown-exposure'
    with pytest.raises(ValueError,match='binding'):
        obs.study_progress([run(comparison=F)],A,declared,C)
