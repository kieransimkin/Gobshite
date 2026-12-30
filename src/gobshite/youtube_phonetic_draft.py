"""Private phonetic drafts bound to a saved human-confirmed transcript."""
from contextlib import closing
import json
import sqlite3
import unicodedata

from . import youtube_audio as audio
from . import youtube_review_disposition as disposition
from . import youtube_review_draft as drafts

SCHEMA = 'gobshite.youtube-phonetic-draft.v1'
MAX_PHONES = 1000
MAX_PER_WORD = 64


def valid_symbol(value):
    return (isinstance(value, str) and bool(value)
            and len(value.encode('utf-16-le')) <= 128
            and not any(c.isspace() or unicodedata.category(c) == 'Cc' for c in value))


def validate_rows(rows, confirmed, words):
    """Native candidate-relative coordinates; uncertainty never means verified."""
    if (type(confirmed) is not bool or not isinstance(rows, list)
            or len(rows) > len(words) or (confirmed and len(rows) != len(words))):
        raise ValueError('Invalid phonetic draft')
    previous = -1
    total = 0
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'word_index', 'status', 'phones'}:
            raise ValueError('Invalid phonetic word')
        index, status, phones = row['word_index'], row['status'], row['phones']
        if (type(index) is not int or not previous < index < len(words)
                or status not in ('annotated', 'uncertain')
                or not isinstance(phones, list) or len(phones) > MAX_PER_WORD
                or bool(phones) != (status == 'annotated')):
            raise ValueError('Require ordered word annotations or explicit uncertainty')
        previous = index
        total += len(phones)
        if total > MAX_PHONES:
            raise ValueError('Too many phones')
        cursor, end = int(words[index]['start']), int(words[index]['end'])
        for phone in phones:
            if (not isinstance(phone, dict) or set(phone) != {'phone', 'start', 'end'}
                    or not valid_symbol(phone['phone'])
                    or type(phone['start']) is not int or type(phone['end']) is not int
                    or not cursor <= phone['start'] < phone['end'] <= end):
                raise ValueError('Phone outside ordered reviewed word bounds')
            cursor = phone['end']
    return rows


def _words(db, bound, transcript_pin):
    drafts._open_item(db, bound)
    transcript = drafts._read(db, bound)
    if (transcript is None or transcript['draft_sha256'] != transcript_pin
            or transcript['record']['human_confirmation_declared'] is not True):
        raise PermissionError('Require current saved confirmed transcript')
    return transcript['record']['rows']


def _read(db, bound, transcript_pin, words):
    if not drafts._table(db, 'phonetic_drafts'):
        return None
    row = db.execute('SELECT body, sha256 FROM phonetic_drafts WHERE item_id=? AND transcript_sha256=?',
                     (bound['item_id'], transcript_pin)).fetchone()
    if row is None:
        return None
    record = json.loads(row[0])
    if (not isinstance(record, dict) or set(record) != {
            'schema', 'binding', 'transcript_sha256', 'revision', 'rows',
            'human_confirmation_declared', 'training_authorized'}
            or record['schema'] != SCHEMA or record['binding'] != bound
            or record['transcript_sha256'] != transcript_pin
            or record['training_authorized'] is not False
            or type(record['revision']) is not int or record['revision'] < 1
            or audio.digest(record) != row[1]):
        raise ValueError('Phonetic draft changed')
    validate_rows(record['rows'], record['human_confirmation_declared'], words)
    return dict(record=record, draft_sha256=row[1])


def load(root, bound, transcript_pin, guard):
    disposition.pin(transcript_pin)
    path = disposition.database(root)
    if not path.exists():
        raise PermissionError('Require current saved confirmed transcript')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=5)) as db:
        db.execute('BEGIN')
        words = _words(db, bound, transcript_pin)
        result = _read(db, bound, transcript_pin, words)
        guard()
        return result


def save(root, bound, transcript_pin, rows, confirmed, expected, guard):
    disposition.pin(transcript_pin)
    if expected is not None:
        disposition.pin(expected)
    path = disposition.database(root)
    if not path.exists():
        raise PermissionError('Require current saved confirmed transcript')
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            words = _words(db, bound, transcript_pin)
            validate_rows(rows, confirmed, words)
            old = _read(db, bound, transcript_pin, words)
            guard()
            if (old is not None and old['record']['rows'] == rows
                    and old['record']['human_confirmation_declared'] is confirmed):
                db.commit()
                return old
            if expected != (old['draft_sha256'] if old else None):
                raise ValueError('Phonetic draft revision conflict')
            record = dict(schema=SCHEMA, binding=bound, transcript_sha256=transcript_pin,
                          revision=old['record']['revision']+1 if old else 1,
                          rows=rows, human_confirmation_declared=confirmed,
                          training_authorized=False)
            body = json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False)
            if len(body.encode()) > drafts.MAX_BODY:
                raise ValueError('Phonetic draft exceeds byte limit')
            pin = audio.digest(record)
            db.execute('CREATE TABLE IF NOT EXISTS phonetic_drafts (item_id TEXT NOT NULL, transcript_sha256 TEXT NOT NULL, body TEXT NOT NULL, sha256 TEXT NOT NULL, PRIMARY KEY(item_id,transcript_sha256))')
            db.execute('INSERT INTO phonetic_drafts VALUES(?,?,?,?) ON CONFLICT(item_id,transcript_sha256) DO UPDATE SET body=excluded.body,sha256=excluded.sha256',
                       (bound['item_id'], transcript_pin, body, pin))
            db.commit()
            return dict(record=record, draft_sha256=pin)
        except BaseException:
            db.rollback()
            raise
