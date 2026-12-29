"""Bounded continuous radio reception for native speech corpus collection.

Host-local only. A collection grant is not speaker consent or a synthesis
training grant. No permanent raw broadcast archive, model calls or auto-review.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import sys
from threading import Event
import time
from uuid import uuid4

from . import synthesis_qualification as q
from .synthesis_audio import NativeBuffer, _format, activity
from .synthesis_corpus import context_record, text, utc

GRANT = 'gobshite.synthesis-stream-permission.v1'
RECEIPT = 'gobshite.synthesis-stream-block.v1'
FORMATS = ('mp3', 'aac', 'ogg')


class Interrupted(Exception):
    """A connection or decoder failed; never bridge its unfinished audio."""


class _Stop(Exception):
    """A bounded collection run has reached a stop condition."""


def read_permission(path):
    """Read the current small private host grant; callers pin its expected digest."""
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or path.is_junction() or not path.is_file():
        raise PermissionError('Require a regular absolute private stream grant')
    with path.open('rb') as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError('Stream grant exceeds size limit')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate stream grant field')
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=unique)


def check_permission(provider, expected, source_id, url, programme):
    """Re-read an explicit source/window grant; changed or revoked pins fail closed."""
    q.sha(expected)
    row = provider()
    keys = {'schema', 'source_id', 'stream_reference', 'programme', 'valid_from_utc',
            'expires_utc', 'collection_evidence_sha256', 'retention_evidence_sha256', 'revoked'}
    if (not isinstance(row, dict) or set(row) != keys or row['schema'] != GRANT
            or row['source_id'] != source_id or row['stream_reference'] != url
            or row['programme'] != programme or row['revoked'] is not False
            or q.digest(row) != expected):
        raise PermissionError('Stream collection grant changed, revoked or out of scope')
    for key in ('collection_evidence_sha256', 'retention_evidence_sha256'):
        q.sha(row[key])
    first = datetime.fromisoformat(utc(row['valid_from_utc']))
    last = datetime.fromisoformat(utc(row['expires_utc']))
    if not first <= datetime.now(timezone.utc) < last:
        raise PermissionError('Stream collection permission is outside its authorised time window')
    return expected


@dataclass(frozen=True)
class DecodedFrame:
    rate: int
    channels: int
    pcm: bytes
    pts: Fraction | None  # Decoder-relative presentation seconds, not broadcast time.

    def __post_init__(self):
        width = _format(self.rate, self.channels)
        if (not isinstance(self.pcm, bytes) or not self.pcm or len(self.pcm) % width
                or len(self.pcm) > self.rate * width
                or (self.pts is not None and not isinstance(self.pts, Fraction))):
            raise ValueError('Invalid bounded native decoded audio frame')

    @property
    def frames(self):
        return len(self.pcm) // (2 * self.channels)


class _Reader:
    """Only bounded reads from an already authorised pinned HTTPS response."""
    def __init__(self, response, guard, stats, max_bytes):
        self.response, self.guard, self.stats, self.max_bytes = response, guard, stats, max_bytes
        self.prefix = hashlib.sha256()
        self.bytes = 0

    def readable(self):
        return True

    def seekable(self):
        return False

    def read(self, size):
        self.guard()
        if type(size) is not int or not 0 <= size <= 1024**2:
            raise ValueError('Unbounded decoder read refused')
        if size == 0:
            return b''
        remaining = self.max_bytes - self.stats['input_bytes']
        if remaining <= 0:
            raise _Stop('byte-limit')
        data = self.response.read1(min(size, remaining))
        if not isinstance(data, bytes) or len(data) > min(size, remaining):
            raise ValueError('Invalid stream input')
        self.guard()
        self.bytes += len(data)
        self.stats['input_bytes'] += len(data)
        self.prefix.update(data)
        return data


def decode_frames(reader, fmt):
    """Local PyAV decode; PCM16 conversion only, no fixed-rate audio filter.

    Every decoded frame supplies its own rate/layout. Never give FFmpeg the
    remote URL or allow opening an external resource from a demuxed input.
    """
    import av
    import numpy as np

    def refuse_io(*args, **kwargs):
        raise PermissionError('External decoder IO refused')

    if fmt not in FORMATS:
        raise ValueError('Unsupported elementary audio format')
    try:
        with av.open(reader, mode='r', format=fmt, buffer_size=32768,
                     options={'protocol_whitelist': 'pipe'}, io_open=refuse_io) as container:
            if len(container.streams.audio) != 1 or len(container.streams) != 1:
                raise ValueError('Require exactly one elementary audio stream')
            for frame in container.decode(audio=0):
                if getattr(frame, 'is_corrupt', False):
                    raise Interrupted('corrupt-frame')
                rate = frame.sample_rate
                layout = frame.layout.name
                channels = len(frame.layout.channels)
                _format(rate, channels)
                if (layout, channels) not in (('mono', 1), ('stereo', 2)) or not 0 < frame.samples <= rate:
                    raise ValueError('Unsupported native channel layout or frame size')
                pts = (None if frame.pts is None or not frame.time_base
                       else Fraction(frame.pts) * Fraction(frame.time_base))
                # Equal-rate, equal-layout conversion only. A fresh converter
                # prevents retained state from joining discontinuous frames.
                converter = av.AudioResampler(format='s16', layout=layout, rate=rate)
                parts = []
                samples = 0
                for out in converter.resample(frame):
                    if out.sample_rate != rate or out.layout.name != layout or out.format.name != 's16':
                        raise ValueError('Decoder changed native audio format')
                    array = out.to_ndarray()
                    if array.dtype.kind != 'i' or array.dtype.itemsize != 2 or array.size != out.samples * channels:
                        raise ValueError('Unexpected native PCM conversion result')
                    parts.append(np.asarray(array, dtype='<i2').tobytes(order='C'))
                    samples += out.samples
                if samples != frame.samples:
                    raise ValueError('PCM conversion changed native frame count')
                yield DecodedFrame(rate, channels, b''.join(parts), pts)
    except av.error.FFmpegError as exc:
        # The caller rechecks the grant/deadline before any retry; no raw
        # upstream error (potentially containing private metadata) is logged.
        raise Interrupted('decoder-error') from exc


def context_from_stream(receipt, block):
    """Bind live receipt context to the exact block, not a fabricated final file hash."""
    if (not isinstance(receipt, dict) or receipt.get('schema') != RECEIPT
            or receipt.get('source') != q.source(block) or receipt.get('training_eligible') is not False):
        raise ValueError('Live receipt does not bind native source block')
    for key in ('collection_permission_sha256', 'compressed_prefix_sha256'):
        q.sha(receipt[key])
    from .radio_capture import stream_url
    stream_url(receipt['stream_reference'])
    stamp = utc(receipt['received_utc'])
    origin = {'source_id': receipt['source_id'], 'source_kind': 'radio',
              'publisher': receipt['publisher'], 'reference': receipt['source_reference'],
              'received_utc': stamp, 'capture_receipt_sha256': q.digest(receipt)}
    values = {'programme': receipt['programme'], 'stream-reference': receipt['stream_reference'],
              'candidate-dialects': receipt['candidate_dialects'], 'local-studio': receipt['local_studio'],
              'capture-started-utc': receipt['epoch_started_utc'], 'capture-ended-utc': stamp,
              'broadcast-utc': None, 'input-format': receipt['input_format'],
              'decoder': receipt['decoder'], 'decoded-clock': receipt['clock'],
              'connection-index': receipt['connection_index'], 'epoch-reason': receipt['epoch_reason'],
              'compressed-prefix-bytes': receipt['compressed_prefix_bytes'],
              'compressed-prefix-sha256': receipt['compressed_prefix_sha256'],
              'collection-permission-sha256': receipt['collection_permission_sha256']}
    rows = [{'field': key, 'value': value, 'status': 'unknown' if value is None else 'operator-reported',
             'evidence': {'reference': 'Live native block receipt (compressed prefix includes decoder read-ahead)',
                          'sha256': origin['capture_receipt_sha256']}, 'interval': None}
            for key, value in values.items()]
    catalogue = receipt.get('publisher_catalogue')
    if catalogue is not None:
        rows.append({'field':'publisher-catalogue','value':catalogue,
                     'status':'publisher-reported',
                     'evidence':{'reference':'Bundled publisher source catalogue snapshot',
                                 'sha256':origin['capture_receipt_sha256']},'interval':None})
    for field, key in (('published-programme-lead','published_programme'),
                       ('stream-station-metadata','station_metadata')):
        if receipt.get(key):
            rows.append({'field':field,'value':receipt[key],'status':'publisher-reported',
                         'evidence':{'reference':'Receipt-bound publisher schedule or stream header',
                                     'sha256':origin['capture_receipt_sha256']},'interval':None})
    lead = receipt.get('published_programme') or {}
    from .synthesis_programme_schedule import FORMATS
    from .synthesis_discovery_priority import LEADS
    if (lead.get('status') in LEADS and lead.get('broadcast_identity_verified') is False
            and (lead.get('programme') or {}).get('format') in FORMATS):
        rows.append({'field':'conversation-context','value':lead['programme']['format'],
                     'status':'publisher-reported',
                     'evidence':{'reference':'Scheduled programme format; clip-level context unverified',
                                 'sha256':origin['capture_receipt_sha256']},'interval':None})
    rows.append({'field':'programme-verification','value':'review-required',
                 'status':'operator-reported',
                 'evidence':{'reference':'Configured programme is not verified live broadcast metadata',
                             'sha256':origin['capture_receipt_sha256']},'interval':None})
    return context_record({'origin': origin, 'claims': rows}, block.start, block.end)


def _connection(source, url, programme, pin, opener, decoder, guard, stats,
                max_bytes, core_seconds, context_seconds, decoder_identity, programme_schedule=None):
    """One connection, potentially several clock epochs, with no disk archive."""
    from .synthesis_ingestion_evidence import catalogue_context
    publisher_catalogue = catalogue_context(source)
    from .synthesis_programme_schedule import match, response_metadata
    buffer = None
    previous = None
    epoch_started = None
    epoch_reason = 'new-connection'
    try:
        with opener(url) as (response, fmt):
            guard()
            if fmt not in FORMATS:
                raise ValueError('Unsupported direct stream format')
            station_metadata = response_metadata(response)
            reader = _Reader(response, guard, stats, max_bytes)
            with closing(iter(decoder(reader, fmt))) as decoded:
                while True:
                    guard()
                    try:
                        frame = next(decoded)
                    except StopIteration:
                        return
                    guard()
                    if not isinstance(frame, DecodedFrame):
                        raise ValueError('Invalid decoded frame contract')
                    reason = None
                    if previous is not None:
                        if (frame.rate, frame.channels) != (previous.rate, previous.channels):
                            reason = 'format-change'
                        elif (frame.pts is None) != (previous.pts is None):
                            reason = 'timestamp-availability-change'
                        elif frame.pts is not None:
                            expected = previous.pts + Fraction(previous.frames, previous.rate)
                            if abs(frame.pts - expected) > Fraction(2, frame.rate):
                                reason = 'timestamp-discontinuity'
                    if reason is not None:
                        stats['discarded_tail_seconds'] += Fraction(buffer.uncommitted_frames, buffer.rate)
                        buffer = None
                        stats['clock_resets'] += 1
                        epoch_reason = reason
                    if buffer is None:
                        buffer = NativeBuffer(uuid4().hex, frame.rate, frame.channels,
                                              core_seconds=core_seconds, context_seconds=context_seconds)
                        stats['epochs'] += 1
                        epoch_started = datetime.now(timezone.utc).isoformat()
                    buffer.append(frame.pcm, start_frame=buffer.next_input)
                    previous = frame
                    while True:
                        guard()
                        block = buffer.pop_ready()
                        if block is None:
                            break
                        receipt = {'schema': RECEIPT, 'source': q.source(block), 'source_id': source['id'],
                                   'publisher': source['name'], 'source_reference': source['url'],
                                   'stream_reference': url, 'programme': programme,
                                   'candidate_dialects': source.get('candidate_dialects', []),
                                   'local_studio': source.get('local_studio'), 'epoch_started_utc': epoch_started,
                                   'received_utc': datetime.now(timezone.utc).isoformat(), 'input_format': fmt,
                                   'decoder': decoder_identity, 'connection_index': stats['connections'],
                                   'epoch_reason': epoch_reason,
                                   'clock': 'decoded-frame-count; decoder PTS checked' if frame.pts is not None else
                                            'decoded-frame-count; timestamps unavailable',
                                   'compressed_prefix_bytes': reader.bytes, 'compressed_prefix_sha256': reader.prefix.hexdigest(),
                                   'collection_permission_sha256': pin, 'training_eligible': False}
                        if publisher_catalogue is not None:
                            receipt['publisher_catalogue'] = publisher_catalogue
                        if station_metadata:
                            receipt['station_metadata'] = station_metadata
                        if programme_schedule is not None:
                            receipt['published_programme'] = match(programme_schedule,source['id'],
                                receipt['received_utc'],programme)
                        yield block, receipt
    except PermissionError:
        raise
    except (OSError, HTTPException) as exc:
        raise Interrupted('connection-error') from exc
    finally:
        if buffer is not None:
            stats['discarded_tail_seconds'] += Fraction(buffer.uncommitted_frames, buffer.rate)


def stream_native(source_id, url, *, permission_provider, permission_sha256, on_block,
                  programme=None, max_seconds=900, max_connections=3, max_blocks=100,
                  max_bytes=256*1024**2, core_seconds=20, context_seconds=2, stop=None,
                  opener=None, decoder=None, progress=None, programme_schedule=None):
    """Collect a bounded run of native blocks; synchronous callback backpressure.

    `on_block(block, receipt, context)` is a trusted local callback. It may
    analyse the block or stage separately permissioned/reviewed candidates.
    It must not archive raw blocks. Callback failures propagate, never retry
    as if they were network failures. No thread or schedule is started here.
    """
    from .radio_capture import stations, stream_url

    if (not callable(permission_provider) or not callable(on_block)
            or any(type(v) is not int for v in (max_seconds, max_connections, max_blocks, max_bytes, core_seconds, context_seconds))
            or not 1 <= max_seconds <= 3600 or not 1 <= max_connections <= 20 or not 1 <= max_blocks <= 500
            or not 1024 <= max_bytes <= 1024**3 or not 1 <= core_seconds <= 30 or not 1 <= context_seconds <= 5):
        raise ValueError('Invalid bounded continuous collection policy')
    if programme is not None:
        text(programme, 300)
    stream_url(url)
    source = next((s for s in stations() if s['id'] == source_id), None)
    if source is None:
        raise ValueError('Choose a documented radio source')
    # Validate before importing an optional decoder or opening the network.
    check_permission(permission_provider, permission_sha256, source_id, url, programme)
    if programme_schedule is not None:
        from .synthesis_programme_schedule import validate
        validate(programme_schedule,source_id)
    if opener is None:
        from .radio_monitor import open_stream as opener
    if decoder is None:
        import av
        decoder = decode_frames
        decoder_identity = f'pyav-{av.__version__}'
    else:
        decoder_identity = 'operator-supplied-decoder'
    stop = stop if stop is not None else Event()
    if not isinstance(stop, Event):
        raise ValueError('Use a threading.Event for cancellation')
    emit = progress or (lambda msg: print(msg, file=sys.stderr, flush=True))
    deadline = time.monotonic() + max_seconds
    stats = {'connections': 0, 'epochs': 0, 'clock_resets': 0, 'windows': 0,
             'input_bytes': 0, 'discarded_tail_seconds': Fraction(0), 'interruptions': 0}

    def guard():
        if stop.is_set():
            raise _Stop('cancelled')
        if time.monotonic() >= deadline:
            raise _Stop('time-limit')
        if stats['windows'] >= max_blocks:
            raise _Stop('block-limit')
        check_permission(permission_provider, permission_sha256, source_id, url, programme)

    status = 'connection-limit'
    with activity('Receiving bounded continuous native audio', progress):
        try:
            while stats['connections'] < max_connections:
                guard()
                stats['connections'] += 1
                with closing(_connection(source, url, programme, permission_sha256, opener, decoder, guard,
                                         stats, max_bytes, core_seconds, context_seconds, decoder_identity, programme_schedule)) as stream:
                    while True:
                        guard()
                        try:
                            block, receipt = next(stream)
                        except StopIteration:
                            break
                        except Interrupted:
                            guard()  # A wrapped decoder error must not hide revocation or expiry.
                            if stats['input_bytes'] >= max_bytes:
                                raise _Stop('byte-limit')
                            stats['interruptions'] += 1
                            break
                        guard()
                        on_block(block, receipt, context_from_stream(receipt, block))
                        stats['windows'] += 1
                        emit(f'gobshite: native stream windows processed: {stats["windows"]}')
                if stats['connections'] < max_connections:
                    guard()
                    stop.wait(min(2**min(stats['connections']-1, 5), max(0., deadline-time.monotonic())))
        except _Stop as exc:
            status = str(exc)
    return {**stats, 'discarded_tail_seconds': float(stats['discarded_tail_seconds']),
            'status': status, 'training_eligible': False}
