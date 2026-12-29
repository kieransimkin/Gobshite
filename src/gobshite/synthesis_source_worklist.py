"""Offline non-commercial regional speech source research worklist.

Ranks catalogue leads for investigation, not capture or training. No network,
grant creation, media access, or runtime configuration writes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from importlib.resources import files

SCHEMA = "gobshite.synthesis-source-worklist.v1"
ACCESS = {"catch-up-lead": 0, "archive-lead": 0, "dataset-lead": 1,
          "youtube-lead": 1, "live-stream-lead": 2, "resolve-programme": 3,
          "review-required": 4}
AUDIO_KINDS = {"community-radio", "local-radio", "local-news", "local-tv",
               "creator-interviews", "oral-history", "dialect-corpus",
               "pronunciation-corpus"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


def build_worklist(catalogue, profiles, regions=None, *, limit=8):
    if catalogue.get("schema") != "gobshite.regional-source-catalogue.v1":
        raise ValueError("Unsupported catalogue schema")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Choose 1–50 sources per region")
    dialects = {key: value["region"].lower().replace(" ", "-")
                for key, value in profiles.items() if value["kind"] == "regional-target"}
    selected = sorted(set(dialects.values() if regions is None else regions))
    if not selected or not set(selected) <= set(dialects.values()):
        raise ValueError("Choose canonical regional target names")
    source_ids = set()
    candidates = {region: [] for region in selected}
    for row in catalogue["sources"]:
        sid = row["id"]
        if not sid or sid in source_ids:
            raise ValueError("Missing or duplicate source ID")
        source_ids.add(sid)
        if (row["kind"] not in AUDIO_KINDS or row["access"] not in ACCESS
                or row["status"] not in {"research-lead", "archive-only"}):
            continue
        for region in selected:
            matches = sorted({d for d in row["candidate_dialects"]
                              if dialects.get(d) == region})
            if not matches:
                continue
            candidates[region].append({
                "source_id": sid, "name": row["name"], "kind": row["kind"],
                "candidate_dialects": matches, "url": row["url"],
                "references": row["references"], "programmes": row["programmes"],
                "access": row["access"], "status": row["status"],
                "evidence": row["evidence"], "research_date": row["research_date"],
                "note": row["note"], "rights_note": row["rights_note"],
                "catalogue_training_rights": row["training_rights"],
                "next_action": "verify-publication-and-document-research-basis",
                "capture_authorized": False, "training_authorized": False,
            })
    results = {}
    for region in selected:
        pool = candidates[region]
        wanted = {d for d, r in dialects.items() if r == region}
        covered = set()
        kinds = set()
        chosen = []
        remaining = list(pool)
        while remaining and len(chosen) < limit:
            def rank(row):
                # Prefer direct publisher evidence, then expand dialect and
                # source-type diversity before choosing easier access leads.
                return (row["evidence"] != "publisher",
                        -len(set(row["candidate_dialects"]) - covered),
                        row["kind"] in kinds, ACCESS[row["access"]],
                        row["source_id"])
            row = min(remaining, key=rank)
            remaining.remove(row)
            chosen.append(row)
            covered.update(row["candidate_dialects"])
            kinds.add(row["kind"])
        available = {d for row in pool for d in row["candidate_dialects"]}
        results[region] = {
            "candidate_count": len(pool), "selected_count": len(chosen),
            "dialects_without_audio_leads": sorted(wanted - available),
            "dialects_not_in_shortlist": sorted(wanted - covered),
            "sources": chosen,
        }
    # Round-robin investigations, sparsest regions first; investigate a
    # cross-region source only once while keeping all its region associations.
    order = sorted(selected, key=lambda r: (len(candidates[r]), r))
    queue = {}
    for index in range(limit):
        for region in order:
            rows = results[region]["sources"]
            if index < len(rows):
                sid = rows[index]["source_id"]
                queue.setdefault(sid, []).append(region)
    return {
        "schema": SCHEMA, "purpose": "non-commercial-research",
        "catalogue_sha256": digest(catalogue), "profiles_sha256": digest(profiles),
        "regions": results,
        "investigation_queue": [{"source_id": sid, "regions": sorted(rs)}
                                for sid, rs in queue.items()],
        "capture_authorized": False, "training_authorized": False,
        "hypotheses_only": True,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", action="append",
                        help="Canonical region (repeat); default all")
    parser.add_argument("--limit", type=int, default=8)
    args = parser.parse_args(argv)
    data = files("gobshite.data")
    try:
        catalogue = json.loads(data.joinpath("regional-source-catalogue.json").read_text(encoding="utf-8"))
        profiles = json.loads(data.joinpath("dialects.json").read_text(encoding="utf-8"))
        result = build_worklist(catalogue, profiles, args.region, limit=args.limit)
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
