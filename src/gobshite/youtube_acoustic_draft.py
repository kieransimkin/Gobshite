"""Private human acoustic observations; never qualified quality or admission."""
from contextlib import closing
import json
import sqlite3

from . import youtube_audio as audio
from . import youtube_review_disposition as disposition
from . import youtube_review_draft as drafts

SCHEMA = 'gobshite.youtube-acoustic-draft.v1'
MAX_INTERVALS = 12
FIELDS = {'background', 'overlap', 'music', 'clipping', 'clarity'}
OPTIONS = {
    'background': ('clean', 'noise-present', 'uncertain'),
    'overlap': ('absent', 'present', 'uncertain'),
    'music': ('absent', 'present', 'uncertain'),
    'clipping': ('not-audible', 'audible', 'uncertain'),
    'clarity': ('clear', 'impaired', 'uncertain'),
}


def validate_intervals(intervals, confirmed, frames):
    if (type(frames) is not int or frames < 1 or type(confirmed) is not bool
            or not isinstance(intervals, list) or len(intervals) > MAX_INTERVALS
            or (confirmed and not intervals)):
        raise ValueError('Invalid acoustic draft')
    previous = 0
    for row in intervals:
        if not isinstance(row, dict) or set(row) != FIELDS | {'start', 'end'}:
            raise ValueError('Invalid acoustic interval')
        start, end = row['start'], row['end']
        if (type(start) is not int or type(end) is not int
                or not previous <= start < end <= frames):
            raise ValueError('Require ordered nonoverlapping native intervals')
        previous = end
        for field, options in OPTIONS.items():
            value = row[field]
            if value is None and not confirmed:
                continue
            if not isinstance(value, str) or value not in options:
                raise ValueError('Require explicit listening observation')
    return intervals


def _read(db, bound):
    if not drafts._table(db, 'acoustic_drafts'):
        return None
    row = db.execute('SELECT body, sha256 FROM acoustic_drafts WHERE item_id=?',
                     (bound['item_id'],)).fetchone()
    if row is None:
        return None
    record = json.loads(row[0])
    if (not isinstance(record, dict) or set(record) != {
            'schema', 'binding', 'revision', 'intervals',
            'human_confirmation_declared', 'training_authorized'}
            or record['schema'] != SCHEMA or record['binding'] != bound
            or record['training_authorized'] is not False
            or type(record['revision']) is not int or record['revision'] < 1
            or audio.digest(record) != row[1]):
        raise ValueError('Acoustic draft changed')
    validate_intervals(record['intervals'], record['human_confirmation_declared'], bound['frames'])
    return dict(record=record, draft_sha256=row[1])


def load(root, bound, guard):
    path = disposition.database(root)
    if not path.exists():
        guard()
        return None
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=5)) as db:
        db.execute('BEGIN')
        drafts._open_item(db, bound)
        result = _read(db, bound)
        guard()
        return result


def save(root, bound, intervals, confirmed, expected, guard):
    if expected is not None:
        disposition.pin(expected)
    validate_intervals(intervals, confirmed, bound['frames'])
    path = disposition.database(root)
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            drafts._open_item(db, bound)
            old = _read(db, bound)
            guard()
            if (old is not None and old['record']['intervals'] == intervals
                    and old['record']['human_confirmation_declared'] is confirmed):
                db.commit()
                return old
            if expected != (old['draft_sha256'] if old else None):
                raise ValueError('Acoustic draft revision conflict')
            record = dict(schema=SCHEMA, binding=bound,
                          revision=old['record']['revision']+1 if old else 1,
                          intervals=intervals, human_confirmation_declared=confirmed,
                          training_authorized=False)
            pin = audio.digest(record)
            body = json.dumps(record, sort_keys=True, allow_nan=False)
            db.execute('CREATE TABLE IF NOT EXISTS acoustic_drafts (item_id TEXT PRIMARY KEY, body TEXT NOT NULL, sha256 TEXT NOT NULL)')
            db.execute('INSERT INTO acoustic_drafts VALUES(?,?,?) ON CONFLICT(item_id) DO UPDATE SET body=excluded.body,sha256=excluded.sha256',
                       (bound['item_id'], body, pin))
            db.commit()
            return dict(record=record, draft_sha256=pin)
        except BaseException:
            db.rollback()
            raise
