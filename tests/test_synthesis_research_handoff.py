"""Real SQLite scheduled receipt handoff with synthetic analysis and rights."""
import pytest

from gobshite import synthesis_qualification as q
from gobshite import synthesis_analysis_queue as analysis
from gobshite import synthesis_handoff as handoff
from gobshite.synthesis_corpus import Corpus, RESEARCH_EXPORT
from test_synthesis_handoff import prepared
from test_synthesis_pending import configured
from test_synthesis_schedule import setup
from test_synthesis_qualification import h
from test_synthesis_research_corpus import basis_for
from test_synthesis_corpus import approve, export_args


def setup_research(configured):
    spool, key, ordinary, observation, review, args, record, block = prepared(configured)
    corpus = Corpus(ordinary.path.parent / "research.sqlite", research_only=True)
    basis = basis_for(block, args)
    basis["capture_receipt_sha256"] = q.digest(record["capture"])
    from test_synthesis_research_corpus import future
    from test_synthesis_qualification import REVIEW
    args["grant_id"] = corpus.grant_research(
        source_pcm_sha256=block.pcm_sha256, group_sha256=args["group_sha256"],
        speaker="speaker-fixture", capture_receipt_sha256=q.digest(record["capture"]),
        research_basis=basis, speaker_consent_evidence=REVIEW, expires_utc=future(1))
    policy = h("scheduled-policy")
    analysis.store(spool, key, observation, policy)
    receipt = analysis.inspect(spool, key, expected_policy=policy)
    args.update(expected_analysis_policy=policy, expected_analysis_sha256=q.digest(receipt))
    return spool, key, ordinary, corpus, review, args, receipt


def test_scheduled_research_transfer(configured, tmp_path):
    import json
    spool, key, ordinary, corpus, review, args, receipt = setup_research(configured)
    ids = handoff.transfer_research(spool, key, corpus, review, **args)
    assert len(ids) == 1 and not spool.pending() and not ordinary.pending()
    with spool.tx() as db:
        assert db.execute("SELECT count(*) FROM analyses").fetchone()[0] == 0
    body, _ = corpus.inspect_pending(ids[0])
    assert body["scheduled_analysis"] == {
        "receipt_sha256": q.digest(receipt),
        "analysis_policy_sha256": args["expected_analysis_policy"],
        "observation_sha256": q.digest(receipt["observation"])}
    assert body["discovery"]["discovery_id"] == key
    approve(corpus, ids[0])
    dest = tmp_path / "research-export"
    result = corpus.export(dest, ids, **export_args(args))
    assert json.loads((dest / "manifest.json").read_text())["schema"] == RESEARCH_EXPORT
    assert corpus.revalidate(dest, expected_manifest_sha256=result["manifest_sha256"],
                             **export_args(args))["clips"] == 1


@pytest.mark.parametrize("changed", ["policy", "digest", "ordinary", "grant", "receipt"])
def test_failed_transfer_preserves_queue(configured, changed):
    spool, key, ordinary, corpus, review, args, receipt = setup_research(configured)
    if changed == "policy":
        args["expected_analysis_policy"] = h("different")
    elif changed == "digest":
        args["expected_analysis_sha256"] = h("different")
    elif changed == "ordinary":
        corpus = ordinary
    elif changed == "grant":
        corpus.revoke(args["grant_id"])
    else:
        with spool.tx() as db:
            db.execute("UPDATE analyses SET sha256=? WHERE clip_id=?", (h("different"), key))
    with pytest.raises((ValueError, PermissionError)):
        handoff.transfer_research(spool, key, corpus, review, **args)
    assert spool.pending() == [key] and not corpus.pending()
    with spool.tx() as db:
        assert db.execute("SELECT count(*) FROM analyses").fetchone()[0] == 1


def test_interrupted_research_transfer_retry(configured, monkeypatch):
    spool, key, _, corpus, review, args, _ = setup_research(configured)
    original = corpus.stage
    def interrupted(*a, **kw):
        original(*a, **kw)
        raise RuntimeError("interrupted")
    with monkeypatch.context() as m:
        m.setattr(corpus, "stage", interrupted)
        with pytest.raises(RuntimeError, match="interrupted"):
            handoff.transfer_research(spool, key, corpus, review, **args)
    ids = corpus.pending()
    assert len(ids) == 1 and spool.pending() == [key]
    assert handoff.transfer_research(spool, key, corpus, review, **args) == ids
    assert not spool.pending()
