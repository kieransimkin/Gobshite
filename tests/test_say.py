import io
import json
import pytest

from gobshite.cli import build_parser, get_style
from gobshite.say import run

ID = 'a' * 32


class Client:
    def __init__(self, passing=True, timeout=False):
        self.passing, self.timeout = passing, timeout
        self.submissions = []

    def submit(self, operation, params, idempotency_key):
        self.submissions.append((operation, params, idempotency_key))
        return {'id': ID}

    def job(self, job_id):
        assert job_id == ID
        return {'operation': 'rewrite'}

    def wait(self, job_id, timeout):
        if self.timeout:
            raise TimeoutError
        return {'status': 'succeeded'}

    def result(self, job_id):
        return {'value': {'candidates': [
            {'output': 'Rejected', 'validation': {'passed': False}},
            {'output': 'Proper job', 'validation': {'passed': self.passing}},
        ]}}


def invoke(client, *argv):
    args = build_parser().parse_args(['say', *argv])
    return run(args, get_style(args), client=client)


def test_positional_and_style(capsys):
    c = Client()
    assert invoke(c, '--dialect', 'scouse', '--request-id', 'test-1', 'Hello there') == 0
    op, params, key = c.submissions[0]
    assert (op, key) == ('rewrite', 'test-1')
    assert params['source'] == 'Hello there'
    assert params['style']['dialect'] == 'scouse'
    assert capsys.readouterr().out == 'Proper job\n'


def test_resume_without_resubmission(capsys):
    c = Client()
    assert invoke(c, '--job', ID, '--json') == 0
    assert not c.submissions
    assert len(json.loads(capsys.readouterr().out)['candidates']) == 2


def test_rejected_candidates_are_not_printed(capsys):
    assert invoke(Client(passing=False), 'hello') == 2
    assert capsys.readouterr().out == ''


def test_timeout_provides_resume_id(capsys):
    c = Client(timeout=True)
    assert invoke(c, 'hello') == 1
    assert '--job ' + ID in capsys.readouterr().err
    assert len(c.submissions) == 1


def test_stdin(monkeypatch):
    monkeypatch.setattr('sys.stdin', io.StringIO('Line one\nLine two'))
    c = Client()
    assert invoke(c, '--stdin') == 0
    assert c.submissions[0][1]['source'] == 'Line one\nLine two'


def test_conflicting_input():
    with pytest.raises(ValueError):
        invoke(Client(), '--text', 'one', 'two')
