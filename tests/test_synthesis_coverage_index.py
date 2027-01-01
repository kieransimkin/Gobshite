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


def test_budget_and_automatic_index(tmp_path,monkeypatch):
    corpus, _, _, options=prepared(tmp_path)
    args=export_args(options)
    assert index.report(corpus,TARGET,**args)['truncated']
    monkeypatch.setattr(index,'MAX_BYTES',1)
    with pytest.raises(ValueError,match='budget'):
        index.refresh(corpus,TARGET,**args)
    assert index.report(corpus,TARGET,**args)['truncated']


def test_default_current_needs_no_initialize(tmp_path):
    corpus, _, _, options=prepared(tmp_path)
    with corpus.tx() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==3
        assert db.execute('SELECT count(*) FROM coverage_policy').fetchone()[0]==0
    args=export_args(options)
    result=index.current(corpus,TARGET,**args)
    assert result['refresh']['processed']==1
    assert not result['truncated']
    assert index.current(corpus,TARGET,**args)['refresh']['processed']==0


def test_existing_v2_reopens_with_index_automatically(tmp_path):
    corpus, _, key, options=prepared(tmp_path)
    with corpus.tx() as db:
        for name in index.TRIGGERS:
            db.execute('DROP TRIGGER '+name)
        db.execute('DROP TABLE coverage_entries')
        db.execute('DROP TABLE coverage_policy')
        db.execute('PRAGMA user_version=2')
    corpus=Corpus(corpus.path,research_only=True)
    with corpus.tx() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==3
        assert db.execute('SELECT count(*) FROM clips WHERE id=?',(key,)).fetchone()[0]==1
    assert index.current(corpus,TARGET,**export_args(options))['regions']['south-east']['approved_clips']==1


def test_panel_overview_matches_incremental_regional_report(tmp_path):
    from gobshite import panel_corpus_overview as panel
    corpus, _, key, options = prepared(tmp_path)
    args=export_args(options)
    report=index.current(corpus,TARGET,**args)
    overview=panel.overview(corpus.path)
    assert overview['decisions']==dict(pending=0,approved=1,rejected=0)
    assert overview['coverage_state']=='available'
    view=overview['coverage']
    assert not view['truncated']
    assert view['policy_sha256']==report['coverage_index_sha256']
    row,=view['regions']
    region=report['regions'][row['region']]
    assert row['clips']==region['approved_clips']
    assert row['seconds']==region['approved_seconds']
    assert row['speaker_diversity']==report['diversity'][row['region']]['reviewed_speaker_aliases']
    assert row['reviewed_phrase_hits']=={k:v['reviewed_phrase_clips'] for k,v in region['targets'].items() if v['reviewed_phrase_clips']}
    assert row['provisional_acoustic_hits']=={k:v['provisional_acoustic_clips'] for k,v in region['targets'].items() if v['provisional_acoustic_clips']}
    targets=view['target_coverage']
    assert targets['state']=='available'
    assert targets['targets_sha256']==report['targets_sha256']
    assert {r['region'] for r in targets['regions']}==set(TARGET)
    for row in targets['regions']:
        expected=report['regions'][row['region']]['targets']
        for t in row['targets']:
            old=expected[t['id']]
            assert t['target_clips']==old['target_clips']
            assert t['shortfall_clips']==old['shortfall_clips']
            assert t['count_basis']==old['count_basis']
    assert key not in json.dumps(overview)
    corpus.revoke(options['grant_id'])
    invalidated=panel.overview(corpus.path)['coverage']
    assert invalidated['truncated'] and invalidated['unindexed_approved']==1 and not invalidated['regions']
    assert invalidated['target_coverage']['state']=='partial'
    assert all(t['shortfall_clips'] is None for r in invalidated['target_coverage']['regions'] for t in r['targets'])


def test_speech_metrics_backfill_preserves_policy_and_existing_hits(tmp_path,monkeypatch):
    from gobshite import panel_corpus_overview as panel
    corpus,_,key,options=prepared(tmp_path)
    args=export_args(options)
    report=index.current(corpus,TARGET,**args)
    metrics,=panel.overview(corpus.path)['coverage']['reviewed_speech_metrics']
    assert metrics['phone_states']['transcript-changed']==1
    assert metrics['phone_tokens']==0
    assert metrics['quality_clips']==1
    with corpus.tx() as db:
        row=json.loads(db.execute('SELECT body FROM coverage_entries WHERE clip_id=?',(key,)).fetchone()[0])
        original=row.pop('speech_metrics')
        db.execute('UPDATE coverage_entries SET body=? WHERE clip_id=?',(json.dumps(row),key))
    old=panel.overview(corpus.path)['coverage']
    assert not old['truncated']
    assert old['reviewed_speech_metrics'][0]['phone_states']['not-indexed']==1
    refreshed=index.current(corpus,TARGET,**args)
    assert refreshed['refresh']['processed']==1
    assert refreshed['coverage_index_sha256']==report['coverage_index_sha256']
    assert refreshed['regions']==report['regions']
    with corpus.tx() as db:
        new=json.loads(db.execute('SELECT body FROM coverage_entries WHERE clip_id=?',(key,)).fetchone()[0])
    assert new.pop('speech_metrics')==original and new==row
    def no_audio(*a,**kw):
        raise AssertionError('enriched entries must not reopen PCM')
    monkeypatch.setattr(Corpus,'_entry',staticmethod(no_audio))
    assert index.refresh(corpus,TARGET,**args)['processed']==0
    assert panel.overview(corpus.path)['coverage']['reviewed_speech_metrics']==[metrics]


def test_publisher_backfill_without_reset(tmp_path,monkeypatch):
    corpus,_,key,options=prepared(tmp_path)
    args=export_args(options)
    from gobshite import synthesis_youtube_outcomes as outcomes
    channel='UC'+'a'*22
    monkeypatch.setattr(outcomes,'publisher',lambda record:channel)
    first=index.current(corpus,TARGET,**args)
    result=first['youtube_publisher_outcomes']
    assert result['complete']
    row=result['channels'][channel]['south-east']
    assert row['approved_clips']==1
    assert row['approved_seconds']==first['regions']['south-east']['approved_seconds']
    assert row['quality_seconds']>0
    with corpus.tx() as db:
        item=json.loads(db.execute('SELECT body FROM coverage_entries WHERE clip_id=?',(key,)).fetchone()[0])
        item.pop('youtube_publisher')
        db.execute('UPDATE coverage_entries SET body=? WHERE clip_id=?',(json.dumps(item),key))
    old=index.report(corpus,TARGET,**args)
    assert not old['truncated'] and not old['youtube_publisher_outcomes']['complete']
    restored=index.current(corpus,TARGET,**args)
    assert restored['refresh']['processed']==1
    assert restored['coverage_index_sha256']==first['coverage_index_sha256']
    assert restored['youtube_publisher_outcomes']==result
    assert index.current(corpus,TARGET,**args)['refresh']['processed']==0
    corpus.revoke(options['grant_id'])
    assert index.current(corpus,TARGET,**args)['youtube_publisher_outcomes']['channels']=={}


def test_target_alias_coverage_reuses_index_and_excludes_revocations(tmp_path):
    from gobshite import synthesis_target_diversity as diversity
    corpus,_,key,options=prepared(tmp_path)
    args=export_args(options)
    first=index.current(corpus,TARGET,**args)
    summary=first['target_alias_coverage']
    row=summary['regions']['south-east']
    assert row['phrase-corrected']=={'alias_target':2,'observed_aliases_capped':1}
    assert row['phrase-asr']['observed_aliases_capped']==0
    assert row['rise']['observed_aliases_capped']==0
    assert diversity.gaps(summary,first['regions'],first['targets_sha256'])['south-east']==pytest.approx(5/6)
    again=index.current(corpus,TARGET,**args)
    assert again['refresh']['processed']==0 and again['target_alias_coverage']==summary
    corpus.revoke(options['grant_id'])
    revoked=index.current(corpus,TARGET,**args)
    assert all(v['observed_aliases_capped']==0 for v in revoked['target_alias_coverage']['regions']['south-east'].values())
    assert diversity.gaps(revoked['target_alias_coverage'],revoked['regions'],revoked['targets_sha256'])=={'south-east':1.}


def test_word_timing_backfill_distinguishes_unavailable_and_revoked(tmp_path):
    corpus,_,key,options=prepared(tmp_path)
    args=export_args(options)
    initial=index.current(corpus,TARGET,**args)
    row=initial['word_timing_coverage']['regions']['south-east']
    assert row['measured']+row['unavailable']==1 and row['unenriched']==0
    with corpus.tx() as db:
        db.execute("UPDATE coverage_entries SET body=json_remove(body,'$.word_timing') WHERE clip_id=?",(key,))
    missing=index.report(corpus,TARGET,**args)
    assert not missing['word_timing_coverage']['complete']
    assert missing['word_timing_coverage']['regions']['south-east']['unenriched']==1
    current=index.current(corpus,TARGET,**args)
    assert current['refresh']['processed']==1
    assert current['word_timing_coverage']==initial['word_timing_coverage']
    assert current['coverage_index_sha256']==initial['coverage_index_sha256']
    assert index.current(corpus,TARGET,**args)['refresh']['processed']==0
    corpus.revoke(options['grant_id'])
    row=index.current(corpus,TARGET,**args)['word_timing_coverage']['regions']['south-east']
    assert row['measured']==row['unavailable']==row['unenriched']==0
