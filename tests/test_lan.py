"""Explicit private-address listener and shared loopback service."""
import http.client
import json
import socket
import threading

import pytest

from gobshite.client import APIError, DaemonClient
from gobshite.daemon import lan_config, make_server, Lease
from test_daemon import TOKEN, done


def test_lan_config():
    assert lan_config() == (None,None)
    assert lan_config('192.168.1.42') == ('192.168.1.42','192.168.1.0/24')
    assert lan_config('10.0.0.5','10.0.0.0/28') == ('10.0.0.5','10.0.0.0/28')
    for ip,cidr in [(None,'192.168.1.0/24'),('0.0.0.0',None),('8.8.8.8',None),('127.0.0.1',None),('192.168.1.0',None),('192.168.1.255',None),('192.168.1.42','192.168.2.0/24'),('192.168.1.42','0.0.0.0/0'),('192.168.1.42','192.168.1.42/24'),('localhost',None)]:
        with pytest.raises(ValueError):
            lan_config(ip,cidr)
    for host in ('8.8.8.8','example.org','0.0.0.0'):
        with pytest.raises(ValueError): DaemonClient(host=host,token=TOKEN)


def private_interface():
    candidates=[]
    try:
        candidates.extend(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    # UDP connect selects a route, but sends no packet.
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            s.connect(('192.0.2.1',9)); candidates.append(s.getsockname()[0])
    except OSError:
        pass
    for address in candidates:
        try:
            lan_config(address)
            with socket.socket() as s: s.bind((address,0))
            return address
        except (OSError,ValueError):
            pass
    pytest.skip('No bindable RFC1918 IPv4 interface')


def test_real_dual_listener(owned_tmp):
    address=private_interface()
    server=make_server(owned_tmp,token=TOKEN,port=0,lan_address=address)
    thread=threading.Thread(target=server.serve_forever);thread.start()
    try:
        local=DaemonClient(port=server.server_port,token=TOKEN)
        remote=DaemonClient(host=address,port=server.server_port,token=TOKEN)
        assert local.health()==remote.health()
        assert local.health()['local_only'] is False
        assert remote.health()['lan_address']==address
        job=remote.submit('styles');assert local.wait(job['id'],timeout=15,interval=.05)['status']=='succeeded'
        assert local.result(job['id'])==remote.result(job['id'])
        with pytest.raises(APIError) as e: DaemonClient(host=address,port=server.server_port,token='x'*40).health()
        assert e.value.status==401
        for extra in ({'Host':'127.0.0.1:'+str(server.server_port)},{'Origin':'https://example.org'}):
            conn=http.client.HTTPConnection(address,server.server_port,timeout=3)
            try:
                conn.request('GET','/health',headers={'Authorization':'Bearer '+TOKEN,**extra})
                response=conn.getresponse();assert response.status==403;response.read()
            finally:conn.close()
        assert not server.secondary.verify_request(None,('8.8.8.8',12345))
        assert not server.verify_request(None,(address,12345))
        assert server.secondary.verify_request(None,(address,12345))
        assert remote.shutdown()['status']=='stopping'
        thread.join(10); assert not thread.is_alive()
    finally:
        if thread.is_alive():server.shutdown();thread.join(10)
        server.server_close();server.service.close()
    with Lease(owned_tmp/'.gobshite'/'daemon.lock'):pass


def test_existing_linux_config_and_lan_opt_in(owned_tmp):
    import sys
    if sys.platform!='linux':pytest.skip('Linux deployment')
    from test_linux_services import setup,edit_json
    from gobshite.linux_service import rest_args,write_atomic
    config,data,_=setup(owned_tmp)
    p=config/'rest.json';old=json.loads(p.read_text());old.pop('lan_address');old.pop('lan_subnet');write_atomic(p,json.dumps(old))
    assert not any(a.startswith('--lan-') for a in rest_args(config,data)[0])
    edit_json(p,lan_address='192.168.1.42')
    args,_,_=rest_args(config,data)
    assert '--lan-address=192.168.1.42' in args and '--lan-subnet=192.168.1.0/24' in args
    edit_json(p,lan_subnet='0.0.0.0/0')
    with pytest.raises(ValueError):rest_args(config,data)
