"""Private synthetic index projection; no source audio or participant data."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from gobshite import panel_corpus_overview as panel
from gobshite import panel_pending_corpus as pending
from gobshite import synthesis_coverage_index as index
from gobshite import synthesis_qualification as q
from gobshite.synthesis_diversity import LABELS

PROFILES={'fixture':{'kind':'regional-target','region':'North West'},
          'other':{'kind':'regional-target','region':'South East'}}
def pin(n): return format(n,'064x')

@pytest.fixture
def registry(tmp_path,monkeypatch):
    monkeypatch.setattr(panel.coverage,'profiles',lambda:PROFILES)
    path=tmp_path/'research.sqlite'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE grants (id TEXT PRIMARY KEY, body TEXT NOT NULL, revoked TEXT)')
        db.execute('CREATE TABLE clips (id TEXT PRIMARY KEY,pcm_sha256 TEXT,body TEXT,pcm BLOB,grant_id TEXT,decision TEXT,review TEXT)')
        db.execute('PRAGMA user_version=2')
    return path

def bind(path,*,schema=index.SCHEMA,profiles=PROFILES):
    with sqlite3.connect(path) as db:
        index.ensure_schema(db)
        policy=dict(schema=schema,targets_sha256=pin(901),profiles_sha256=q.digest(profiles),qualification_sha256=pin(902))
        db.execute('INSERT INTO coverage_policy VALUES(1,?)',(json.dumps(policy),))
    return policy

def item(*,speaker=1,source=2,seconds=4.,region='north-west'):
    return dict(status='counted',region=region,seconds=seconds,
        diversity=dict(speaker=pin(speaker),source=pin(source),source_kind='interview',
            labels={k:'unknown' for k in LABELS}),
        reviewed=['phrase-one'],provisional=['phones-one'])

def add(path,n,decision='approved',entry=None,*,expired=False,revoked=False):
    expiry=(datetime.now(timezone.utc)+timedelta(days=-1 if expired else 1)).isoformat()
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO grants VALUES(?,?,?)',(pin(n+1000),'private grant',expiry if revoked else None))
        db.execute('INSERT INTO clips VALUES(?,?,?,?,?,?,?)',
                   (pin(n),pin(n+2000),'private transcript',b'private audio',pin(n+1000),decision,'private review'))
        if entry is not None:
            db.execute('INSERT INTO coverage_entries VALUES(?,?,?,?)',
                       (pin(n),pin(n+1000),expiry,json.dumps(entry)))

def test_legacy_registry_counts_without_migration(registry):
    add(registry,1,'pending')
    add(registry,2,'approved')
    add(registry,3,'rejected')
    before=registry.read_bytes()
    result=panel.dispatch(registry,{'operation':'corpus-overview'})
    assert result['decisions']==dict(pending=1,approved=1,rejected=1)
    assert result['coverage'] is None and result['coverage_state']=='legacy-registry'
    assert result['export_authorized'] is result['training_authorized'] is False
    assert registry.read_bytes()==before

def test_uninitialized_index_is_not_zero_coverage(registry):
    with sqlite3.connect(registry) as db: index.ensure_schema(db)
    assert panel.overview(registry)['coverage_state']=='uninitialized'
    assert panel.overview(registry)['coverage'] is None

def test_old_or_changed_policy_is_unavailable(registry):
    bind(registry,schema=index.LEGACY_SCHEMA)
    assert panel.overview(registry)['coverage_state']=='stale-policy'
    with sqlite3.connect(registry) as db:
        policy=json.loads(db.execute('SELECT body FROM coverage_policy').fetchone()[0])
        policy.update(schema=index.SCHEMA,profiles_sha256=pin(1))
        db.execute('UPDATE coverage_policy SET body=?',(json.dumps(policy),))
    assert panel.overview(registry)['coverage_state']=='stale-policy'

def test_projection_counts_duration_diversity_and_exclusions(registry):
    policy=bind(registry)
    add(registry,1,entry=item(seconds=4))
    add(registry,2,entry=item(speaker=3,seconds=6))
    add(registry,3,entry=item(),expired=True)
    add(registry,4,entry=item(),revoked=True)
    add(registry,5,entry={'status':'other'})
    add(registry,6,entry={'status':'unassigned'})
    add(registry,7,entry={'status':'stale'})
    add(registry,8)
    add(registry,9,'pending')
    add(registry,10,'rejected')
    before=registry.read_bytes()
    result=panel.overview(registry)
    assert registry.read_bytes()==before
    assert result['decisions']==dict(pending=1,approved=8,rejected=1)
    c=result['coverage']
    assert c['policy_sha256']==q.digest(policy)
    assert c['categories']==dict(counted=2,stale=3,other=1,unassigned=1)
    assert (c['indexed_approved'],c['unindexed_approved'],c['scanned_indexed'],c['unscanned_indexed'])==(7,1,7,0)
    assert c['truncated'] is True
    assert c['live_export_checks_performed'] is c['acoustic_matches_verified'] is False
    row,=c['regions']
    assert row['region']=='north-west' and row['clips']==2 and row['seconds']==10
    assert row['speaker_diversity']['distinct']==2
    assert row['speaker_diversity']['largest_duration_share']==.6
    assert row['source_diversity']['distinct']==1
    assert row['reviewed_phrase_hits']=={'phrase-one':2}
    assert row['provisional_acoustic_hits']=={'phones-one':2}
    assert row['source_kind_seconds']=={'interview':10}
    assert row['reviewed_context_seconds']['delivery']['unknown']==10
    raw=json.dumps(result)
    for value in ('private transcript','private audio','private grant','private review',pin(1),pin(1001)):
        assert value not in raw

def test_index_trigger_invalidation_reflected(registry):
    bind(registry)
    add(registry,1,entry=item())
    assert panel.overview(registry)['coverage']['truncated'] is False
    with sqlite3.connect(registry) as db:
        db.execute('UPDATE grants SET revoked=? WHERE id=?',('2026-01-01T00:00:00+00:00',pin(1001)))
    c=panel.overview(registry)['coverage']
    assert c['unindexed_approved']==1 and c['truncated']
    assert c['regions']==[]

def test_row_and_byte_budgets(registry,monkeypatch):
    bind(registry)
    for n in (1,2,3): add(registry,n,entry=item())
    monkeypatch.setattr(panel,'MAX_ROWS',1)
    c=panel.overview(registry)['coverage']
    assert c['scanned_indexed']==1 and c['unscanned_indexed']==2 and c['truncated']
    monkeypatch.setattr(panel,'MAX_ROWS',5000)
    monkeypatch.setattr(panel,'MAX_INDEX_BYTES',1)
    c=panel.overview(registry)['coverage']
    assert c['scanned_indexed']==0 and c['unscanned_indexed']==3 and c['regions']==[] and c['truncated']

@pytest.mark.parametrize('change',[{'region':'unknown'},{'seconds':-1},{'reviewed':['phrase-one','phrase-one']},{'provisional':['bad target']},{'status':'unexpected'}])
def test_malformed_index_entries_fail_closed(registry,change):
    bind(registry)
    add(registry,1,entry={**item(),**change})
    with pytest.raises(ValueError): panel.overview(registry)

def test_no_pcm_or_private_body_queries(registry,monkeypatch):
    bind(registry)
    add(registry,1,entry=item())
    original=pending.read_registry
    @contextmanager
    def guarded(path):
        with original(path) as db:
            def authorize(action,table,column,*rest):
                if action==sqlite3.SQLITE_READ and ((table=='clips' and column in ('pcm','body','review')) or (table=='grants' and column=='body')):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            db.set_authorizer(authorize)
            yield db
    monkeypatch.setattr(pending,'read_registry',guarded)
    assert panel.overview(registry)['coverage']['categories']['counted']==1

def test_missing_registry_and_unexpected_request(registry,tmp_path):
    with pytest.raises(ValueError): panel.dispatch(registry,{'operation':'corpus-overview','path':'private'})
    path=tmp_path/'missing.sqlite'
    with pytest.raises(ValueError): panel.overview(path)
    assert not path.exists()
