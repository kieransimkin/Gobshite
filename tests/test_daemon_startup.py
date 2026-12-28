"""Regression checks for literal listener startup and authenticated readiness."""
import socket
from types import SimpleNamespace

import pytest

from gobshite.cli import build_parser
from gobshite.client import APIError
from gobshite.daemon import ServiceServer
from gobshite.daemon_control import startup_timeout, wait_for_ready


class Clock:
    value = 0.
    def __call__(self):
        return self.value
    def sleep(self, seconds):
        self.value += seconds


class Child:
    returncode = None
    def poll(self):
        return self.returncode


READY = {'status':'ready','workspace_id':'same','lan_address':None,'lan_subnet':None}


def poll(sequence, *, timeout=2, child=None):
    clock = Clock()
    messages = []
    values = iter(sequence)
    def health():
        value = next(values, ConnectionRefusedError())
        if isinstance(value, Exception):
            raise value
        return value
    wait_for_ready(child or Child(), SimpleNamespace(health=health), 'same', None, None,
                   'synthetic.log', timeout=timeout, clock=clock, sleep=clock.sleep,
                   progress=messages.append)
    return messages


def test_literal_server_bind_never_resolves_dns(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail('Reverse DNS attempted during literal bind')
    monkeypatch.setattr(socket, 'getfqdn', unexpected)
    with ServiceServer(('127.0.0.1', 0), None) as server:
        assert server.server_name == '127.0.0.1'
        assert server.server_port == server.server_address[1] > 0


def test_startup_timeout_argument():
    parser = build_parser()
    assert parser.parse_args(['daemon-start']).startup_timeout == 60
    assert parser.parse_args(['daemon-start','--startup-timeout','120']).startup_timeout == 120
    for value in (0, 301, True, 1.5):
        with pytest.raises(ValueError):
            startup_timeout(value)


def test_ready_after_refused_and_degraded():
    messages = poll([ConnectionRefusedError(), {**READY,'status':'degraded'}, READY])
    assert 'ConnectionRefusedError' in messages[0]
    assert 'authenticated daemon ready' in messages[-1]


def test_timeout_is_bounded_and_does_not_kill_child():
    child = Child()
    with pytest.raises(RuntimeError,match='after 2s.*ConnectionRefusedError'):
        poll([],child=child)
    assert child.returncode is None


@pytest.mark.parametrize('response,match', [
    ({**READY,'workspace_id':'different'},'Different service'),
    ({**READY,'lan_address':'10.0.0.5'},'Different service'),
    ({**READY,'status':'stopping'},'stopping'),
    (APIError(401,{'private':'do not print'}),'HTTP-401'),
])
def test_incorrect_service_is_not_ready(response,match):
    with pytest.raises(RuntimeError,match=match) as exc:
        poll([response])
    assert 'do not print' not in str(exc.value)


def test_child_exit_is_reported():
    child = Child()
    child.returncode = 7
    with pytest.raises(RuntimeError,match='exited with code 7'):
        poll([READY],child=child)


@pytest.mark.parametrize('response', [TimeoutError(), ConnectionResetError(), None, {'status':'ready'}])
def test_uncertain_existing_listener_never_launches(monkeypatch, response):
    from gobshite import daemon_control as dc
    monkeypatch.setattr(dc,'valid_token',lambda _: None)
    monkeypatch.setattr(dc,'initialise_workspace',lambda _: ('root','state'))
    monkeypatch.setattr(dc,'workspace_identity',lambda _: 'same')
    def health():
        if isinstance(response, Exception):
            raise response
        return response
    monkeypatch.setattr(dc,'DaemonClient',lambda **_: SimpleNamespace(health=health))
    monkeypatch.setattr(dc,'port_is_vacant',lambda _: False)
    monkeypatch.setattr(dc.subprocess,'Popen',lambda *a,**k: pytest.fail('Unexpected child launch'))
    args = SimpleNamespace(startup_timeout=60,port=8765,lan_address=None,lan_subnet=None,workspace='root')
    with pytest.raises(RuntimeError,match='Could not confirm|Port already occupied'):
        dc.start(args)



def test_vacancy_probe_rejects_real_listener():
    from gobshite.daemon_control import port_is_vacant
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
        listener.bind(('127.0.0.1',0))
        listener.listen()
        port=listener.getsockname()[1]
        assert not port_is_vacant(port)
    assert port_is_vacant(port)


def test_ambiguous_probe_can_launch_only_after_kernel_vacancy(monkeypatch,owned_tmp):
    from gobshite import daemon_control as dc
    state=owned_tmp/'state'
    state.mkdir()
    monkeypatch.setattr(dc,'valid_token',lambda _: None)
    monkeypatch.setattr(dc,'initialise_workspace',lambda _: (owned_tmp,state))
    monkeypatch.setattr(dc,'workspace_identity',lambda _: 'same')
    def health():
        raise TimeoutError()
    monkeypatch.setattr(dc,'DaemonClient',lambda **_: SimpleNamespace(health=health))
    monkeypatch.setattr(dc,'port_is_vacant',lambda _: True)
    launches=[]
    monkeypatch.setattr(dc.subprocess,'Popen',lambda *a,**k: launches.append(a) or Child())
    monkeypatch.setattr(dc,'wait_for_ready',lambda *a,**k: None)
    args=SimpleNamespace(startup_timeout=60,port=8765,lan_address=None,lan_subnet=None,
        workspace=owned_tmp,model='fixture/model',max_tokens=32,seed=42,device='cpu',
        adapter=None,revision=None,pronunciations=None,download=False,quantize=False,
        allow_hosted=False,allow_downloads=False)
    assert dc.start(args)['status']=='ready'
    assert len(launches)==1
