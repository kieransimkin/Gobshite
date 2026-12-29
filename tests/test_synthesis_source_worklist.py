import pytest

from gobshite.synthesis_source_worklist import build_worklist


def source(sid, dialects, *, kind="local-radio", evidence="publisher", access="archive-lead"):
    return dict(id=sid, name=sid, kind=kind, candidate_dialects=dialects,
                url="https://example.org/" + sid, references=[], programmes=[],
                access=access, status="research-lead", evidence=evidence,
                research_date="2026-12-29", note="lead", rights_note="unverified",
                training_rights="unverified")


PROFILES = {d: {"region": r, "kind": "regional-target"}
            for d, r in [("a", "North"), ("b", "North"), ("c", "South"), ("d", "South")]}


def catalogue(*rows):
    return {"schema": "gobshite.regional-source-catalogue.v1", "sources": list(rows)}


def test_regional_gaps_and_unique_round_robin():
    data = catalogue(source("both", ["a", "c"]), source("north", ["b"]),
                     source("secondary", ["d"], evidence="directory"),
                     source("writing", ["d"], kind="dialect-writing"))
    report = build_worklist(data, PROFILES, limit=1)
    assert report["regions"]["north"]["dialects_without_audio_leads"] == []
    assert report["regions"]["south"]["dialects_not_in_shortlist"] == ["d"]
    assert report["investigation_queue"] == [{"source_id": "both", "regions": ["north", "south"]}]
    assert not report["capture_authorized"] and not report["training_authorized"]
    assert not report["regions"]["north"]["sources"][0]["capture_authorized"]
    assert data["sources"][0]["training_rights"] == "unverified"


def test_diversity_and_reference_exclusion():
    data = catalogue(source("a", ["a"]), source("b", ["a"]),
                     source("c", ["b"], kind="oral-history"),
                     source("reference", ["c"], access="reference-only"))
    report = build_worklist(data, PROFILES, limit=2)
    assert [s["source_id"] for s in report["regions"]["north"]["sources"]] == ["a", "c"]
    assert report["regions"]["south"]["dialects_without_audio_leads"] == ["c", "d"]


def test_duplicate_and_invalid_bounds():
    with pytest.raises(ValueError, match="duplicate"):
        build_worklist(catalogue(source("a", ["a"]), source("a", ["b"])), PROFILES)
    with pytest.raises(ValueError):
        build_worklist(catalogue(), PROFILES, ["missing"])
    with pytest.raises(ValueError):
        build_worklist(catalogue(), PROFILES, limit=True)


def test_bundled_catalogue():
    import json
    from importlib.resources import files
    data = files("gobshite.data")
    cat = json.loads(data.joinpath("regional-source-catalogue.json").read_text(encoding="utf-8"))
    profiles = json.loads(data.joinpath("dialects.json").read_text(encoding="utf-8"))
    result = build_worklist(cat, profiles)
    assert result["investigation_queue"]
    assert len({x["source_id"] for x in result["investigation_queue"]}) == len(result["investigation_queue"])
    assert all(not row["training_authorized"] for r in result["regions"].values() for row in r["sources"])
