"""Explicit editorial dialect targets, not a scientific taxonomy."""
from __future__ import annotations

import json
from importlib.resources import files

from .style import DIALECTS, Style


def profiles() -> dict[str, dict]:
    result = json.loads(files('gobshite.data').joinpath('dialects.json').read_text(encoding='utf-8'))
    if set(result) != set(DIALECTS):
        raise ValueError('Dialect catalogue and Style choices differ')
    return result


def profile(dialect: str) -> dict:
    return profiles()[dialect]


def guidance(style: Style) -> list[dict]:
    catalogue = profiles()
    keys = [style.dialect]
    if style.fusion_dialect and style.fusion_dialect not in keys:
        keys.append(style.fusion_dialect)
    return [{'id': key, 'label': catalogue[key]['label'], 'kind': catalogue[key]['kind'],
             'review': catalogue[key]['review'], 'guidance': catalogue[key]['notes']}
            for key in keys]


def coverage(entries: list[dict] | None = None) -> list[dict]:
    from .lexicon import load_lexicon
    entries = load_lexicon() if entries is None else entries
    return [{'id': key, **value,
             'lexical_entries': sum(key in e['dialects'] for e in entries),
             'sourced_entries': sum(key in e['dialects'] and bool(e.get('observations')) for e in entries),
             'dated_entries': sum(key in e['dialects'] and any(o.get('start') is not None for o in e.get('observations', [])) for e in entries)}
            for key, value in profiles().items()]
