"""Private, revision-checked transcript drafts, not corpus review evidence."""
from contextlib import closing
import json
import re
import sqlite3
import unicodedata

from . import youtube_audio as audio
from . import youtube_review_disposition as disposition

SCHEMA = 'gobshite.youtube-transcript-draft.v1'
MAX_BODY = 256 * 1024
MAX_WORDS = 300
MAX_WORD_LENGTH = 120


def validate_rows(rows, confirmed, frames):
    """Allow incomplete work, but never certify invalid alignment."""
    if (type(frames) is not int or frames < 1 or type(confirmed) is not bool
            or not isinstance(rows, list) or not 1 <= len(rows) <= MAX_WORDS):
        raise ValueError('Invalid transcript draft')
    previous = 0
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'text', 'start', 'end'}:
            raise ValueError('Invalid draft row')
        text, start, end = (row[k] for k in ('text', 'start', 'end'))
        if (not isinstance(text, str) or len(text.encode('utf-16-le')) > 2 * MAX_WORD_LENGTH
                or any(unicodedata.category(c) == 'Cc' for c in text)
                or any(not isinstance(v, str) or len(v) > 12
                       or (v and not re.fullmatch(r'[0-9]+', v)) for v in (start, end))):
            raise ValueError('Invalid draft fields')
        if confirmed:
            word = text.strip()
            if (not word or any(c.isspace() for c in word) or not start or not end
                    or not previous <= int(start) < int(end) <= frames):
                raise ValueError('Confirmation requires complete ordered word alignment')
            previous = int(end)
    return rows


def binding(item, prepared, observation, frames, source_start):
    if (type(frames) is not int or frames < 1 or type(source_start) is not int
            or not 0 <= source_start <= source_start + frames <= 2**53-1):
        raise ValueError('Invalid native candidate clock')
    return dict(item_id=disposition.pin(item), prepared_sha256=disposition.pin(prepared),
                observation_sha256=disposition.pin(observation),
                frames=frames, source_start=source_start)


def _table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _open_item(db, bound):
    key = bound['item_id']
    if _table(db, 'dispositions') and disposition.read(db, key, bound['prepared_sha256']) is not None:
        raise PermissionError('Review already disposed')
    if _table(db, 'intents') and db.execute('SELECT 1 FROM intents WHERE item_id=?', (key,)).fetchone():
        raise PermissionError('Review disposition unresolved')


def _read(db, bound):
    if not _table(db, 'transcript_drafts'):
        return None
    row = db.execute('SELECT body, sha256 FROM transcript_drafts WHERE item_id=?', (bound['item_id'],)).fetchone()
    if row is None:
        return None
    record = json.loads(row[0])
    if (not isinstance(record, dict) or set(record) != {'schema', 'binding', 'revision', 'rows',
            'human_confirmation_declared', 'training_authorized'} or record['schema'] != SCHEMA
            or record['binding'] != bound or record['training_authorized'] is not False
            or type(record['revision']) is not int or record['revision'] < 1
            or audio.digest(record) != row[1]):
        raise ValueError('Draft record changed')
    validate_rows(record['rows'], record['human_confirmation_declared'], bound['frames'])
    return dict(record=record, draft_sha256=row[1])


def load(root, bound, guard):
    """Read without creating a database; source permission is checked even if empty."""
    path = disposition.database(root)
    if not path.exists():
        guard()
        return None
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=5)) as db:
        db.execute('BEGIN')
        _open_item(db, bound)
        result = _read(db, bound)
        guard()
        return result


def save(root, bound, rows, confirmed, expected, guard):
    """Latest draft only; same-content retries are idempotent, stale edits conflict."""
    if expected is not None:
        disposition.pin(expected)
    validate_rows(rows, confirmed, bound['frames'])
    path = disposition.database(root)
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            _open_item(db, bound)
            old = _read(db, bound)
            guard()
            if old is not None and old['record']['rows'] == rows and old['record']['human_confirmation_declared'] is confirmed:
                db.commit()
                return old
            if expected != (old['draft_sha256'] if old else None):
                raise ValueError('Draft revision conflict')
            record = dict(schema=SCHEMA, binding=bound,
                          revision=old['record']['revision']+1 if old else 1,
                          rows=rows, human_confirmation_declared=confirmed,
                          training_authorized=False)
            body = json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False)
            if len(body.encode()) > MAX_BODY:
                raise ValueError('Draft exceeds byte limit')
            pin = audio.digest(record)
            db.execute('CREATE TABLE IF NOT EXISTS transcript_drafts (item_id TEXT PRIMARY KEY, body TEXT NOT NULL, sha256 TEXT NOT NULL)')
            db.execute('INSERT INTO transcript_drafts VALUES(?,?,?) ON CONFLICT(item_id) DO UPDATE SET body=excluded.body,sha256=excluded.sha256',
                       (bound['item_id'], body, pin))
            db.commit()
            return dict(record=record, draft_sha256=pin)
        except BaseException:
            db.rollback()
            raise
