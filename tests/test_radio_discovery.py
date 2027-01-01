import json

import pytest

from gobshite.radio_discovery import FILENAME, SCHEMA, RadioDiscovery, inventory

def config(tmp_path, ids=('all-fm', 'brum-radio')):
    path = tmp_path / 'inventory.json'
    path.write_text(json.dumps({'schema': SCHEMA, 'interval_seconds': 3600,
                                'source_ids': list(ids)}))
    return path

def test_metadata_watch_and_persistent_spacing(tmp_path):
    state = tmp_path / 'state'
    path = config(tmp_path)
    time = [1000]
    calls = []
    def find(**kwargs):
        calls.append(kwargs)
        return {'stations': [{'station_uuid': 'opaque', 'name': 'ALL FM', 'homepage': 'https://example.test/',
                              'codec': 'MP3', 'directory_lastcheckok': True, 'resolved_stream': 'https://never-open.test/audio',
                              'catalogue_matches': ['all-fm']}]}
    watch = RadioDiscovery(state, config=path, finder=find, clock=lambda: time[0])
    assert watch.scan_once()
    row = watch.status()['rows'][0]
    assert row['result'] == 'matched'
    assert 'resolved_stream' not in row['leads'][0]
    assert not watch.status()['recording_authorized']
    assert calls[0]['confirmed_studios'] is True
    assert not watch.scan_once()
    time[0] += 60
    resumed = RadioDiscovery(state, config=path, finder=find, clock=lambda: time[0])
    assert resumed.scan_once()
    assert resumed.status()['rows'][1]['result'] == 'no-match'
    assert len(calls) == 2
    time[0] += 60
    assert not resumed.scan_once()

def test_failure_backoff_and_interrupted_reservation(tmp_path):
    path = config(tmp_path, ('all-fm',))
    time = [1000]
    def fail(**kwargs):
        raise RuntimeError('network')
    watch = RadioDiscovery(tmp_path / 'state', config=path, finder=fail, clock=lambda: time[0])
    assert watch.scan_once()
    row = watch.status()['rows'][0]
    assert row['result'] == 'error' and row['failures'] == 1
    assert row['next_due'] == 8200
    time[0] = 8199
    assert not watch.scan_once()
    time[0] = 8200
    def interrupted(**kwargs):
        raise KeyboardInterrupt
    watch.finder = interrupted
    with pytest.raises(KeyboardInterrupt):
        watch.scan_once()
    restored = RadioDiscovery(tmp_path / 'state', config=path, finder=fail, clock=lambda: time[0])
    assert restored.status()['rows'][0]['result'] == 'in-progress'
    assert not restored.scan_once()

def test_invalid_and_disabled_inventory(tmp_path):
    watch = RadioDiscovery(tmp_path)
    assert not watch.status()['enabled']
    assert not watch.scan_once()
    for ids in (('not-a-station',), ('all-fm','all-fm')):
        with pytest.raises(ValueError):
            inventory(config(tmp_path, ids))
    p = config(tmp_path)
    data = json.loads(p.read_text())
    data['stream_url'] = 'https://never-open.test/audio'
    p.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        inventory(p)

def test_foreign_status_held(tmp_path):
    path = config(tmp_path)
    state = tmp_path / 'state'
    state.mkdir()
    original = '{"schema":"unrelated"}'
    (state / FILENAME).write_text(original)
    watch = RadioDiscovery(state, config=path)
    with pytest.raises(ValueError):
        watch.scan_once()
    assert (state / FILENAME).read_text() == original
