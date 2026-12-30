"""Check the public synthetic seed and evidence commitments, without model calls."""
import hashlib
import json
from pathlib import Path

from gobshite.dataset import check_record, prepare


ROOT = Path(__file__).resolve().parents[1]


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def test_creator_reviewed_seed_matches_commitment():
    raw = (ROOT / "src/gobshite/data/seed.jsonl").read_bytes()
    manifest = json.loads((ROOT / "docs/creator-reviewed-seed-2026-12-30.json").read_bytes())
    assert _sha(raw) == manifest["current_seed_sha256"]
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == len(manifest["rows"]) == 55
    assert manifest["unchanged_original_outputs"] == 35
    assert len(manifest["corrected_original_positions_1_based"]) == 14
    assert manifest["new_original_examples"] == 6
    for index, (row, proof) in enumerate(zip(rows, manifest["rows"]), 1):
        check_record(row)
        assert row["review"] == "approved"
        assert row["provenance"]["rights"] == "original"
        assert proof["position"] == index
        assert proof["source_id"] == row["source_id"]
        assert proof["style_sha256"] == _sha(_canonical(row["style"]))
        assert proof["output_sha256"] == _sha(row["output"].encode())
    assert rows[32]["output"] == "The first endeavour came to naught.\nThe second did prevail."
    train, evaluation = prepare(rows, seed=42, eval_fraction=0.2)
    assert (len(train), len(evaluation)) == (42, 13)
    tc, ec = ({row["source_cluster"] for row in part} for part in (train, evaluation))
    assert (len(tc), len(ec)) == (18, 4)
    assert not tc & ec
    assert manifest["split"]["formal_holdout"] is False


def test_negative_qualification_record_not_promoted():
    record = json.loads((ROOT / "docs/qualification-results-2026-12-30.json").read_bytes())
    assert record["qualification"] is False
    assert record["production_grant"] is False
    paired = record["paired_dev16"]
    assert len(paired["cases"]) == 16
    assert len({row["source_id"] for row in paired["cases"]}) == 8
    assert paired["native_events"] == 64 and paired["unmatched"] == paired["replays"] == 0
    for profile, scores in paired["profile_scores"].items():
        values = [case[profile] for case in paired["cases"]]
        assert scores["strict"] == sum(v["strict"] for v in values)
        assert scores["meaning"] == sum(v["meaning"] for v in values)
        assert scores["strict_and_meaning"] == sum(v["strict"] and v["meaning"] for v in values)
        assert scores["exact_copies"] == sum(v["exact_copy"] for v in values)
        assert scores["style"] == sum(v["style"] for v in values) == 0
    assert paired["profile_scores"]["baseline"]["strict_and_meaning"] == 7
    assert paired["profile_scores"]["adapter"]["strict_and_meaning"] == 3
    assert record["acoustic_qualification"]["status"] == "blocked_no_reviewed_heldout"
