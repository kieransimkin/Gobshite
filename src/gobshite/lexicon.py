from __future__ import annotations

import json
import os
import re
from collections import Counter
from importlib.resources import files
from pathlib import Path
from .style import DIALECTS, ERAS, REGISTERS, Style

RIGHTS = {'original', 'public-domain', 'licensed-for-training', 'reference-only'}
STATUSES = {'illustrative', 'invented', 'referenced', 'attested'}
OBSERVATION_KINDS = {'documented-use', 'approximate-composition', 'dictionary-edition', 'secondary-dictionary-citation', 'metalinguistic-discussion', 'undated-reference'}


def bundled_pack() -> dict:
    data = files('gobshite.data')
    return {'version': 1, 'sources': json.loads(data.joinpath('sources.json').read_text(encoding='utf-8')),
            'entries': json.loads(data.joinpath('lexicon.json').read_text(encoding='utf-8'))}


def _key(entry: dict) -> tuple:
    return (entry['expression'].casefold(), entry['meaning'].casefold(), tuple(sorted(entry['dialects'])), tuple(sorted(entry['eras'])))


def validate_pack(pack: dict) -> None:
    if not isinstance(pack, dict) or pack.get('version') != 1 or not isinstance(pack.get('sources'), dict) or not isinstance(pack.get('entries'), list):
        raise ValueError('Expected a version 1 lexicon pack with sources and entries')
    for key, source in pack['sources'].items():
        if (not isinstance(key, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]*', key) or not isinstance(source, dict)
                or source.get('rights') not in RIGHTS or not all(isinstance(source.get(x), str) and source[x].strip() for x in ('title', 'note'))
                or not ((isinstance(source.get('url'),str) and source['url'].startswith('https://'))
                        or (source.get('url') is None and source.get('rights') in {'original','licensed-for-training'}))):
            raise ValueError(f'Invalid source or rights: {key}')
    keys = set()
    for e in pack['entries']:
        if not isinstance(e, dict) or not all(isinstance(e.get(k), str) and e[k].strip() for k in ('expression', 'meaning')):
            raise ValueError('Invalid lexical entry')
        for name, choices in [('dialects', DIALECTS), ('eras', ERAS), ('registers', REGISTERS)]:
            values = e.get(name)
            if not isinstance(values, list) or not values or any(not isinstance(x, str) or x not in choices for x in values) or len(set(values)) != len(values):
                raise ValueError(f'Invalid {name} for {e["expression"]}')
        if e.get('status') not in STATUSES or type(e.get('vulgarity')) is not int or not 0 <= e['vulgarity'] <= 100:
            raise ValueError('Invalid entry status or vulgarity')
        # Do not encode earliest/latest claims from a mere observation.
        if e.get('first_attested') is not None or e.get('last_attested') is not None:
            raise ValueError('Use observations, not unsupported first/last attestation claims')
        observations = e.get('observations', [])
        if not isinstance(observations, list):
            raise ValueError('observations must be an array')
        sources = e.get('sources', [])
        if not isinstance(sources, list) or any(not isinstance(s,str) or s not in pack['sources'] for s in sources):
            raise ValueError('Unknown lexical source')
        for o in observations:
            if not isinstance(o,dict) or o.get('source') not in sources or o.get('kind') not in OBSERVATION_KINDS or not isinstance(o.get('locator'),str) or not o['locator'].strip():
                raise ValueError('Invalid observation source, kind or locator')
            start, end = o.get('start'), o.get('end')
            if (start is None) != (end is None) or (start is not None and (type(start) is not int or type(end) is not int or not 450 <= start <= end <= 2100)):
                raise ValueError('Observation requires both dates or neither')
            if (o['kind'] == 'undated-reference') != (start is None):
                raise ValueError('Undated reference must not have dates; other observation kinds require dates')
        if e['status'] == 'attested' and not any(o.get('start') is not None for o in observations):
            raise ValueError('Attested status requires a dated observation')
        if e['status'] == 'referenced' and not observations:
            raise ValueError('Referenced status requires a locator')
        if e['status'] in {'illustrative','invented'} and observations:
            raise ValueError('Illustrative/invented entry cannot claim evidence')
        if set(sources) != {o['source'] for o in observations}:
            raise ValueError('Sources must match observation references')
        if 'not_before' in e and (type(e['not_before']) is not int or not 450 <= e['not_before'] <= 2100 or not sources):
            raise ValueError('A lower compatibility bound requires source references')
        variants = e.get('variants',[])
        if not isinstance(variants,list) or any(not isinstance(v,str) or not v.strip() for v in variants):
            raise ValueError('Invalid spelling variants')
        key = _key(e)
        if key in keys:
            raise ValueError(f'Duplicate lexicon sense: {e["expression"]}')
        keys.add(key)


def merge_packs(base: dict, extension: dict) -> dict:
    validate_pack(base)
    validate_pack(extension)
    sources = dict(base['sources'])
    for key, value in extension['sources'].items():
        if key in sources and sources[key] != value:
            raise ValueError(f'Conflicting source: {key}')
        sources[key] = value
    entries = {_key(e): e for e in base['entries']}
    for entry in extension['entries']:
        key = _key(entry)
        if key in entries and entries[key] != entry:
            raise ValueError(f'Conflicting entry: {entry["expression"]}; use a separate reviewed pack revision')
        entries[key] = entry
    result = {'version': 1, 'sources': sources, 'entries': list(entries.values())}
    validate_pack(result)
    return result


def load_pack() -> dict:
    override = os.environ.get('GOBSHITE_LEXICON_PACK')
    if override:
        result = json.loads(Path(override).read_text(encoding='utf-8-sig'))
    else:
        result = bundled_pack()
    validate_pack(result)
    return result


def load_lexicon() -> list[dict]:
    return load_pack()['entries']


def _period(era: str, year: int | None) -> tuple[int, int]:
    start, end = ERAS[era]
    return (year, year) if year is not None else (start, end or 2100)


def _targets(style: Style) -> list[tuple[str, str, int | None]]:
    targets = [(style.era, style.dialect, style.year)]
    if style.authenticity == 'fusion':
        targets.append((style.fusion_era or style.era, style.fusion_dialect or style.dialect, None))
    return targets


def _observation_matches(item: dict, era: str, year: int | None) -> bool:
    start, end = _period(era, year)
    return any(o.get('start') is not None and o['start'] <= end and o['end'] >= start for o in item.get('observations',[]))


def retrieve(style: Style, entries: list[dict] | None = None, limit: int = 12) -> list[dict]:
    """Strict mode requires a dated observation overlapping the requested period.

    Observed usage is not proof of the first or last use or of every speaker's usage.
    """
    entries = load_lexicon() if entries is None else entries
    ranked = []
    for item in entries:
        if item['vulgarity'] > style.vulgarity:
            continue
        scores = []
        for era, dialect, year in _targets(style):
            exact = dialect in item['dialects']
            if not exact and (style.authenticity == 'strict' or 'general-british' not in item['dialects']):
                continue
            if era not in item['eras']:
                continue
            if style.authenticity == 'strict' and (item['status'] != 'attested' or not _observation_matches(item, era, year)):
                continue
            if item.get('not_before', 450) > _period(era, year)[1]:
                continue
            scores.append(2 + (4 if exact and dialect != 'general-british' else 0)
                          + (1 if style.register in item.get('registers',[]) else 0)
                          + (2 if item['status'] == 'attested' else 1 if item['status'] == 'referenced' else 0))
        if scores:
            ranked.append((max(scores),item))
    ranked.sort(key=lambda pair: (-pair[0],pair[1]['expression'].casefold()))
    result, seen = [], set()
    for _, item in ranked:
        key = (item['expression'].casefold(),item['meaning'].casefold())
        if key not in seen and len(result) < max(0,limit):
            result.append(item)
            seen.add(key)
    return result


def _normal(text: str) -> str:
    return text.casefold().replace('’', "'").replace('‘', "'")


def audit(source: str, output: str, style: Style, entries: list[dict] | None = None) -> list[dict]:
    """Audit introduced known expressions only; sense and full historical grammar require review."""
    entries = load_lexicon() if entries is None else entries
    groups: dict[str,list[dict]] = {}
    for e in entries:
        # Avoid ambiguous single-word aliases such as apples; audit only full headwords.
        groups.setdefault(_normal(e['expression']),[]).append(e)
    original, generated = _normal(source), _normal(output)
    findings = []
    for expr, senses in sorted(groups.items()):
        pattern = r'(?<!\w)' + re.escape(expr) + r'(?!\w)'
        count = len(re.findall(pattern, generated)) - len(re.findall(pattern, original))
        if count <= 0:
            continue
        compatible = retrieve(style, senses, limit=len(senses))
        if compatible:
            status = 'documented-match' if any(e['status']=='attested' and any(_observation_matches(e,era,year) and dialect in e['dialects'] for era,dialect,year in _targets(style)) for e in compatible) else 'suggested-not-verified'
        elif all(e.get('not_before',450) > _period(era,year)[1] for e in senses for era,_,year in _targets(style)):
            status = 'possible-anachronism'
        else:
            status = 'no-matching-evidence'
        findings.append({'expression':expr, 'introduced_count':count, 'status':status, 'sources':sorted({s for e in senses for s in e.get('sources',[])})})
    return findings
