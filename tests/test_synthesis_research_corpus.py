"""Synthetic research-only registry and export contract, not legal advice."""
from datetime import datetime, timedelta, timezone
import json

import pytest

from gobshite.synthesis_corpus import Corpus, RESEARCH_EXPORT, RESEARCH_PURPOSE, sha_bytes
from gobshite.synthesis_research_basis import EVIDENCE, validate_basis
from test_synthesis_corpus import prepare, approve, export_args
from test_synthesis_qualification import h, REVIEW


def future(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def basis_for(block, options):
    return dict(purpose=RESEARCH_PURPOSE, jurisdiction="UK (synthetic fixture)",
                legal_provision="Fixture exception, not actual adjudication",
                reviewer=REVIEW, review_until_utc=future(2),
                source_pcm_sha256=block.pcm_sha256,
                capture_receipt_sha256=h("capture"),
                group_sha256=options["group_sha256"],
                commercial_use=False, public_redistribution=False,
                evidence={key: "Synthetic private evidence for " + key for key in EVIDENCE})


def grant(corpus, block, options, basis, *, expires=None):
    return corpus.grant_research(source_pcm_sha256=block.pcm_sha256,
        group_sha256=options["group_sha256"], speaker="speaker-fixture",
        capture_receipt_sha256=h("capture"), research_basis=basis,
        speaker_consent_evidence=REVIEW, expires_utc=expires or future(1))


def test_research_export_roundtrip_and_revocation(tmp_path):
    ordinary, block, obs, review, options = prepare(tmp_path)
    corpus = Corpus(tmp_path / "research.sqlite", research_only=True)
    basis = basis_for(block, options)
    options["grant_id"] = grant(corpus, block, options, basis)
    keys = corpus.stage(block, obs, review, **options)
    approve(corpus, keys[0])
    corpus = Corpus(corpus.path, research_only=True)
    dest = tmp_path / "research-export"
    result = corpus.export(dest, keys, **export_args(options))
    raw = (dest / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    assert manifest["schema"] == RESEARCH_EXPORT
    assert manifest["purpose"] == RESEARCH_PURPOSE
    assert manifest["commercial_use"] is manifest["public_redistribution"] is False
    assert manifest["training_authorized"] is False
    rights = manifest["entries"][0]["grant"]
    assert rights["research_basis"] == validate_basis(basis)
    assert rights["research_basis"]["rights_basis"] == "documented-exception"
    assert all(value.encode() not in raw for value in basis["evidence"].values())
    args = dict(expected_manifest_sha256=result["manifest_sha256"], **export_args(options))
    assert corpus.revalidate(dest, **args)["clips"] == 1
    with pytest.raises(ValueError, match="manifest"):
        ordinary.revalidate(dest, **args)
    manifest["commercial_use"] = True
    changed = json.dumps(manifest).encode()
    (dest / "manifest.json").write_bytes(changed)
    with pytest.raises(PermissionError, match="restrictions"):
        corpus.revalidate(dest, **{**args, "expected_manifest_sha256": sha_bytes(changed)})
    (dest / "manifest.json").write_bytes(raw)
    corpus.revoke(options["grant_id"])
    with pytest.raises(PermissionError, match="revoked"):
        corpus.revalidate(dest, **args)


def test_registry_isolation(tmp_path):
    ordinary, block, _, _, options = prepare(tmp_path)
    corpus = Corpus(tmp_path / "research.sqlite", research_only=True)
    with pytest.raises(ValueError, match="registry"):
        Corpus(corpus.path)
    with pytest.raises(ValueError, match="registry"):
        Corpus(ordinary.path, research_only=True)
    with pytest.raises(PermissionError, match="separate"):
        grant(ordinary, block, options, basis_for(block, options))
    with pytest.raises(PermissionError, match="grant_research"):
        corpus.grant(source_pcm_sha256=block.pcm_sha256,
            group_sha256=options["group_sha256"], speaker="speaker-fixture",
            capture_receipt_sha256=h("capture"), retention_evidence=REVIEW,
            synthesis_evidence=REVIEW, speaker_consent_evidence=REVIEW,
            expires_utc=future(1))


@pytest.mark.parametrize("changed", ["commercial", "redistribution", "missing-evidence",
                                      "weak-evidence", "other-block", "other-capture",
                                      "other-group", "expired-review"])
def test_fail_closed_basis(tmp_path, changed):
    _, block, _, _, options = prepare(tmp_path)
    corpus = Corpus(tmp_path / "research.sqlite", research_only=True)
    basis = basis_for(block, options)
    if changed == "commercial":
        basis["commercial_use"] = True
    elif changed == "redistribution":
        basis["public_redistribution"] = True
    elif changed == "missing-evidence":
        del basis["evidence"]["lawful_access"]
    elif changed == "weak-evidence":
        basis["evidence"]["synthesis"] = "yes"
    elif changed == "other-block":
        basis["source_pcm_sha256"] = h("different")
    elif changed == "other-capture":
        basis["capture_receipt_sha256"] = h("different")
    elif changed == "other-group":
        basis["group_sha256"] = h("different")
    else:
        basis["review_until_utc"] = future(-1)
    with pytest.raises((ValueError, PermissionError)):
        grant(corpus, block, options, basis)
    with corpus.tx() as db:
        assert db.execute("SELECT COUNT(*) FROM grants").fetchone()[0] == 0
