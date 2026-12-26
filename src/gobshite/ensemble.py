"""Freeze a balanced multi-teacher experiment; never call a provider here."""
from __future__ import annotations

from pathlib import Path
from . import batch
from .dataset import write_jsonl
from .backends import DEFAULT_MODEL

DEFAULTS = {'backend': 'local', 'provider': None, 'model': DEFAULT_MODEL, 'protocol': 'openai',
            'adapter': None, 'revision': None, 'quantize': False, 'seed': 42, 'max_tokens': 1024}


def _config(raw: dict) -> dict:
    if not isinstance(raw, dict) or set(raw) - set(DEFAULTS):
        raise ValueError('Teacher configuration contains unsupported fields (never include credentials or authorisations)')
    if not isinstance(raw.get('model'), str) or not raw['model'].strip() or raw['model'] == 'REPLACE_WITH_APPROVED_MODEL_ID':
        raise ValueError('Each teacher requires an explicit model')
    c = {**DEFAULTS, **raw}
    if c['backend'] not in ('local', 'flowproviders') or c['protocol'] not in ('openai', 'anthropic', 'gemini'):
        raise ValueError('Unknown teacher backend or protocol')
    if any(c[k] is not None and (not isinstance(c[k], str) or not c[k].strip()) for k in ('provider', 'adapter', 'revision')):
        raise ValueError('Invalid teacher option')
    if type(c['seed']) is not int or type(c['max_tokens']) is not int or c['max_tokens'] < 1 or type(c['quantize']) is not bool:
        raise ValueError('Invalid generation limits')
    if c['backend'] == 'flowproviders':
        if not c['provider'] or c['adapter'] or c['revision'] or c['quantize']:
            raise ValueError('Hosted teacher requires provider and model, not local adapter/revision/quantization')
    elif c['provider'] or c['protocol'] != 'openai':
        raise ValueError('Local teacher must not specify hosted provider/protocol')
    return c


def plan(rows: list[dict], teachers: list[dict], output_dir: Path, *, candidates: int = 1, max_jobs: int = 1000) -> dict:
    if not isinstance(teachers, list) or not 1 <= len(teachers) <= 20 or not 1 <= len(rows) <= 1000:
        raise ValueError('Need 1–20 teachers and 1–1000 source/style rows')
    if type(candidates) is not int or not 1 <= candidates <= 20 or type(max_jobs) is not int or not 1 <= max_jobs <= 20000:
        raise ValueError('Invalid ensemble limits')
    configs = [_config(t) for t in teachers]
    if len({batch.digest(c) for c in configs}) != len(configs):
        raise ValueError('Duplicate teacher configurations')
    jobs = len(rows)*len(configs)*candidates
    if jobs > max_jobs:
        raise ValueError(f'Ensemble would plan up to {jobs} jobs, exceeding max-jobs {max_jobs}; split explicitly')
    # Validate every request before writing any journal. Keep original layout/rights.
    from .dataset import source_id
    from .style import Style
    for row in rows:
        source, provenance = row.get('source'), row.get('provenance')
        if not isinstance(source, str) or not source.strip() or not isinstance(provenance, dict) or not provenance.get('origin') or provenance.get('rights') not in {'original', 'public-domain', 'licensed-for-training'}:
            raise ValueError('Every input requires source text and explicit training rights')
        if 'source_id' in row and row['source_id'] != source_id(source):
            raise ValueError('Input source ID mismatch')
        Style.from_dict(row.get('style', {}))
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    journals = []
    for index, c in enumerate(configs, 1):
        name = f'teacher-{index:02d}.sqlite'
        result = batch.plan(output_dir / name, rows, c, candidates=candidates)
        journals.append({'journal': name, 'planned': result['planned'], 'teacher': c})
    report = {'version': 1, 'source_rows': len(rows), 'planned': sum(j['planned'] for j in journals),
              'upper_bound': jobs, 'max_jobs': max_jobs, 'journals': journals,
              'inference_performed': False, 'limitations': 'Call-count plan only; individual journals require fresh authorisation and no automatic retries. Teacher output rights are unverified.'}
    write_jsonl(output_dir / 'manifest.jsonl', [report])
    return report
