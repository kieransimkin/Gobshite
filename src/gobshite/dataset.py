from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Iterable
from .prompt import messages
from .style import Style
from .validate import validate

# Dataset IDs group all variants of a source so no source crosses train/eval.
def source_id(source: str) -> str:
    return hashlib.sha256(" ".join(source.split()).casefold().encode("utf-8")).hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8-sig") as stream:
        for i, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("expected object")
            except ValueError as exc:
                raise ValueError(f"{path}:{i}: {exc}") from exc
            rows.append(row)
    return rows


def write_jsonl(path: Path, rows: Iterable[dict], *, overwrite: bool = False) -> None:
    """Publish a complete file using an owned sibling temp; never delete a shared temp tree."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(name, path)
        else:
            # Atomic no-clobber publication on supported local filesystems.
            os.link(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def check_record(row: dict) -> tuple[Style, str, str]:
    source, output = row.get("source"), row.get("output")
    if not isinstance(source, str) or not source.strip() or not isinstance(output, str) or not output.strip():
        raise ValueError("source and output must be non-empty text")
    style = Style.from_dict(row.get("style", {}))
    if row.get("source_id") != source_id(source):
        raise ValueError("source_id does not match source")
    if row.get("review") not in {"pending", "approved", "rejected"}:
        raise ValueError("review must be pending, approved or rejected")
    provenance = row.get("provenance")
    if not isinstance(provenance, dict) or not provenance.get("origin") or not provenance.get("rights"):
        raise ValueError("provenance must declare origin and rights")
    if row["review"] == "approved":
        if provenance.get("rights") not in {"original", "public-domain", "licensed-for-training"}:
            raise ValueError("approved records require explicit training rights")
        verdict = validate(source, output, style)
        if not verdict.passed or "unchanged_output" in verdict.warnings:
            raise ValueError(f"approved record fails validation: {verdict.to_dict()}")
    return style, source, output


def prepare(rows: Iterable[dict], *, eval_fraction: float = 0.2, seed: int = 42) -> tuple[list[dict], list[dict]]:
    if not 0 < eval_fraction < 1:
        raise ValueError("eval_fraction must be between 0 and 1")
    grouped: dict[str, list[dict]] = {}
    seen = set()
    sources = []
    from .source_clusters import clusters, source_family
    for row in rows:
        style, source, output = check_record(row)
        if row["review"] != "approved":
            continue
        sources.append((row["source_id"], source, source_family(row["provenance"])))
        prompt = messages(source, style)
        completion = [{"role": "assistant", "content": output}]
        key = json.dumps([prompt, completion], ensure_ascii=False, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        grouped.setdefault(row["source_id"], []).append({"source_id": row["source_id"], "prompt": prompt, "completion": completion})
    assignments = clusters(sources)
    by_cluster: dict[str, list[dict]] = {}
    for key, examples in grouped.items():
        by_cluster.setdefault(assignments[key], []).extend(
            {**r, "source_cluster": assignments[key]} for r in examples)
    if len(by_cluster) < 2:
        raise ValueError("Need approved examples from at least two independent source clusters")
    order = sorted(by_cluster, key=lambda key: hashlib.sha256(f"{seed}:{key}".encode()).hexdigest())
    count = max(1, min(len(order) - 1, round(len(order) * eval_fraction)))
    return ([r for k in order[count:] for r in by_cluster[k]], [r for k in order[:count] for r in by_cluster[k]])


def preference_record(row: dict, chosen: str, rejected: str) -> dict:
    style, source, _ = check_record(row)
    if row["review"] != "approved":
        raise ValueError("Preference source must be approved")
    if not chosen.strip() or not rejected.strip() or chosen.strip() == rejected.strip():
        raise ValueError("Preference requires two distinct non-empty rewrites")
    if not validate(source, chosen, style).passed:
        raise ValueError("Chosen rewrite fails structural validation")
    return {"source_id": row["source_id"], "prompt": messages(source, style),
            "chosen": [{"role": "assistant", "content": chosen}],
            "rejected": [{"role": "assistant", "content": rejected}],
            "provenance": row["provenance"], "review": "pending"}
