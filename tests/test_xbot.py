"""The public answer bot is exercised against fixture X and real loopback REST."""
from datetime import timedelta
import json
import random
from urllib.parse import parse_qs, urlsplit

import pytest

from gobshite.style import DIALECTS, ERAS, Style
from gobshite.workbench import Session
from gobshite.xbot import (Bot, Journal, PROFILES, XAPI, XError, random_style,
                            strip_invocation, utc_now, utc_stamp, valid_reply, main)
from test_daemon import running, FixtureBackend

ACCOUNT = '900'
ALICE = '100'
BOB = '101'


def post(pid, text, *, author=ALICE, handle='alice', parent=None, tagged=True, **fields):
    mentions = [{'id': ACCOUNT, 'username': 'Gobshite'}] if tagged else []
    data = {'id': pid, 'author_id': author, 'text': text, 'entities': {'mentions': mentions},
            'created_at': utc_stamp(utc_now() + timedelta(seconds=1)),
            'referenced_posts': [{'id': parent, 'type': 'replied_to'}] if parent else [], **fields}
    return data, {'id': author, 'username': handle, 'protected': False}


class FixtureX:
    def __init__(self):
        self.posts = {}
        self.ids = []
        self.replies = []
        self.lookups = []
        self.pages = None
        self.error = None

    def me(self):
        return 'Gobshite'

    def mentions(self, *, since, start, page=None):
        if self.pages is not None:
            return self.pages[page]
        return {'data': [self.posts[i][0] for i in self.ids if since is None or int(i) > int(since)]}

    def lookup(self, pid):
        self.lookups.append(pid)
        return self.posts.get(pid)

    def reply(self, pid, author, text, exclude):
        self.replies.append((pid, author, text, set(exclude)))
        if self.error:
            raise self.error
        return str(5000 + len(self.replies))

    def add(self, pid, text, **kwargs):
        self.posts[pid] = post(pid, text, **kwargs)
        self.ids.append(pid)


class FixtureDaemon:
    def __init__(self):
        self.jobs = {}
        self.submits = []
        self.state = 'succeeded'
        self.output = 'This plan is a right bloody faff.'

    def submit(self, operation, params, *, idempotency_key):
        assert operation == 'rewrite'
        job_id = str(len(self.submits) + 1)
        self.submits.append((operation, params, idempotency_key))
        self.jobs[job_id] = params
        return {'id': job_id}

    def job(self, job_id):
        assert job_id in self.jobs
        return {'id': job_id, 'status': self.state}

    def result(self, job_id):
        data = self.jobs[job_id]
        return {'value': {'source': data['source'], 'style': data['style'],
                          'candidates': [{'output': self.output, 'validation': {'passed': True}}]}}


def picker():
    return 'pub-banter', Style(dialect='brighton-town-boy')


def test_random_profiles_cover_dialects_and_eras():
    rng = random.Random(42)
    values = [random_style(rng) for _ in range(5000)]
    assert {s.dialect for _, s in values} == set(DIALECTS)
    assert {s.era for _, s in values} == set(ERAS)
    assert {p for p, _ in values} == set(PROFILES)
    name, style = random_style(rng, dialects=('east-end-cockney',), eras=('victorian',), profiles=('deadpan',))
    assert (name, style.dialect, style.era, style.register) == ('deadpan', 'east-end-cockney', 'victorian', 'deadpan')


def test_explicit_entity_and_public_reply_constraints():
    assert strip_invocation('@GOBSHITE This plan is complicated.', [{'username': 'gobshite', 'id': ACCOUNT}], ACCOUNT, 'Gobshite') == 'This plan is complicated.'
    assert strip_invocation('@GobshiteExtra', [{'username': 'Gobshite', 'id': ACCOUNT}], ACCOUNT, 'Gobshite') is None
    assert strip_invocation('@Gobshite test', [{'username': 'Gobshite', 'id': '999'}], ACCOUNT, 'Gobshite') is None
    assert strip_invocation('@Gobshite test', [], ACCOUNT, 'Gobshite') is None
    for candidate in ('@innocent test', 'Go to https://example.com', 'x'*280, 'This plan is complicated.', 'This plan is a faff 2.'):
        assert valid_reply('This plan is complicated.', [{'output': candidate, 'validation': {'passed': True}}], Style(), 'alice') is None
    assert valid_reply('This plan is complicated.', [{'output': 'This plan is a bloody faff.', 'validation': {'passed': True}}], Style(), 'alice') == '@alice This plan is a bloody faff.'


def test_message_and_parent_with_real_daemon(owned_tmp):
    x = FixtureX()
    journal = Journal(owned_tmp/'bot.sqlite', ACCOUNT)
    x.add('200', '@Gobshite This plan is complicated.')
    x.posts['199'] = post('199', 'This plan is complicated.', author=BOB, handle='bob', tagged=False)
    x.add('201', '@Gobshite', parent='199', author='102', handle='carol')
    x.add('202', '@Gobshite')
    x.add('203', '@Gobshite This plan is complicated.', parent='199', author='103', handle='dave')
    with running(owned_tmp/'daemon', Session(factory=FixtureBackend)) as (client, _):
        bot = Bot(x, client, journal, style_picker=picker)
        first = bot.cycle()
        assert first['discovered'] == 4
        for row in journal.pending(10):
            assert client.wait(row['job_id'], interval=.05, timeout=10)['status'] == 'succeeded'
        second = bot.cycle()
        previews = {r['id']: r for r in first['results'] + second['results'] if r['status'] == 'preview'}
        assert set(previews) == {'200','201','203'}
        assert previews['200']['reply'].startswith('@alice ')
        assert previews['201']['reply'].startswith('@carol ')
        assert previews['201']['source_post_id'] == '199'
        assert previews['203']['source_post_id'] == '203'
        assert not x.replies
        assert journal.status()['counts'] == {'preview': 3, 'skipped': 1}
        assert bot.cycle()['results'] == []


def test_live_reply_targets_requester_and_deduplicates(owned_tmp):
    journal = Journal(owned_tmp/'live.sqlite', ACCOUNT, live=True)
    x, daemon = FixtureX(), FixtureDaemon()
    x.posts['199'] = post('199', 'This plan is complicated.', author=BOB, handle='bob', tagged=False)
    x.add('200', '@Gobshite', parent='199', in_reply_to_user_id=BOB)
    bot = Bot(x, daemon, journal, live=True, style_picker=picker)
    assert bot.cycle()['results'][0]['status'] == 'sent'
    assert x.replies == [('200', ALICE, '@alice This plan is a right bloody faff.', {BOB, ACCOUNT})]
    recovered = Journal(journal.path, ACCOUNT, live=True)
    assert Bot(x, daemon, recovered, live=True, style_picker=picker).cycle()['results'] == []
    assert len(daemon.submits) == len(x.replies) == 1
    with pytest.raises(ValueError, match='mode mismatch'):
        Journal(journal.path, ACCOUNT)


def test_optout_precedes_pending_and_operator_can_optout_during_lease(owned_tmp):
    journal = Journal(owned_tmp/'live.sqlite', ACCOUNT, live=True)
    x, daemon = FixtureX(), FixtureDaemon()
    x.add('200', '@Gobshite This plan is complicated.')
    x.add('201', '@Gobshite STOP')
    bot = Bot(x, daemon, journal, live=True, max_requests=1, style_picker=picker)
    bot.cycle()
    assert journal.opted_out(ALICE) and not daemon.submits and not x.replies
    x.add('202', '@Gobshite START')
    bot.cycle()
    assert not journal.opted_out(ALICE)
    from gobshite.daemon import Lease
    with Lease(journal.path.with_suffix('.sqlite.lock')):
        assert main(['--account-id', ACCOUNT, '--state', str(journal.path), '--live', 'opt-out', BOB]) == 0
    assert journal.opted_out(BOB)


def test_pending_edit_and_deleted_or_protected_parent(owned_tmp):
    x, daemon = FixtureX(), FixtureDaemon()
    journal = Journal(owned_tmp/'live.sqlite', ACCOUNT, live=True)
    daemon.state = 'running'
    x.add('200', '@Gobshite This plan is complicated.')
    bot = Bot(x, daemon, journal, live=True, style_picker=picker)
    assert bot.cycle()['results'][0]['status'] == 'generating'
    original_style = daemon.submits[0][1]['style']
    # No reroll or duplicate inference while queued after restart.
    journal = Journal(journal.path, ACCOUNT, live=True)
    bot = Bot(x, daemon, journal, live=True, style_picker=lambda: pytest.fail('style rerolled'))
    assert bot.cycle()['results'][0]['status'] == 'generating'
    assert len(daemon.submits) == 1 and daemon.submits[0][1]['style'] == original_style
    x.posts['200'][0]['text'] = '@Gobshite This is different.'
    daemon.state = 'succeeded'
    assert bot.cycle()['results'][0]['reason'] == 'source-edited'
    x.posts['199'] = post('199', 'This plan is complicated.', author=BOB, handle='bob', tagged=False)
    x.posts['199'][1]['protected'] = True
    x.add('201', '@Gobshite', parent='199')
    assert bot.cycle()['results'][0]['reason'] == 'parent-unavailable-or-nonpublic'
    assert not x.replies


def test_uncertain_send_is_never_repeated(owned_tmp):
    x, daemon = FixtureX(), FixtureDaemon()
    journal = Journal(owned_tmp/'live.sqlite', ACCOUNT, live=True)
    x.add('200', '@Gobshite This plan is complicated.')
    x.error = TimeoutError('response lost')
    assert Bot(x, daemon, journal, live=True, style_picker=picker).cycle()['results'][0]['status'] == 'uncertain'
    journal.record(['201'])
    journal.update('201', state='sending')  # abrupt process death at write boundary
    recovered = Journal(journal.path, ACCOUNT, live=True)
    assert recovered.status()['uncertain'] == ['200', '201']
    assert Bot(x, daemon, recovered, live=True, style_picker=picker).cycle()['results'] == []
    assert len(x.replies) == 1


def test_incomplete_pagination_does_not_advance_cursor(owned_tmp):
    journal = Journal(owned_tmp/'bot.sqlite', ACCOUNT)
    x, daemon = FixtureX(), FixtureDaemon()
    x.pages = {None: {'data': [{'id': '202'}], 'meta': {'next_token': 'next'}}, 'next': {'errors': [{'title': 'error'}]}}
    with pytest.raises(RuntimeError, match='Incomplete'):
        Bot(x, daemon, journal, style_picker=picker).cycle()
    assert journal.meta('cursor') is None and not journal.pending(10)
    x.pages['next'] = {'data': [{'id': '201'}]}
    assert Bot(x, daemon, journal, style_picker=picker).discover('Gobshite') == 2
    assert journal.meta('cursor') == '202'
    assert [r['id'] for r in journal.pending(10)] == ['201','202']


def test_x_wire_contract_and_preview_gate(monkeypatch):
    calls = []
    def request(method, path, data=None, **kwargs):
        calls.append((method, path, data, kwargs))
        if '/users/me?' in path:
            return {'data': {'id': ACCOUNT, 'username': 'Gobshite', 'protected': False}}
        if method == 'POST':
            return {'data': {'id': '5001'}}
        if '/mentions?' in path:
            return {'data': []}
        return {'data': {'id': '200', 'author_id': ALICE}, 'includes': {'users': [{'id': ALICE}]}}
    api = XAPI(lambda: 'test-secret', account_id=ACCOUNT, live=True)
    monkeypatch.setattr(api, '_request', request)
    api.mentions(since='123', start='unused', page='page1')
    q = parse_qs(urlsplit(calls[-1][1]).query)
    assert q['since_id'] == ['123'] and q['pagination_token'] == ['page1']
    api.lookup('200')
    q = parse_qs(urlsplit(calls[-1][1]).query)
    assert 'referenced_posts' in q['expansions'][0] and 'note_post' in q['post.fields'][0]
    assert api.reply('200', ALICE, '@alice test', {BOB, ACCOUNT, ALICE}) == '5001'
    assert calls[-1][2]['reply'] == {'in_reply_to_tweet_id': '200', 'exclude_reply_user_ids': [BOB]}
    assert calls[-1][3]['token'] == calls[-2][3]['token'] == 'test-secret'
    preview = XAPI(lambda: pytest.fail('credential read'), account_id=ACCOUNT)
    with pytest.raises(PermissionError):
        preview.reply('200', ALICE, '@alice test', set())
    with pytest.raises(PermissionError):
        preview._request('POST', '/2/tweets', {})


def test_live_gate_before_any_state_or_credentials(owned_tmp, monkeypatch):
    monkeypatch.delenv('GOBSHITE_XBOT_APPROVAL_REFERENCE', raising=False)
    path = owned_tmp/'blocked.sqlite'
    assert main(['--account-id', ACCOUNT, '--state', str(path), '--live', 'run', '--once', '--allow-api-reads']) == 1
    assert not path.exists()
