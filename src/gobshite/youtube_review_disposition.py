"""Immutable local review dispositions; never corpus approval or training."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from . import youtube_audio as audio

SCHEMA='gobshite.youtube-review-disposition.v1'
REASONS={'not-useful','speaker-uncertain','quality','rights','duplicate','other'}


def pin(value):
    if not isinstance(value,str) or not audio.HEX.fullmatch(value):
        raise ValueError('Require SHA-256 identity')
    return value


def request(action,evidence_sha256,*,inputs_sha256=None,reason=None):
    pin(evidence_sha256)
    if action=='dismiss':
        if reason not in REASONS or inputs_sha256 is not None:
            raise ValueError('Require explicit dismissal reason')
    elif action=='stage':
        pin(inputs_sha256)
        if reason is not None:
            raise ValueError('Staging cannot include dismissal reason')
    else:
        raise ValueError('Unknown review action')
    return dict(action=action,evidence_sha256=evidence_sha256,
                inputs_sha256=inputs_sha256,reason=reason)


def validate(record,key,prepared_pin):
    if (not isinstance(record,dict) or set(record)!={
            'schema','item_id','prepared_sha256','request','outcome','corpus_ids',
            'recorded_utc','training_authorized'}
            or record['schema']!=SCHEMA or record['item_id']!=pin(key)
            or record['prepared_sha256']!=pin(prepared_pin)
            or record['training_authorized'] is not False):
        raise ValueError('Disposition differs from prepared evidence')
    req=record['request']
    if not isinstance(req,dict) or req!=request(**req):
        raise ValueError('Invalid disposition request')
    ids=record['corpus_ids']
    if not isinstance(ids,list) or len(ids)>128 or len(set(map(pin,ids)))!=len(ids):
        raise ValueError('Invalid corpus identities')
    expected='dismissed' if req['action']=='dismiss' else 'staged'
    if record['outcome']!=expected or (expected=='dismissed' and ids) or (expected=='staged' and not ids):
        raise ValueError('Invalid disposition outcome')
    dt=datetime.fromisoformat(record['recorded_utc'])
    if dt.tzinfo is None:
        raise ValueError('Require timezone-aware decision time')
    return record


def database(root):
    root=Path(root)
    if not root.is_absolute() or root.resolve()!=root or not root.is_dir():
        raise ValueError('Require canonical private collection root')
    path=root/'review-dispositions.sqlite'
    for p in (path,Path(str(path)+'-journal'),Path(str(path)+'-wal'),Path(str(path)+'-shm')):
        if p.is_symlink() or p.is_junction() or (p.exists() and not p.is_file()):
            raise ValueError('Invalid private review journal path')
    return path


def read(db,key,prepared_pin):
    row=db.execute('SELECT body,sha256 FROM dispositions WHERE item_id=?',(pin(key),)).fetchone()
    if row is None:
        return None
    record=json.loads(row[0])
    if audio.digest(record)!=row[1]:
        raise ValueError('Review disposition changed')
    return validate(record,key,prepared_pin)


def get(root,key,prepared_pin):
    """Read-only discovery: never creates the journal."""
    pin(key);pin(prepared_pin)
    path=database(root)
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dispositions'").fetchone() is None:
            return None
        return read(db,key,prepared_pin)


def commit(root,key,prepared_pin,req,perform,*,before_reserve=None):
    """Reserve an immutable request before touching the independent corpus.

    An interrupted staging request may only be retried with identical inputs.
    Corpus.stage is idempotent for identical source and review evidence.
    """
    pin(key);pin(prepared_pin)
    if req!=request(**req):
        raise ValueError('Invalid disposition request')
    path=database(root)
    intent=audio.digest({'prepared_sha256':prepared_pin,'request':req})
    with closing(sqlite3.connect(path,timeout=5)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            db.execute('CREATE TABLE IF NOT EXISTS dispositions (item_id TEXT PRIMARY KEY,body TEXT NOT NULL,sha256 TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS intents (item_id TEXT PRIMARY KEY,sha256 TEXT NOT NULL)')
            old=read(db,key,prepared_pin)
            if old is not None:
                if old['request']!=req:
                    raise ValueError('Review already disposed with different inputs')
                db.commit()
                return old
            reserved=db.execute('SELECT sha256 FROM intents WHERE item_id=?',(key,)).fetchone()
            if reserved is not None and reserved!=(intent,):
                raise ValueError('Unresolved review request; retry identical inputs')
            # Hold the same write lock as draft saves: the validated snapshot
            # cannot change before an intent makes those drafts immutable.
            if before_reserve is not None:
                before_reserve(db)
            db.execute('INSERT OR IGNORE INTO intents VALUES(?,?)',(key,intent))
            db.commit()
        except BaseException:
            db.rollback()
            raise
        db.execute('BEGIN IMMEDIATE')
        try:
            old=read(db,key,prepared_pin)
            if old is not None:
                if old['request']!=req:
                    raise ValueError('Review already disposed with different inputs')
                db.commit()
                return old
            if db.execute('SELECT sha256 FROM intents WHERE item_id=?',(key,)).fetchone()!=(intent,):
                raise ValueError('Review reservation changed')
            ids=perform()
            if req['action']=='stage' and not ids:
                # A successful empty Corpus.stage transaction inserted nothing.
                db.execute('DELETE FROM intents WHERE item_id=?',(key,))
                db.commit()
                raise ValueError('No qualified clips; review remains open')
            record=dict(schema=SCHEMA,item_id=key,prepared_sha256=prepared_pin,
                        request=req,outcome='dismissed' if req['action']=='dismiss' else
                        'staged',corpus_ids=ids,
                        recorded_utc=datetime.now(timezone.utc).isoformat(),training_authorized=False)
            validate(record,key,prepared_pin)
            db.execute('INSERT INTO dispositions VALUES(?,?,?)',
                       (key,json.dumps(record,sort_keys=True,allow_nan=False),audio.digest(record)))
            db.execute('DELETE FROM intents WHERE item_id=?',(key,))
            db.commit()
            return record
        except BaseException:
            db.rollback()
            raise
