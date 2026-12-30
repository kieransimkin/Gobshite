"""Bounded local discovery clips; never qualified utterances or training material."""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import time

from . import synthesis_qualification as q
from .synthesis_corpus import context_record, encoded, scoped_observations, sha_bytes, utc
from .synthesis_stream import RECEIPT, check_permission

SCHEMA = 'gobshite.synthesis-pending.v1'
FILENAME = 'discovery.sqlite'


def limits(obj):
    if not isinstance(obj, dict) or set(obj) != {'directory', 'max_clips', 'max_bytes', 'ttl_seconds'}:
        raise ValueError('Require explicit private retention limits')
    for k, lo, hi in (('max_clips', 1, 5000), ('max_bytes', 1024**2, 8*1024**3),
                      ('ttl_seconds', 60, 7*86400)):
        if type(obj[k]) is not int or not lo <= obj[k] <= hi:
            raise ValueError('Invalid discovery retention limits')
    if not isinstance(obj['directory'], str):
        raise ValueError('Require explicit private discovery directory')
    p = Path(obj['directory'])
    if not p.is_absolute() or p.resolve(strict=True) != p or not p.is_dir() or p.is_symlink() or p.is_junction():
        raise ValueError('Require a canonical existing private discovery directory')
    return p


REGION_POLICY = 'short-gap-recovery-v1'
MAX_GAP_MS = 400
MAX_GAP_PERCENT = 10


def regions(block, observation, cfg):
    """Select core-owned provisional spans, preserving raw event evidence.

    A short low-music gap may join otherwise discarded speech fragments.
    Optimise retained passing frames first, then minimise bridged frames
    and clip count. Never bridge a music/singing failure or a core boundary.
    """
    from .synthesis_schedule import screen
    screen(block, observation, cfg)
    # Each entry is a contiguous passing segment. A gap records both its
    # actual duration and whether all of its event rows passed the music gate.
    segments = []
    gap_clean = True
    for row in observation['events']['intervals']:
        a, b = max(row['start'], block.core_start), min(row['end'], block.core_end)
        if a >= b:
            continue
        scores = row['scores']
        clean = max(scores['Music'], scores['Singing']) <= cfg['max_music_score']
        passing = clean and scores['Speech'] >= cfg['min_speech_score']
        if not passing:
            gap_clean = gap_clean and clean
            continue
        if segments and segments[-1][1] == a:
            segments[-1] = (segments[-1][0], b, segments[-1][2])
        else:
            segments.append((a, b, gap_clean))
        gap_clean = True
    n = len(segments)
    # Dynamic programming over at most 100 source event rows. Every
    # candidate includes >=3 seconds of actual passing frames, <=25
    # seconds total; the 10% budget applies to the entire candidate.
    # Score tuple: passing frames, negative gap frames, negative count.
    best = [((0, 0, 0), []) for _ in range(n+1)]
    for i in range(n-1, -1, -1):
        best[i] = best[i+1]
        speech = 0
        start = segments[i][0]
        for j in range(i,n):
            a,b,clean = segments[j]
            if j>i:
                gap = a-segments[j-1][1]
                if not clean or gap*1000>MAX_GAP_MS*block.rate:
                    break
            speech += b-a
            span = b-start
            if span>25*block.rate:
                break
            gaps = span-speech
            if speech<3*block.rate or gaps*100>MAX_GAP_PERCENT*span:
                continue
            tail, ranges = best[j+1]
            score = (speech+tail[0], tail[1]-gaps, tail[2]-1)
            if score>best[i][0]:
                best[i] = (score, [(start,b), *ranges])
    return best[0][1]


class Pending:
    """Dedicated SQLite queue. No remote interface or automatic corpus promotion."""
    def __init__(self, retention, *, permission_provider, permission_sha256):
        self.path = limits(retention)/FILENAME
        self.retention = dict(retention)
        self.provider = permission_provider
        self.pin = q.sha(permission_sha256)
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Discovery registry must not be a link')
        if not self.path.exists():
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        if not self.path.is_file():
            raise ValueError('Require a regular discovery registry')
        with self.tx() as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if version == 0 and not tables:
                db.execute('CREATE TABLE binding (pin TEXT NOT NULL)')
                db.execute('INSERT INTO binding VALUES (?)', (self.pin,))
                db.execute('CREATE TABLE clips (id TEXT PRIMARY KEY, body TEXT NOT NULL, pcm BLOB NOT NULL, expires REAL NOT NULL)')
                db.execute('PRAGMA user_version=1')
            elif not ((version == 1 and tables == {'binding','clips'})
                      or (version == 2 and tables == {'binding','clips','analyses'})):
                raise ValueError('Unknown discovery registry schema')
            if [r[0] for r in db.execute('SELECT pin FROM binding')] != [self.pin]:
                raise PermissionError('Discovery registry belongs to another collection grant')
            if version in (0, 1):
                db.execute('CREATE TABLE analyses (clip_id TEXT PRIMARY KEY REFERENCES clips(id) ON DELETE CASCADE, pin TEXT NOT NULL, body TEXT NOT NULL, sha256 TEXT NOT NULL)')
                db.execute('PRAGMA user_version=2')
            # Non-unique index: existing duplicate records remain intact.
            db.execute("""CREATE INDEX IF NOT EXISTS discovery_pcm_format_idx ON clips (
                json_extract(body,'$.pcm_sha256'), json_extract(body,'$.source.rate'),
                json_extract(body,'$.source.channels'))""")

    @contextmanager
    def tx(self):
        if self.path.is_symlink() or self.path.is_junction() or not self.path.is_file():
            raise ValueError('Invalid discovery registry location')
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            if db.execute('PRAGMA journal_mode').fetchone()[0] != 'delete':
                raise ValueError('Require rollback-journal discovery registry')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA secure_delete=ON')
            db.execute('BEGIN IMMEDIATE')
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def active(self):
        grant = self.provider()
        if not isinstance(grant, dict):
            raise PermissionError('Missing live collection grant')
        check_permission(self.provider, self.pin, grant.get('source_id'), grant.get('stream_reference'), grant.get('programme'))
        if q.digest(grant) != self.pin:
            raise PermissionError('Collection grant changed')
        return grant

    def purge_expired(self):
        """Local maintenance; no permission required to delete owned expired rows."""
        with self.tx() as db:
            return db.execute('DELETE FROM clips WHERE expires <= ?', (time.time(),)).rowcount

    def discard_all(self):
        """Explicit local deletion on revocation or changed permission; never exports."""
        with self.tx() as db:
            return db.execute('DELETE FROM clips').rowcount

    def capacity(self):
        """Return conservative capture-room and analysis-backlog flags.

        PCM minimum excludes metadata; normal transactional storage limits
        still apply. No analysis can fit when the byte budget is exhausted.
        """
        self.active()
        self.purge_expired()
        with self.tx() as db:
            count, used = db.execute('SELECT count(*), COALESCE(sum(length(pcm)+length(CAST(body AS BLOB))),0) FROM clips').fetchone()
            used += db.execute('SELECT COALESCE(sum(length(CAST(body AS BLOB))),0) FROM analyses').fetchone()[0]
            capture_room = (count < self.retention['max_clips']
                            and used+3*24000*2 <= self.retention['max_bytes'])
            backlog = (used < self.retention['max_bytes'] and db.execute(
                'SELECT 1 FROM clips LEFT JOIN analyses ON clips.id=analyses.clip_id WHERE analyses.clip_id IS NULL LIMIT 1'
            ).fetchone() is not None)
            self.active()
        return capture_room, backlog

    def stage(self, block, receipt, context, observation, cfg):
        grant = self.active()
        if (receipt.get('schema') != RECEIPT or receipt.get('source') != q.source(block)
                or receipt.get('collection_permission_sha256') != self.pin
                or receipt.get('training_eligible') is not False
                or any(receipt.get(k) != grant[k] for k in ('source_id','stream_reference','programme'))):
            raise ValueError('Discovery receipt does not bind the permitted native block')
        if (observation.get('schema') != 'gobshite.synthesis-acoustic-evidence.v1'
                or any(observation.get(k) != getattr(block,k) for k in ('rate','channels','core_start','core_end'))):
            raise ValueError('Observation does not bind the native format and core')
        context = context_record(context, block.start, block.end)
        if (context['origin']['capture_receipt_sha256'] != q.digest(receipt)
                or context['origin']['source_id'] != grant['source_id']
                or context['origin']['publisher'] != receipt.get('publisher')
                or context['origin']['reference'] != receipt.get('source_reference')
                or context['origin']['received_utc'] != utc(receipt['received_utc'])):
            raise ValueError('Discovery context differs from source receipt')
        candidates = regions(block, observation, cfg) if block.rate >= 24000 else []
        self.purge_expired()
        expiry = min(time.time()+self.retention['ttl_seconds'],
                     datetime.fromisoformat(utc(grant['expires_utc'])).timestamp())
        retained = 0
        with self.tx() as db:
            count, used = db.execute('SELECT count(*), COALESCE(sum(length(pcm)+length(CAST(body AS BLOB))),0) FROM clips').fetchone()
            used += db.execute('SELECT COALESCE(sum(length(CAST(body AS BLOB))),0) FROM analyses').fetchone()[0]
            for a,b in candidates:
                pcm = block.slice(a,b)
                pcm_pin = sha_bytes(pcm)
                # Deduplicate only identical PCM in the same native format
                # and current permission-bound spool. Never extend expiry,
                # discard existing rows or merge separate grant evidence.
                duplicates = db.execute("""SELECT id,body,pcm FROM clips
                    WHERE json_extract(body,'$.pcm_sha256')=?
                    AND json_extract(body,'$.source.rate')=?
                    AND json_extract(body,'$.source.channels')=?
                    AND expires>? LIMIT 1""",
                    (pcm_pin,block.rate,block.channels,time.time())).fetchone()
                if duplicates is not None:
                    old = json.loads(duplicates['body'])
                    if (q.digest(old)!=duplicates['id'] or old['collection_permission_sha256']!=self.pin
                            or duplicates['pcm']!=pcm):
                        raise ValueError('Discovery duplicate identity differs')
                    continue
                body = {'schema': SCHEMA, 'source': q.source(block), 'start': a, 'end': b,
                        'pcm_sha256': pcm_pin, 'capture': receipt,
                        'context': {**context, 'claims': [r for r in context['claims']
                                    if r['interval'] is None or a <= r['interval'][0] < r['interval'][1] <= b]},
                        'observations': scoped_observations(observation,a,b),
                        'collection_permission_sha256': self.pin,
                        'screen': {**{k:cfg[k] for k in ('event_model_fingerprint','min_speech_score','max_music_score')},
                                   'region_policy': REGION_POLICY, 'max_gap_ms': MAX_GAP_MS,
                                   'max_gap_percent': MAX_GAP_PERCENT},
                        'review': 'pending-discovery', 'training_eligible': False}
                raw = encoded(body)
                size = len(raw.encode())+len(pcm)
                key = q.digest(body)
                if db.execute('SELECT 1 FROM clips WHERE id=?', (key,)).fetchone():
                    continue  # Never extend the original expiry.
                if count >= self.retention['max_clips']:
                    break
                if used+size > self.retention['max_bytes']:
                    continue  # A later smaller candidate may still fit.
                self.active()
                db.execute('INSERT INTO clips VALUES(?,?,?,?)', (key,raw,pcm,expiry))
                count += 1
                used += size
                retained += 1
            self.active()
            if time.time() >= expiry:
                raise PermissionError('Retention expired before commit')
        return retained

    def pending(self, *, limit=100):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('Bound discovery review listing')
        self.active()
        self.purge_expired()
        with self.tx() as db:
            return [r[0] for r in db.execute('SELECT id FROM clips WHERE expires>? ORDER BY expires,id LIMIT ?', (time.time(),limit))]

    def _read(self, db, key):
        row = db.execute('SELECT * FROM clips WHERE id=? AND expires>?', (key,time.time())).fetchone()
        if row is None:
            raise ValueError('Discovery clip missing or expired')
        body = json.loads(row['body'])
        if (q.digest(body) != key or sha_bytes(row['pcm']) != body['pcm_sha256']
                or body['collection_permission_sha256'] != self.pin or body['training_eligible'] is not False):
            raise ValueError('Discovery clip changed')
        self.active()
        if time.time() >= row['expires']:
            raise PermissionError('Discovery clip expired')
        return body, row['pcm'], row['expires']

    def inspect(self, key):
        q.sha(key)
        self.active()
        self.purge_expired()
        with self.tx() as db:
            return self._read(db, key)

    def discard(self, key):
        q.sha(key)
        with self.tx() as db:
            return db.execute('DELETE FROM clips WHERE id=?', (key,)).rowcount == 1
