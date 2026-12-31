import os
from pathlib import Path
from types import SimpleNamespace
import pytest

from gobshite import doctor
from gobshite.research_plan import research_plan


def test_research_plan_covers_every_target():
    rows = research_plan()['targets']
    assert len(rows) == len({r['dialect'] for r in rows}) == 79
    assert all(len(r['research_queries']) == len(set(r['research_queries'])) == 5 for r in rows)
    assert all(any('street interviews' in q for q in r['research_queries']) for r in rows)
    assert rows == sorted(rows, key=lambda r: (len(r['active_source_ids']), r['publisher_leads'], r['dialect']))


def test_active_sources_are_not_unmonitored():
    rows = research_plan([{'enabled': True, 'source_id': 'radioreverb'}])['targets']
    brighton = next(r for r in rows if r['dialect'] == 'brighton-town-boy')
    assert 'radioreverb' in brighton['active_source_ids']
    assert 'radioreverb' not in brighton['unmonitored_publisher_ids']


def test_unit_state_does_not_include_arbitrary_service_output(monkeypatch):
    monkeypatch.setattr(doctor, 'systemctl', lambda *a: SimpleNamespace(
        returncode=0, stdout='LoadState=loaded\nActiveState=active\nUnitFileState=enabled\n'))
    assert doctor.unit_state('gobshite.service')['ActiveState'] == 'active'


@pytest.mark.skipif(os.name != 'posix', reason='POSIX ownership and permissions')
def test_private_directory_check_is_read_only(tmp_path):
    missing = tmp_path / 'missing'
    with pytest.raises(FileNotFoundError):
        doctor.private_owned_dir(missing)
    assert not missing.exists()
