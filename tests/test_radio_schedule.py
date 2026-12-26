from datetime import datetime, timezone, timedelta
import json
from contextlib import closing
import pytest

from gobshite.radio_speech import summarize
from gobshite.radio_schedule import inventory, connect, reserve, tick, recover
from gobshite.radio_bootstrap import bootstrap
from gobshite.geezer_media import file_hash
from test_radio_bootstrap import setup, fake_capture


def test_speech_filter_rejects_music_and_requires_coverage():
    pytest.importorskip('stemlab.speech_events')
    cfg={'speech_event_threshold':.5,'music_event_threshold':.25,'min_clean_fraction':.8}
    clean={'frames':100,'speech':.9,'music':.1,'singing':.1}
    music={**clean,'music':.9}
    assert summarize([clean,clean],200,cfg)['passes']
    assert not summarize([clean,music],200,cfg)['passes']
    assert summarize([clean,music],200,cfg)['clean_fraction']==.5
    with pytest.raises(ValueError,match='coverage'):
        summarize([clean],200,cfg)
    with pytest.raises(ValueError):
        summarize([{**clean,'speech':float('nan')}],100,cfg)


class Gate:
    def __init__(self,passes):
        self.passes=passes
    def score(self,path):
        assert path.is_file()
        return {'passes':self.passes,'accent_confirmed':False,'training_eligible':False}


def test_filtered_samples_are_not_retained(owned_tmp):
    plan=setup(owned_tmp)
    root=owned_tmp/'radio'
    clock=lambda:datetime(2026,12,26,10,10,tzinfo=timezone.utc)
    result=bootstrap(plan,root,capture_fn=fake_capture(),clock=clock,sleep=lambda _:None,
                     speech_gate=Gate(False),attempt_limit=1)
    assert result['attempted']==1 and result['filtered']==1 and result['captured']==0
    assert not list(root.glob('clip-*')) and not list(root.glob('.bootstrap-*'))
    root=owned_tmp/'accepted'
    result=bootstrap(plan,root,capture_fn=fake_capture(),clock=clock,sleep=lambda _:None,
                     speech_gate=Gate(True),attempt_limit=1)
    assert result['captured']==1
    record=json.loads((root/'clip-0001'/'bootstrap.jsonl').read_text())
    assert record['speech_gate']['passes'] and not record['training_eligible']


def schedule_fixture(root):
    p=setup(root)
    speech=root/'speech.json'
    speech.write_text('{}')
    inv=root/'schedule.json'
    inv.write_text(json.dumps({'schema':'gobshite.radio-schedule.v1',
          'speech_config':speech.name,'speech_sha256':file_hash(speech),'device':'cpu',
          'daily_limit':2,'plans':[{'path':p.name,'sha256':file_hash(p)}]}))
    return inv


def test_schedule_reserves_before_capture_and_keeps_quota(owned_tmp):
    inv=inventory(schedule_fixture(owned_tmp))
    state=owned_tmp/'state'
    state.mkdir()
    now=datetime(2026,12,26,10,10,tzinfo=timezone.utc)
    def collect(path,dest,**kwargs):
        with closing(connect(state)) as db:
            assert db.execute("SELECT COUNT(*) FROM attempts WHERE status='running'").fetchone()[0]==1
        assert kwargs['attempt_limit']==1
        return {'captured':0,'filtered':1,'failed':0}
    assert tick(state,inv,Gate(False),clock=lambda:now,collector=collect)['filtered']==1
    assert tick(state,inv,Gate(False),clock=lambda:now,collector=collect)['status']=='idle'
    now+=timedelta(minutes=2)
    assert tick(state,inv,Gate(False),clock=lambda:now,collector=collect)['filtered']==1
    now+=timedelta(minutes=2)
    assert tick(state,inv,Gate(False),clock=lambda:now,collector=collect)['status']=='idle'
    with closing(connect(state)) as db:
        assert db.execute('SELECT COUNT(*) FROM attempts').fetchone()[0]==2


def test_interruption_is_not_replayed(owned_tmp):
    inv=inventory(schedule_fixture(owned_tmp))
    state=owned_tmp/'state'
    state.mkdir()
    now=datetime(2026,12,26,10,10,tzinfo=timezone.utc)
    with closing(connect(state)) as db:
        assert reserve(db,inv,now)[0]==1
    with closing(connect(state)) as db,pytest.raises(RuntimeError,match='interrupted'):
        reserve(db,inv,now)
    with pytest.raises(PermissionError):
        recover(state)
    assert recover(state,confirm_stopped=True)=={'interrupted':1,'replayed':0}
    with closing(connect(state)) as db:
        assert db.execute('SELECT status FROM attempts').fetchone()[0]=='interrupted'


def test_schedule_pinned_plan_change(owned_tmp):
    path=schedule_fixture(owned_tmp)
    (owned_tmp/'plan.json').write_text('{}')
    with pytest.raises(ValueError,match='Pinned'):
        inventory(path)


def test_create_inventory_pins_inputs_without_capture(owned_tmp):
    from gobshite.radio_schedule import create
    plan=setup(owned_tmp)
    speech=owned_tmp/'speech.json'
    speech.write_text('{}')
    output=owned_tmp/'inventory.json'
    report=create(output,speech,[plan],daily_limit=4)
    assert report['started'] is False
    inv=inventory(output)
    assert inv['daily_limit']==4 and inv['plans'][0]['sha256']==file_hash(plan)
    with pytest.raises(FileExistsError):
        create(output,speech,[plan])
