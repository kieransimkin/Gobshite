"""Offline, quota-balanced corpus planning and sharded teacher preparation.

The bundled deck and contrast fixtures are original AI-assisted project material,
not an authenticated dialect corpus. No command here calls a model or approves a row.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from hashlib import sha256, file_digest
from importlib.resources import files
import json
from pathlib import Path

from . import batch, ensemble
from .dataset import read_jsonl, source_id, write_jsonl
from .regional_plan import LEVELS
from .source_clusters import clusters, source_family
from .style import DIALECTS, ERAS, Style

PRIORITY = ('east-end-cockney', 'brighton-town-boy')
FUSIONS = ('east-end-cockney', 'brighton-town-boy', 'scouse', 'geordie', 'glaswegian', 'valleys-english', 'belfast')
FOCUS = ('vulgarity', 'absurdity', 'metaphor', 'rhyme', 'alliteration', 'invented_words', 'simplification', 'stupidity')
SOURCE_RIGHTS = {'original', 'public-domain', 'licensed-for-training'}
MAX_ROWS = 50_000


def bundled(name: str) -> list[dict]:
    if name not in ('corpus-sources.jsonl', 'corpus-contrasts.jsonl'):
        raise ValueError('Unknown bundled corpus resource')
    return [json.loads(line) for line in files('gobshite.data').joinpath(name).read_text(encoding='utf-8').splitlines() if line.strip()]


def _hash(path: Path) -> str:
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def _rank(seed: int, label: str, key: str) -> str:
    return sha256(f'{seed}:{label}:{key}'.encode()).hexdigest()


def _deck(rows: list[dict]) -> dict[str, dict]:
    from .benchmark import SOURCES
    deck = {}
    for row in rows:
        text, prov, category = row.get('source'), row.get('provenance'), row.get('category')
        if not isinstance(text, str) or not text.strip() or not isinstance(category, str) or not category.strip():
            raise ValueError('Source deck needs nonempty source and category')
        if not isinstance(prov, dict) or not isinstance(prov.get('origin'), str) or not prov['origin'].strip() or prov.get('rights') not in SOURCE_RIGHTS:
            raise ValueError('Source deck requires explicit source training rights')
        if prov['rights'] != 'original' and (not isinstance(prov.get('rights_note'), str) or not prov['rights_note'].strip()):
            raise ValueError('External sources require a rights_note recording permission and edition')
        key = source_id(text)
        if key != row.get('source_id', key) or key in deck:
            raise ValueError('Duplicate or invalid source ID in deck')
        overrides = row.get('style', {})
        if not isinstance(overrides, dict) or set(overrides) - {'register', 'protected_terms', 'preserve_rhyme_scheme', 'preserve_syllables'}:
            raise ValueError('Source deck style can only specify register, protected terms and prosody constraints')
        style = Style.from_dict(overrides)
        if any(term not in text for term in style.protected_terms):
            raise ValueError('Protected term not present in source')
        deck[key] = {**row, 'source_id': key, 'provenance': {**prov, 'category': category}}
    if not deck:
        raise ValueError('Source deck is empty')
    benchmark = {source_id(text): text for text, _ in SOURCES}
    all_sources = [(k, r['source'], source_family(r['provenance'])) for k, r in deck.items()]
    groups = clusters(all_sources + [(k, v, None) for k, v in benchmark.items()])
    if {groups[k] for k in deck} & {groups[k] for k in benchmark}:
        raise ValueError('Source deck overlaps the independent benchmark')
    if len({groups[k] for k in deck}) != len(deck):
        raise ValueError('Source deck contains near-duplicate or related sources; choose one representative per family')
    return deck


def _sample(deck: dict, count: int, label: str, seed: int, exclude=()) -> list[str]:
    """Round-robin categories, independently hash-shuffled within and across them."""
    excluded = set(exclude)
    strata = defaultdict(list)
    for key, row in deck.items():
        if key not in excluded:
            strata[row['category']].append(key)
    if count > sum(map(len, strata.values())):
        raise ValueError(f'Not enough independent source rows for {label}: requested {count}')
    categories = sorted(strata, key=lambda cat: _rank(seed, label, cat))
    for cat in categories:
        strata[cat].sort(key=lambda key: _rank(seed, label, key), reverse=True)
    chosen = []
    while len(chosen) < count:
        for cat in categories:
            if strata[cat]:
                chosen.append(strata[cat].pop())
                if len(chosen) == count:
                    break
    return chosen


def plan_rows(sources: list[dict], *, per_dialect: int = 16, per_era: int = 12,
              priority_extra: int = 24, per_fusion: int = 8, per_technique: int = 8,
              seed: int = 42, max_rows: int = 6000) -> list[dict]:
    """Matched neutral/playful/crude triples plus isolated technique contrasts.

    Historical profiles use general British rather than guessing modern dialects
    existed unchanged. Explicitly labelled fusion rows are the exception.
    """
    params = (per_dialect, per_era, priority_extra, per_fusion, per_technique)
    if any(type(v) is not int or v < 0 for v in params) or min(per_dialect, per_era) < 1:
        raise ValueError('Quotas must be nonnegative integers; dialect and era quotas must be positive')
    if type(seed) is not int or type(max_rows) is not int or not 1 <= max_rows <= MAX_ROWS:
        raise ValueError('Invalid seed or row budget')
    total = 3 * (len(DIALECTS) * per_dialect + (len(ERAS) - 1) * per_era + len(PRIORITY) * priority_extra + len(FUSIONS) * per_fusion) + 2 * len(FOCUS) * per_technique
    if total > max_rows:
        raise ValueError(f'Plan requires {total} rows, exceeding max-rows {max_rows}; adjust quotas explicitly')
    deck = _deck(sources)
    result, seen = [], set()

    def add(key, axis, label, level, settings, **target):
        src = deck[key]
        overrides = {**src.get('style', {}), **target, **settings}
        style = Style.from_dict(overrides).to_dict()
        identity = batch.digest([key, style])
        if identity in seen:
            raise ValueError('Corpus plan produced duplicate source/style request')
        seen.add(identity)
        result.append({'source_id': key, 'source': src['source'], 'style': style,
                       'provenance': src['provenance'], 'plan': {'axis': axis, 'target': label, 'level': level,
                       'category': src['category'], 'authenticity': 'pending-review', 'request_id': identity}})

    def triple(keys, axis, label, **target):
        for key in keys:
            for level, settings in LEVELS.items():
                add(key, axis, label, level, settings, **target)

    for dialect in DIALECTS:
        chosen = _sample(deck, per_dialect, f'dialect:{dialect}', seed)
        triple(chosen, 'dialect', dialect, dialect=dialect, era='contemporary')
        if dialect in PRIORITY and priority_extra:
            triple(_sample(deck, priority_extra, f'priority:{dialect}', seed, chosen),
                   'priority', dialect, dialect=dialect, era='contemporary')
    for era in ERAS:
        if era != 'contemporary':
            triple(_sample(deck, per_era, f'era:{era}', seed), 'era', era,
                   dialect='general-british', era=era, register='theatrical' if era == 'shakespearean' else 'general')
    for dialect in FUSIONS:
        triple(_sample(deck, per_fusion, f'fusion:{dialect}', seed), 'fusion', dialect,
               era='shakespearean', year=1600, dialect='general-british', fusion_dialect=dialect,
               fusion_era='contemporary', authenticity='fusion', register='theatrical')
    # Isolate one technique, including profanity independent of stupidity.
    # Use neutral baseline with a different dialect strength from the triple.
    # Reuse no source/style baseline between technique axes.
    focus_used = set()
    for technique in FOCUS:
        keys = _sample(deck, per_technique, f'focus:{technique}', seed, focus_used)
        focus_used.update(keys)
        for key in keys:
            base = {**LEVELS['neutral'], 'dialect_strength': 65}
            add(key, 'technique', technique, 'off', {**base, technique: 0}, dialect='general-british', era='contemporary')
            add(key, 'technique', technique, 'high', {**base, technique: 95}, dialect='general-british', era='contemporary')
    assert len(result) == total
    # Mix axes/dialects/genres across shards so an early batch is not London-only.
    return sorted(result, key=lambda r: _rank(seed, 'shard-order', r['plan']['request_id']))


def coverage(rows: list[dict]) -> dict:
    return {'rows': len(rows), 'independent_sources': len({r['source_id'] for r in rows}),
            'by_axis': dict(Counter(r['plan']['axis'] for r in rows)),
            'by_dialect': dict(Counter(r['style']['dialect'] for r in rows)),
            'by_era': dict(Counter(r['style']['era'] for r in rows)),
            'by_category': dict(Counter(r['plan']['category'] for r in rows)),
            'by_level': dict(Counter(r['plan']['level'] for r in rows))}


def prompt_environment() -> dict:
    from .lexicon import load_pack
    from .regions import profiles
    from .prompt import SYSTEM
    return {'lexicon_sha256': batch.digest(load_pack()), 'profiles_sha256': batch.digest(profiles()),
            'system_sha256': batch.digest(SYSTEM)}


def write_plan(output: Path, sources: list[dict], *, shard_size: int = 500, **kwargs) -> dict:
    if type(shard_size) is not int or not 1 <= shard_size <= 1000:
        raise ValueError('Shard size must be 1–1000')
    rows = plan_rows(sources, **kwargs)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    shards = []
    for i, start in enumerate(range(0, len(rows), shard_size), 1):
        path = output / f'shard-{i:04d}.jsonl'
        part = rows[start:start + shard_size]
        write_jsonl(path, part)
        shards.append({'file': path.name, 'rows': len(part), 'sha256': _hash(path)})
    report = {'version': 1, **coverage(rows), 'shards': shards, 'source_deck_sha256': batch.digest(sources),
              'settings': {'shard_size': shard_size, **kwargs}, 'prompt_environment': prompt_environment(), 'inference_performed': False,
              'limitations': 'Planned requests only. No generated outputs, approval, historical verification or spending authorisation.'}
    write_jsonl(output / 'manifest.jsonl', [report])
    return report


def load_plan(path: Path) -> tuple[dict, list[list[dict]]]:
    path = Path(path)
    manifests = read_jsonl(path / 'manifest.jsonl')
    if len(manifests) != 1 or manifests[0].get('version') != 1:
        raise ValueError('Incomplete or unsupported corpus plan')
    report = manifests[0]
    shards = report['shards']
    if not isinstance(shards, list) or not shards or len(shards) > MAX_ROWS:
        raise ValueError('Invalid corpus shard inventory')
    loaded, seen = [], set()
    for i, entry in enumerate(shards, 1):
        if entry['file'] != f'shard-{i:04d}.jsonl':
            raise ValueError('Invalid shard path or ordering')
        file = path / entry['file']
        if _hash(file) != entry['sha256']:
            raise ValueError('Corpus shard hash mismatch')
        rows = read_jsonl(file)
        if not 1 <= len(rows) <= 1000 or len(rows) != entry['rows']:
            raise ValueError('Corpus shard count mismatch')
        for row in rows:
            identity = batch.digest([source_id(row['source']), Style.from_dict(row['style']).to_dict()])
            if source_id(row['source']) != row['source_id'] or row['plan']['request_id'] != identity or identity in seen:
                raise ValueError('Duplicate or invalid corpus request')
            if row['provenance'].get('rights') not in SOURCE_RIGHTS or not row['provenance'].get('origin'):
                raise ValueError('Unverified source training rights')
            seen.add(identity)
        loaded.append(rows)
    if len(seen) != report['rows'] or len(seen) > MAX_ROWS or any(report[k] != v for k, v in coverage([r for part in loaded for r in part]).items()):
        raise ValueError('Corpus plan coverage mismatch')
    return report, loaded


def teacher_journals(plan_dir: Path, teachers: list[dict], output: Path, *, candidates: int, max_jobs: int) -> dict:
    """Prepare every shard with a single aggregate submission-count cap."""
    report, shards = load_plan(plan_dir)
    environment = prompt_environment()
    if report.get('prompt_environment') != environment:
        raise ValueError('Prompt environment changed since planning; create a new plan')
    if not isinstance(teachers, list) or not 1 <= len(teachers) <= 20:
        raise ValueError('Need 1–20 explicit teachers')
    configs = [ensemble._config(t) for t in teachers]
    if len({batch.digest(c) for c in configs}) != len(configs):
        raise ValueError('Duplicate teacher configurations')
    if type(candidates) is not int or not 1 <= candidates <= 20 or type(max_jobs) is not int or not 1 <= max_jobs <= 200_000:
        raise ValueError('Invalid candidate count or explicit global max-jobs cap')
    jobs = report['rows'] * len(configs) * candidates
    if jobs > max_jobs or max(map(len, shards)) * len(configs) * candidates > 20_000:
        raise ValueError(f'Plan would require {jobs} submissions; exceeds global cap or per-shard limit')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    parts = []
    for i, rows in enumerate(shards, 1):
        if prompt_environment() != environment:
            raise ValueError('Prompt environment changed while freezing journals; do not execute incomplete corpus')
        name = f'shard-{i:04d}'
        result = ensemble.plan(rows, configs, output / name, candidates=candidates, max_jobs=len(rows)*len(configs)*candidates)
        parts.append({'directory': name, 'planned': result['planned'], 'journals': result['journals']})
    if prompt_environment() != environment:
        raise ValueError('Prompt environment changed while freezing journals; do not execute incomplete corpus')
    manifest = {'version': 1, 'plan_sha256': _hash(Path(plan_dir) / 'manifest.jsonl'),
                'planned': sum(p['planned'] for p in parts), 'upper_bound': jobs, 'max_jobs': max_jobs,
                'shards': parts, 'inference_performed': False, 'limitations': 'Explicit per-run authorisation still required; no calls made and no spend guaranteed.'}
    write_jsonl(output / 'manifest.jsonl', [manifest])
    return manifest


def review_coverage(plan_dir: Path, journal: Path) -> dict:
    """Report unique planned styles with actual imported/approved rewrites.

    Many alternatives for one source/style count once toward request coverage;
    candidates outside the plan are counted separately. Not a quality metric.
    """
    from .review import entries
    report, shards = load_plan(plan_dir)
    planned = {r['plan']['request_id']: r for shard in shards for r in shard}
    seen, approved, rejected = set(), set(), set()
    unmatched = 0
    candidates = Counter()
    for entry in entries(journal):
        row = entry['original']
        identity = batch.digest([row['source_id'], Style.from_dict(row['style']).to_dict()])
        if identity not in planned or planned[identity]['source'] != row['source']:
            unmatched += 1
            continue
        seen.add(identity)
        candidates[entry['status']] += 1
        if entry['status'] == 'approved':
            approved.add(identity)
        elif entry['status'] == 'rejected':
            rejected.add(identity)
    result = {}
    axes = {'dialect': lambda r: r['style']['dialect'], 'era': lambda r: r['style']['era'],
            'category': lambda r: r['plan']['category'], 'level': lambda r: r['plan']['level'],
            'axis': lambda r: r['plan']['axis'], 'target': lambda r: r['plan']['axis'] + ':' + r['plan']['target']}
    for axis, getter in axes.items():
        counts = defaultdict(lambda: {'planned': 0, 'imported': 0, 'approved': 0})
        for identity, row in planned.items():
            group = counts[getter(row)]
            group['planned'] += 1
            group['imported'] += int(identity in seen)
            group['approved'] += int(identity in approved)
        result[axis] = dict(sorted(counts.items()))
    return {'planned': report['rows'], 'imported_request_groups': len(seen), 'approved_request_groups': len(approved),
            'rejected_without_approval_groups': len(rejected - approved), 'matched_candidates': dict(candidates),
            'unmatched_candidates': unmatched, 'breakdown': result,
            'limitations': 'Review-journal coverage only; no model quality or legal certification.'}
