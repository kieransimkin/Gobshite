"""Balanced source × regional target × era × independent comedy level planning."""
from __future__ import annotations

from itertools import product
from .dataset import source_id
from .regions import profiles
from .style import ERAS, Style

LEVELS = {
    'neutral': dict(stupidity=0, vulgarity=0, absurdity=0, metaphor=0, rhyme=0, alliteration=0, invented_words=0, simplification=20),
    'playful': dict(stupidity=65, vulgarity=20, absurdity=60, metaphor=70, rhyme=25, alliteration=45, invented_words=40, simplification=50),
    'crude': dict(stupidity=90, vulgarity=90, absurdity=85, metaphor=85, rhyme=45, alliteration=75, invented_words=75, simplification=65),
}


def plan(rows: list[dict], *, dialects: list[str] | None = None, eras: list[str] | None = None,
         levels: list[str] | None = None, max_rows: int = 1000) -> list[dict]:
    catalogue = profiles()
    dialects = list(catalogue) if dialects is None else list(dict.fromkeys(dialects))
    eras = ['contemporary'] if eras is None else list(dict.fromkeys(eras))
    levels = list(LEVELS) if levels is None else list(dict.fromkeys(levels))
    if not dialects or not eras or not levels or not all(d in catalogue for d in dialects) or not all(e in ERAS for e in eras) or not all(l in LEVELS for l in levels):
        raise ValueError('Select valid nonempty dialect, era and comedy-level sets')
    if type(max_rows) is not int or not 1 <= max_rows <= 1000:
        raise ValueError('max_rows must be 1–1000 (split larger plans explicitly)')
    sources = {}
    for row in rows:
        source, provenance = row.get('source'), row.get('provenance')
        if not isinstance(source,str) or not source.strip() or not isinstance(provenance,dict) or not provenance.get('origin') or provenance.get('rights') not in {'original','public-domain','licensed-for-training'}:
            raise ValueError('All sources need text and explicit training rights')
        # Same canonical ID but different spelling/layout/provenance is not silently merged.
        key = source_id(source)
        if key in sources and sources[key] != (source,provenance):
            raise ValueError('Conflicting source or provenance for normalized source ID')
        sources[key] = (source,provenance)
    if not sources:
        raise ValueError('Need at least one source')
    total = len(sources)*len(dialects)*len(eras)*len(levels)
    if total > max_rows:
        raise ValueError(f'Plan would contain {total} rows; limit {max_rows}. Split sources/dialects/eras rather than silently truncate.')
    result = []
    # Interleave dialects first so every source/level group is balanced.
    for (key,(source,provenance)), era, level, dialect in product(sources.items(),eras,levels,dialects):
        style = Style(era=era, dialect=dialect, authenticity='period-inspired', **LEVELS[level])
        result.append({'source_id':key,'source':source,'style':style.to_dict(),'provenance':provenance,
                       'plan':{'level':level,'dialect_review':catalogue[dialect]['review'],'historical_authenticity':'unverified'}})
    return result
