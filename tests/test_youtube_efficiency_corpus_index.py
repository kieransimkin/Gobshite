"""Synthetic SQLite schema tests; no recordings or human-review data."""
import json
import sqlite3

import pytest

from gobshite import youtube_efficiency_corpus_index as derived


@pytest.fixture
def db():
    db=sqlite3.connect(':memory:')
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('CREATE TABLE grants(id TEXT PRIMARY KEY,body TEXT,revoked TEXT)')
    db.execute('CREATE TABLE clips(id TEXT PRIMARY KEY,grant_id TEXT REFERENCES grants(id),body TEXT,review TEXT,decision TEXT,pcm BLOB)')
    db.execute('CREATE TABLE coverage_entries(clip_id TEXT PRIMARY KEY,body TEXT)')
    db.execute('CREATE TABLE coverage_policy(id INTEGER PRIMARY KEY,body TEXT)')
    db.execute("INSERT INTO grants VALUES('g','{}',NULL)")
    db.execute("INSERT INTO grants VALUES('h','{}',NULL)")
    db.execute("INSERT INTO coverage_policy VALUES(1,'{}')")
    for key,grant,source,qualification in (('a','g','youtube-aaaaaaaaaaa','q'),
            ('b','h','youtube-bbbbbbbbbbb','q'),('c','h','radio','q'),
            ('d','h','youtube-ddddddddddd','other')):
        body=json.dumps({'qualification_sha256':qualification,'context':{'origin':{'source_id':source}}})
        db.execute("INSERT INTO clips VALUES(?,?,?,NULL,'pending',X'00')",(key,grant,body))
    yield db
    db.close()


def cache(db,key,grant='g',qualification='q'):
    db.execute('INSERT INTO youtube_efficiency_entries VALUES(?,?,?,?,?)',
        (key,grant,qualification,'{}',None))


def keys(db):
    return [r[0] for r in db.execute('SELECT clip_id FROM youtube_efficiency_entries ORDER BY clip_id')]


def test_legacy_install_and_resume(db):
    assert derived.check(db) is False
    derived.ensure(db)
    assert derived.check(db) is True
    derived.ensure(db)
    assert [r[0] for r in derived.missing(db,'q',1)]==['a']
    cache(db,'a')
    assert [r[0] for r in derived.missing(db,'q',1)]==['b']
    cache(db,'b','h')
    assert not derived.missing(db,'q',1)
    assert [r[0] for r in derived.missing(db,'other',1)]==['d']


@pytest.mark.parametrize('statement',[
    "UPDATE clips SET decision='rejected' WHERE id='a'",
    "UPDATE clips SET pcm=X'01' WHERE id='a'",
    "DELETE FROM clips WHERE id='a'",
    "UPDATE grants SET revoked='now' WHERE id='g'",
    "INSERT INTO coverage_entries VALUES('a','{}')",
])
def test_targeted_invalidation(db,statement):
    derived.ensure(db)
    cache(db,'a')
    cache(db,'b','h')
    db.execute(statement)
    assert keys(db)==['b']


def test_coverage_updates_policy_and_rollback(db):
    derived.ensure(db)
    db.execute("INSERT INTO coverage_entries VALUES('a','{}')")
    cache(db,'a')
    cache(db,'b','h')
    db.commit()
    db.execute("UPDATE coverage_entries SET body='changed' WHERE clip_id='a'")
    assert keys(db)==['b']
    db.rollback()
    assert keys(db)==['a','b']
    db.execute("DELETE FROM coverage_entries WHERE clip_id='a'")
    assert keys(db)==['b']
    cache(db,'a')
    db.execute("UPDATE coverage_policy SET body='changed' WHERE id=1")
    assert keys(db)==[]


def test_partial_schema_rejected(db):
    derived.ensure(db)
    db.execute('DROP TRIGGER youtube_efficiency_clips_update')
    with pytest.raises(ValueError,match='invalidation schema'):
        derived.ensure(db)
