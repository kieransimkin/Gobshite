import sys
import pytest

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Linux private inventory setup')

from gobshite.collection_setup import feed_candidates, setup_collection
from gobshite.doctor import render_status


class Client:
    def __init__(self):
        self.watches = []
        self.calls = []

    def geezer_request(self, method, resource, data=None):
        self.calls.append((method, resource))
        if method == 'GET':
            return self.watches
        if resource.endswith('/enable'):
            watch = next(w for w in self.watches if w['id'] == resource.split('/')[-2])
            watch['enabled'] = True
            return watch
        watch = dict(data, id=str(len(self.watches)), enabled=False)
        self.watches.append(watch)
        return watch


def test_preview_is_read_only(tmp_path):
    client = Client()
    result = setup_collection(client, tmp_path)
    assert result['unapproved_candidates'] == feed_candidates()
    assert result['unapproved_candidates']
    assert not (tmp_path / 'regional-feeds.json').exists()
    assert all(method == 'GET' for method, _ in client.calls)


def test_approve_register_then_repeat(tmp_path):
    client = Client()
    first = setup_collection(client, tmp_path, apply=True, approve_candidates=True)
    assert first['approved_feeds'] == len(feed_candidates())
    assert all(w['enabled'] and not w['auto_ingest'] for w in client.watches)
    assert not first['unapproved_candidates']
    count = len(client.watches)
    client.calls.clear()
    setup_collection(client, tmp_path, apply=True)
    assert len(client.watches) == count
    assert all(method == 'GET' for method, _ in client.calls)
    client.watches[0]['enabled'] = False
    setup_collection(client, tmp_path, apply=True)
    assert not client.watches[0]['enabled']
    setup_collection(client, tmp_path, apply=True, enable_existing=True)
    assert client.watches[0]['enabled']


def test_compact_status():
    result = {'checks': [{'name': 'collection', 'status': 'warning', 'detail': {
        'enabled_watches': 0, 'watch_count': 0, 'episodes': 0,
        'settings': {'max_jobs_per_day': 48, 'auto_pairs': True}
    }}], 'actions': []}
    assert '0/0 enabled' in render_status(result)
    assert 'daily cap 48' in render_status(result)
