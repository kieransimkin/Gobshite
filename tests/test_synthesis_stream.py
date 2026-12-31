"""No live radio, no actual permissions or speaker identity in fixtures."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from fractions import Fraction
import hashlib
import io
import sys
from threading import Event
from types import ModuleType, SimpleNamespace

import pytest

from gobshite import synthesis_qualification as q
from gobshite.synthesis_stream import (DecodedFrame, Interrupted, GRANT, RECEIPT,
                                       context_from_stream, decode_frames, stream_native)

URL = 'https://example.invalid/audio'
RATE = 24000


@pytest.fixture
def permission(monkeypatch):
    capture = ModuleType('gobshite.radio_capture')
    capture.stations = lambda: [{'id': 'fixture', 'name': 'Fixture radio',
                                 'url': 'https://example.invalid/station',
                                 'candidate_dialects': ['brighton'], 'local_studio': None}]
    capture.stream_url = lambda url: None if url == URL else pytest.fail('Unexpected URL')
    monkeypatch.setitem(sys.modules, 'gobshite.radio_capture', capture)
    now = datetime.now(timezone.utc)
    row = {'schema': GRANT, 'source_id': 'fixture', 'stream_reference': URL, 'programme': 'Fixture show',
           'valid_from_utc': (now - timedelta(hours=1)).isoformat(),
           'expires_utc': (now + timedelta(hours=1)).isoformat(), 'revoked': False,
           'collection_evidence_sha256': 'a'*64, 'retention_evidence_sha256': 'b'*64}
    return row


class Connection:
    def __init__(self):
        self.opened = 0
        self.closed = 0

    @contextmanager
    def open(self, url):
        assert url == URL
        self.opened += 1
        try:
            yield io.BytesIO(b'compressed fixture'*100), 'mp3'
        finally:
            self.closed += 1


def frame(index, *, rate=RATE, channels=1, pts=True):
    value = (index % 120).to_bytes(1, 'little')
    return DecodedFrame(rate, channels, value*rate*channels*2,
                        Fraction(index) if pts else None)


def run(permission, connection, decoder, on_block, **kwargs):
    options = dict(permission_provider=lambda: permission, permission_sha256=q.digest(permission),
                   programme='Fixture show', on_block=on_block, opener=connection.open,
                   decoder=decoder, core_seconds=2, context_seconds=1, max_seconds=20,
                   max_connections=1, progress=lambda _: None)
    options.update(kwargs)
    return stream_native('fixture', URL, **options)


def test_continuous_native_context_and_exact_block_ownership(permission):
    conn = Connection()
    received = []
    def decoder(reader, fmt):
        assert fmt == 'mp3'
        for index in range(7):
            reader.read(20)
            yield frame(index, channels=2)
    result = run(permission, conn, decoder, lambda *args: received.append(args))
    assert result['windows'] == 3 and result['epochs'] == 1
    assert result['discarded_tail_seconds'] == 1
    assert result['input_bytes'] == 140 and conn.opened == conn.closed == 1
    assert not result['training_eligible']
    a, b, c = [row[0] for row in received]
    assert a.session == b.session == c.session
    assert [x.core_start for x in (a,b,c)] == [0,2*RATE,4*RATE]
    assert a.slice(RATE,3*RATE) == b.slice(RATE,3*RATE)
    assert b.channels == 2 and b.rate == RATE
    for block, receipt, context in received:
        assert receipt['schema'] == RECEIPT and receipt['source'] == q.source(block)
        assert context['origin']['capture_receipt_sha256'] == q.digest(receipt)
        claims = {r['field']: r for r in context['claims']}
        assert claims['programme']['value'] == 'Fixture show'
        assert claims['broadcast-utc']['status'] == 'unknown'
        assert claims['programme-verification']['value'] == 'review-required'
        assert claims['collection-permission-sha256']['value'] == q.digest(permission)
    assert received[-1][1]['compressed_prefix_sha256'] == hashlib.sha256((b'compressed fixture'*100)[:140]).hexdigest()


@pytest.mark.parametrize('mode', ['format', 'timestamp', 'missing-pts'])
def test_discontinuity_discards_tail_and_resets_clock(permission, mode):
    received = []
    def decoder(reader, fmt):
        for i in range(4):
            yield frame(i)
        for i in range(3):
            if mode == 'format':
                yield frame(i+4, rate=44100, channels=2)
            elif mode == 'timestamp':
                yield frame(i+20)
            else:
                yield frame(i+4, pts=False)
    result = run(permission, Connection(), decoder, lambda *args: received.append(args))
    assert result['windows'] == 2 and result['epochs'] == 2 and result['clock_resets'] == 1
    assert result['discarded_tail_seconds'] == 3
    a, b = [row[0] for row in received]
    assert a.session != b.session and a.core_start == b.core_start == 0
    assert received[1][1]['epoch_reason'] != 'new-connection'
    if mode == 'format':
        assert b.rate == 44100 and b.channels == 2


def test_reconnect_resets_session_and_callback_failure_propagates(permission, monkeypatch):
    import gobshite.synthesis_stream as stream
    class NoWait(Event):
        def wait(self, timeout=None):
            return self.is_set()
    # Inject only the reconnect wait; activity's heartbeat uses its own Event.
    monkeypatch.setattr(stream, 'Event', NoWait)
    received = []
    conn = Connection()
    def decoder(reader, fmt):
        for i in range(3):
            yield frame(i)
        if conn.opened == 1:
            raise Interrupted('fixture')
    result = run(permission, conn, decoder, lambda *args: received.append(args), max_connections=2)
    assert result['interruptions'] == 1 and conn.opened == conn.closed == 2
    assert received[0][0].session != received[1][0].session
    conn = Connection()
    def fail(*args):
        raise OSError('callback failure')
    with pytest.raises(OSError, match='callback failure'):
        run(permission, conn, decoder, fail, max_connections=2)
    assert conn.opened == conn.closed == 1


def test_permission_rechecked_before_network_and_before_callback(permission):
    conn = Connection()
    with pytest.raises(PermissionError):
        run(permission, conn, lambda *_: (), lambda *_: None, permission_sha256='c'*64)
    assert conn.opened == 0
    received = []
    def decoder(reader, fmt):
        yield frame(0)
        yield frame(1)
        permission['revoked'] = True
        yield frame(2)
    with pytest.raises(PermissionError, match='revoked'):
        run(permission, conn, decoder, lambda *args: received.append(args))
    assert conn.opened == conn.closed == 1 and not received


def test_permission_revoked_during_read_not_delivered(permission):
    conn = Connection()
    def decoder(reader, fmt):
        reader.read(20)
        permission['revoked'] = True
        reader.read(20)
        yield frame(0)
    with pytest.raises(PermissionError):
        run(permission, conn, decoder, lambda *_: pytest.fail('No authorised block'))
    assert conn.opened == conn.closed == 1


def test_cancellation_byte_and_block_limits(permission):
    def decoder(reader, fmt):
        for i in range(100):
            reader.read(512)
            yield frame(i)
    conn = Connection()
    result = run(permission, conn, decoder, lambda *_: pytest.fail('No complete block'), max_bytes=1024)
    assert result['status'] == 'byte-limit' and result['input_bytes'] == 1024
    result = run(permission, conn, decoder, lambda *_: None, max_blocks=1)
    assert result['status'] == 'block-limit' and result['windows'] == 1
    stop = Event()
    result = run(permission, conn, decoder, lambda *_: stop.set(), stop=stop)
    assert result['status'] == 'cancelled' and result['windows'] == 1
    assert conn.opened == conn.closed == 3


def test_context_tampering_and_invalid_frame_rejected(permission):
    received = []
    def decoder(reader, fmt):
        for i in range(3):
            yield frame(i)
    run(permission, Connection(), decoder, lambda *args: received.append(args))
    block, receipt, _ = received[0]
    receipt['source']['pcm_sha256'] = '0'*64
    with pytest.raises(ValueError, match='does not bind'):
        context_from_stream(receipt, block)
    with pytest.raises(ValueError):
        DecodedFrame(RATE, 1, b'\x00', Fraction(0))


def test_pyav_backend_contract_with_fixture(monkeypatch):
    np = pytest.importorskip('numpy')
    layout = SimpleNamespace(name='stereo', channels=('FL','FR'))
    raw = np.arange(8, dtype=np.int16).reshape(1,8)
    item = SimpleNamespace(sample_rate=44100, layout=layout, samples=4,
                           pts=4, time_base=Fraction(1,44100), format=SimpleNamespace(name='s16'),
                           to_ndarray=lambda: raw)
    class Container:
        streams = SimpleNamespace(audio=[1])
        def __enter__(self):
            self.streams = type('Streams', (), {'audio': [1], '__len__': lambda _: 1})()
            return self
        def __exit__(self, *args):
            pass
        def decode(self, *, audio):
            assert audio == 0
            yield item
    def open_fixture(reader, **kwargs):
        assert kwargs['format'] == 'mp3' and kwargs['options']['protocol_whitelist'] == 'pipe'
        with pytest.raises(PermissionError):
            kwargs['io_open']('https://example.invalid/extra')
        return Container()
    def resampler(**kwargs):
        assert kwargs == {'format':'s16','layout':'stereo','rate':44100}
        return SimpleNamespace(resample=lambda f: [f])
    av = ModuleType('av')
    av.open = open_fixture
    av.AudioResampler = resampler
    av.error = SimpleNamespace(FFmpegError=type('FFmpegError',(Exception,),{}))
    monkeypatch.setitem(sys.modules, 'av', av)
    result = list(decode_frames(io.BytesIO(), 'mp3'))
    assert result == [DecodedFrame(44100, 2, raw.astype('<i2').tobytes(), Fraction(4,44100))]


def test_actual_pyav_mp3_if_installed(tmp_path):
    pytest.importorskip('av')
    import shutil
    import subprocess
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('Local FFmpeg unavailable')
    path = tmp_path/'fixture.mp3'
    result = subprocess.run([ffmpeg,'-nostdin','-loglevel','error','-f','lavfi','-i',
                             'sine=frequency=440:sample_rate=44100:duration=3','-ac','2',str(path)],
                            capture_output=True, timeout=20)
    if result.returncode:
        pytest.skip('Local FFmpeg MP3 encoder unavailable')
    with path.open('rb') as f:
        decoded = list(decode_frames(f,'mp3'))
    assert decoded and all((row.rate,row.channels)==(44100,2) for row in decoded)
    assert sum(row.frames for row in decoded) >= 2*44100


def test_file_grant_and_expired_or_changed_scope(tmp_path, permission):
    import json
    from gobshite.synthesis_stream import read_permission, check_permission
    path = tmp_path/'permission.json'
    path.write_text(json.dumps(permission), encoding='utf-8')
    pin = q.digest(permission)
    assert check_permission(lambda: read_permission(path), pin, 'fixture', URL, 'Fixture show') == pin
    with pytest.raises(PermissionError):
        check_permission(lambda: read_permission(path), pin, 'other', URL, 'Fixture show')
    expired = {**permission, 'expires_utc': (datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()}
    path.write_text(json.dumps(expired), encoding='utf-8')
    with pytest.raises(PermissionError, match='time window'):
        check_permission(lambda: read_permission(path), q.digest(expired), 'fixture', URL, 'Fixture show')
    path.write_text('{"revoked":false,"revoked":true}', encoding='utf-8')
    with pytest.raises(ValueError, match='Duplicate'):
        read_permission(path)
    path.write_bytes(b'x'*65537)
    with pytest.raises(ValueError, match='size'):
        read_permission(path)


def test_publisher_catalogue_bound_to_live_receipt(permission, monkeypatch):
    # Patch the exact module installed by the permission fixture, even if
    # another test previously imported the actual package attribute.
    radio_capture = sys.modules['gobshite.radio_capture']
    source = {'id':'fixture','name':'Fixture radio','url':'https://example.invalid/station',
              'kind':'community-radio','evidence':'publisher',
              'references':['https://example.invalid/station'],
              'candidate_dialects':['brighton'],'local_studio':None}
    monkeypatch.setattr(radio_capture,'stations',lambda:[source])
    received=[]
    def decoder(reader,fmt):
        for i in range(3):
            yield frame(i)
    run(permission,Connection(),decoder,lambda *args:received.append(args))
    block,receipt,context=received[0]
    assert receipt['publisher_catalogue']['catalogue_entry_sha256']==q.digest(source)
    claims={r['field']:r for r in context['claims']}
    assert claims['publisher-catalogue']['value']==receipt['publisher_catalogue']
    assert claims['publisher-catalogue']['evidence']['sha256']==q.digest(receipt)
    assert claims['programme-verification']['value']=='review-required'
    assert claims['broadcast-utc']['status']=='unknown'
