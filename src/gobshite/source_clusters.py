"""Conservative lexical leakage guard; not a semantic paraphrase detector.

Exact normalized IDs remain unchanged for existing dataset and DPO contracts.
Explicit family labels and token/bigram similarity connect groups transitively.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from math import ceil
import re
import unicodedata

VERSION = 'lexical-v1'
THRESHOLD = 0.75
_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def tokens(text: str) -> tuple[str, ...]:
    return tuple(_WORD.findall(unicodedata.normalize('NFKC', text).casefold()))


def source_family(provenance: dict) -> str | None:
    # For teacher candidates the family comes from the original source, not
    # the model's output. Review copies this provenance without editing it.
    source = provenance.get('source_provenance', provenance)
    if not isinstance(source, dict):
        raise ValueError('Invalid source provenance')
    family = source.get('source_family')
    if family is not None and (not isinstance(family, str) or not family.strip()):
        raise ValueError('source_family must be a nonempty namespaced string')
    return family


def _features(words: tuple[str, ...]) -> frozenset[tuple[str, ...]]:
    return frozenset((w,) for w in words) | frozenset(zip(words, words[1:]))


def clusters(sources: list[tuple[str, str, str | None]]) -> dict[str, str]:
    """Return source_id -> stable cluster representative (minimum ID).

    Sorted-frequency prefix filtering finds candidates for exact Jaccard
    comparison without enumerating every pair in ordinary corpora. Extremely
    repetitive corpora may still be expensive; no semantic guarantee is made.
    Fuzzy matches are only considered for texts of at least six words.
    """
    parent = {}
    words = {}
    families = {}
    exact = {}

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(a, b):
        a, b = sorted((root(a), root(b)))
        parent[b] = a

    for key, text, family in sorted(sources, key=lambda row: (row[0], row[1], row[2] or '')):
        ws = tokens(text)
        if key in words and words[key] != ws:
            raise ValueError('Conflicting source tokens for source ID')
        parent.setdefault(key, key)
        words[key] = ws
        if ws:
            union(key, exact.setdefault(ws, key))
        if family is not None:
            union(key, families.setdefault(family, key))

    # Index each distinct token sequence only once; exact variants are already linked.
    features = {key: _features(ws) for ws, key in exact.items() if len(ws) >= 6}
    freq = Counter(f for fs in features.values() for f in fs)
    index = defaultdict(list)
    for key in sorted(features, key=lambda k: (len(features[k]), k)):
        fs = features[key]
        prefix = sorted(fs, key=lambda f: (freq[f], f))[:len(fs) - ceil(THRESHOLD * len(fs)) + 1]
        possible = {other for f in prefix for other in index[f] if len(features[other]) >= ceil(THRESHOLD * len(fs))}
        for other in sorted(possible):
            if root(other) == root(key):
                continue
            both = len(fs & features[other])
            if both >= THRESHOLD * (len(fs) + len(features[other]) - both):
                union(key, other)
        for f in prefix:
            index[f].append(key)
    return {k: root(k) for k in sorted(parent)}


def require_disjoint(train: list[dict], evaluation: list[dict], sources: dict[str, str]) -> None:
    """Re-check lexical similarity and declared cluster IDs at training load time."""
    assignments = clusters([(key, text, None) for key, text in sources.items()])
    a = {assignments[r['source_id']] for r in train}
    b = {assignments[r['source_id']] for r in evaluation}
    if a & b:
        raise ValueError('Source leakage between splits (exact or lexical near-duplicate)')
    declared = [{r['source_cluster'] for r in rows if 'source_cluster' in r} for rows in (train, evaluation)]
    if declared[0] & declared[1]:
        raise ValueError('Declared source cluster leakage between splits')
