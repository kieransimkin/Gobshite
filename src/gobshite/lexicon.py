from __future__ import annotations

import json
from importlib.resources import files
from .style import ERAS, Style


def load_lexicon() -> list[dict]:
    return json.loads(files("gobshite.data").joinpath("lexicon.json").read_text(encoding="utf-8"))


def retrieve(style: Style, entries: list[dict] | None = None, limit: int = 12) -> list[dict]:
    """Only strict mode requires attestation; other modes label suggestions honestly."""
    entries = load_lexicon() if entries is None else entries
    targets = [(style.era, style.dialect, style.year)]
    if style.authenticity == "fusion":
        targets.append((style.fusion_era or style.era, style.fusion_dialect or style.dialect, None))
    ranked = []
    for item in entries:
        if item["vulgarity"] > style.vulgarity:
            continue
        if style.authenticity == "strict" and (item.get("status") != "attested" or not item.get("sources") or item.get("first_attested") is None):
            continue
        scores = []
        for era, dialect, year in targets:
            if dialect not in item["dialects"] and "general-british" not in item["dialects"]:
                continue
            if era not in item["eras"]:
                continue
            start, end = ERAS[era]
            first, last = item.get("first_attested"), item.get("last_attested")
            # An attestation is a lower bound on documented use, not proof of uninterrupted use.
            if style.authenticity == "strict":
                if year is not None and (first > year or (last is not None and last < year)):
                    continue
                if year is None and ((end is not None and first > end) or (last is not None and last < start)):
                    continue
            scores.append(2 + (3 if dialect in item["dialects"] and dialect != "general-british" else 0)
                          + (1 if style.register in item.get("registers", []) else 0))
        if scores:
            ranked.append((max(scores), item))
    ranked.sort(key=lambda pair: (-pair[0], pair[1]["expression"].casefold()))
    return [item for _, item in ranked[:max(0, limit)]]
