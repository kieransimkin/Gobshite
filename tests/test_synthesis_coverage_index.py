"""Synthetic SQLite incremental coverage lifecycle; no live recordings."""
import json

import pytest

from gobshite import synthesis_coverage_index as index
from gobshite import synthesis_research_coverage as coverage
from gobshite.synthesis_corpus import Corpus
from test_synthesis_corpus import approve, export_args
from test_synthesis_research_coverage import prepared, TARGET


def test_index_lifecycle_and_reopen(tmp_path, monkeypatch):
    corpus, _, key, options = prepared(tmp_path)
    args = export_args(options)
    expected = coverage.measure(corpus,TARGET,**args)
    pin = index.initialize(corpus,TARGET,**args)
    assert index.initialize(corpus,TARGET,**args)==pin
    corpus = Corpus(corpus.path,research_only=True)
    assert index.report(corpus,TARGET,**args)['truncated']
    assert index.refresh(corpus,TARGET,**args)['processed']==1
    result = index.report(corpus,TARGET,**args)
    assert result['regions']==expected['regions']
    assert result['truncated'] is False
    assert coverage.baseline(result,TARGET)==coverage.baseline(expected,TARGET)
    assert key not in json.dumps(result)
    def no_audio(*a,**kw):
        raise AssertionError('cached entries must not reopen PCM')
    monkeypatch.setattr(Corpus,'_entry',staticmethod(no_audio))
    assert index.refresh(corpus,TARGET,**args)['processed']==0
    assert index.report(corpus,TARGET,**args)['regions']==expected['regions']


def test_pending_approval_and_revocation(tmp_path):
    corpus, _, key, options = prepared(tmp_path,approved=False)
    args=export_args(options)
    index.initialize(corpus,TARGET,**args)
    assert not index.report(corpus,TARGET,**args)['truncated']
    approve(corpus,key)
    assert index.report(corpus,TARGET,**args)['unindexed_approved_rows']==1
    index.refresh(corpus,TARGET,**args)
    corpus.revoke(options['grant_id'])
    result=index.report(corpus,TARGET,**args)
    assert result['regions']['south-east']['approved_clips']==0
    assert result['truncated']
    index.refresh(corpus,TARGET,**args)
    assert index.report(corpus,TARGET,**args)['excluded_revoked_or_expired']==1


def test_update_invalidates_even_if_length_same(tmp_path):
    corpus, _, key, options=prepared(tmp_path)
    args=export_args(options)
    index.initialize(corpus,TARGET,**args)
    index.refresh(corpus,TARGET,**args)
    with corpus.tx() as db:
        db.execute("UPDATE clips SET pcm=zeroblob(length(pcm)) WHERE id=?",(key,))
    assert index.report(corpus,TARGET,**args)['truncated']
    # The synthetic original is silence, so this particular update can
    # preserve its hash; invalidation is still required before reuse.
    assert index.refresh(corpus,TARGET,**args)['processed']==1


def test_reset_requires_explicit_new_policy(tmp_path):
    corpus, ordinary, _, options=prepared(tmp_path)
    args=export_args(options)
    with pytest.raises(PermissionError):
        index.initialize(ordinary,TARGET,**args)
    index.initialize(corpus,TARGET,**args)
    index.refresh(corpus,TARGET,**args)
    changed=json.loads(json.dumps(TARGET))
    changed['south-east']['rise']['min_clips']=2
    with pytest.raises(ValueError,match='policy changed'):
        index.report(corpus,changed,**args)
    index.reset(corpus,changed,**args)
    assert index.report(corpus,changed,**args)['truncated']
    assert index.refresh(corpus,changed,**args)['processed']==1


def test_budget_and_missing_index(tmp_path,monkeypatch):
    corpus, _, _, options=prepared(tmp_path)
    args=export_args(options)
    with pytest.raises(ValueError,match='Initialize'):
        index.report(corpus,TARGET,**args)
    index.initialize(corpus,TARGET,**args)
    monkeypatch.setattr(index,'MAX_BYTES',1)
    with pytest.raises(ValueError,match='budget'):
        index.refresh(corpus,TARGET,**args)
    assert index.report(corpus,TARGET,**args)['truncated']
