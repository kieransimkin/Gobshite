"""Read-only replay of saved adapters, with a predeclared independent holdout."""
from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from .benchmark import cases, check_disjoint, compare
from .dataset import source_id, write_jsonl
from .dpo import sha256
from .export import inspect_run
from .qualify import CASES, save_json
from .training_qualification import compare_reports


def smoke_cases():
    return [{'case_id': f'smoke-{i+1}', 'source_id': source_id(source),
             'source': source, 'style': style.to_dict(),
             'provenance': {'origin': 'original qualification smoke fixture', 'rights': 'evaluation-only'}}
            for i, (source, style) in enumerate(CASES)]


def preserve_receipts(root):
    """Hash the complete existing run, not only its adapter weights."""
    hashes = {}
    for path in sorted(root.rglob('*')):
        if path.is_symlink() or path.is_junction():
            raise ValueError('Preserved run must not contain filesystem links')
        if path.is_file():
            hashes[path.relative_to(root).as_posix()] = sha256(path)
    return hashes


def summarize(report):
    failures, validation, budget = Counter(), Counter(), Counter()
    for item in report['cases']:
        generation = item.get('generation') or {}
        if 'error' in item:
            failures[generation.get('reason') or item['error']] += 1
        for reason in item.get('validation', {}).get('errors', []):
            # Protected term errors may contain actual source text.
            validation[reason.split(':', 1)[0]] += 1
        profile = (item.get('encoder_prompt_budget') or {}).get('profile')
        if profile:
            budget[profile] += 1
    return {**{key: report[key] for key in ('total', 'completed', 'structural_passes',
                                          'changed_passes', 'distinct_sources')},
            'generation_failures': dict(failures), 'validation_failures': dict(validation),
            'prompt_profiles': dict(budget),
            'generation_seconds': report['generation_seconds'],
            'cuda_peak_allocated_bytes': report.get('cuda_peak_allocated_bytes')}


def _verified_report(path, fixture, rows, parent, hashes, *, candidate, tokens, greedy, input_limit, seed, device):
    report = json.loads(path.read_text(encoding='utf-8'))
    settings = {'max_tokens': tokens, 'seed': seed, 'temperature': None if greedy else .8,
                'top_p': None if greedy else .9, 'greedy': greedy,
                'max_input_tokens': input_limit, 'protocol': 'diagnostic-v2'}
    if (report['model'] != parent['model'] or report['revision'] != parent['resolved_revision']
            or report['quantize'] != parent['qlora'] or report['fixture_sha256'] != sha256(fixture)
            or report['generation_settings'] != settings
            or report['adapter_sha256'] != (hashes if candidate else None)
            or report['stage'] != (parent.get('stage', 'sft') if candidate else 'prompted')
            or report['device'].split(':')[0] != device
            or not report['exact_training_overlap_checked']):
        raise ValueError('Diagnostic report does not match the frozen configuration')
    keys = [(r['case_id'], r['source_id'], r['source'], json.loads(json.dumps(r['style']))) for r in rows]
    actual = [(r['case_id'], r['source_id'], r['source'], r['style']) for r in report['cases']]
    if keys != actual or report['total'] != len(rows):
        raise ValueError('Diagnostic report has incomplete or different cases')
    completed = sum(isinstance(r.get('output'), str) and bool(r['output'].strip()) for r in report['cases'])
    structural = sum(r.get('validation', {}).get('passed') is True for r in report['cases'])
    changed = sum(r.get('validation', {}).get('passed') is True and
                  'unchanged_output' not in r['validation']['warnings'] for r in report['cases'])
    if (report['completed'], report['structural_passes'], report['changed_passes'],
            report['distinct_sources']) != (completed, structural, changed, len({r['source_id'] for r in rows})):
        raise ValueError('Diagnostic totals disagree with recorded case outcomes')
    if not 0 <= changed <= structural <= completed <= len(rows):
        raise ValueError('Invalid diagnostic case outcome')
    return report


def replay(original: Path, output: Path, *, device='cuda', seed=42,
           max_input_tokens=None, holdout_tokens=512, holdout_greedy=False,
           stage_timeout=3600, smoke_only=False):
    original, output = original.resolve(strict=True), output.resolve()
    if not original.is_dir() or output.is_relative_to(original) or original.is_relative_to(output):
        raise ValueError('Choose a fresh output directory outside the preserved original run')
    if device not in ('cpu', 'cuda') or not 1 <= stage_timeout <= 86400:
        raise ValueError('Choose an explicit device and bounded stage timeout')
    if not 1 <= holdout_tokens <= 4096 or not 0 <= seed < 2**32:
        raise ValueError('Invalid holdout token budget or seed')
    before = preserve_receipts(original)
    parent, _, revision, hashes = inspect_run(original / 'training')
    if parent.get('stage', 'sft') != 'sft' or parent.get('adapter_sha256') != hashes:
        raise ValueError('Replay requires a completed SFT run with recorded adapter hashes')
    if parent['qlora'] and device == 'cpu':
        raise ValueError('Quantized adapter requires CUDA')
    for name in ('train', 'eval'):
        if before.get(name + '.jsonl') != parent[name + '_sha256']:
            raise ValueError('Original training split does not match the saved run receipt')
    input_limit = parent['max_length'] if max_input_tokens is None else max_input_tokens
    if not 1 <= input_limit <= 32768:
        raise ValueError('Invalid input token budget')
    smoke, holdout = smoke_cases(), cases()
    check_disjoint(smoke, original)
    if not smoke_only:
        check_disjoint(holdout, original)
    output.mkdir(parents=True, exist_ok=False)
    report_path = output / 'diagnostic.json'
    report = {'schema': 'gobshite.diagnostic-replay.v1', 'status': 'running',
              'model': parent['model'], 'revision': revision, 'device': device,
              'quantize': parent['qlora'], 'seed': seed, 'max_input_tokens': input_limit,
              'source_receipts_sha256': before,
              'holdout_settings': None if smoke_only else {'max_tokens': holdout_tokens, 'greedy': holdout_greedy},
              'stages': [], 'comparisons': [], 'promotion_authorized': False, 'quality_certified': False}
    save_json(report_path, report)
    env = {**os.environ, 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1',
           'PYTHONIOENCODING': 'utf-8'}
    env.pop('GOBSHITE_API_TOKEN', None)
    fixtures = {'smoke': smoke}
    if not smoke_only:
        fixtures['holdout'] = holdout
    matrix = [('smoke', tokens, greedy) for tokens in (256,512) for greedy in (False,True)]
    if not smoke_only:
        matrix.append(('holdout', holdout_tokens, holdout_greedy))
    try:
        for key, rows in fixtures.items():
            write_jsonl(output / (key + '.jsonl'), rows)
        for key, tokens, greedy in matrix:
            pair = {}
            fixture = output / (key + '.jsonl')
            label = f'{key}-{tokens}-' + ('greedy' if greedy else 'sampled')
            for candidate in (False, True):
                if preserve_receipts(original) != before:
                    raise RuntimeError('Preserved run changed during diagnostic replay')
                name = label + ('-adapter' if candidate else '-base')
                path = output / (name + '.json')
                log = output / (name + '.log')
                argv = [sys.executable, '-m', 'gobshite', 'benchmark-run', str(fixture), str(path),
                        '--model', parent['model'], '--revision', revision, '--device', device,
                        '--training-export', str(original), '--max-tokens', str(tokens),
                        '--max-input-tokens', str(input_limit), '--seed', str(seed)]
                if parent['qlora']:
                    argv.append('--quantize')
                if greedy:
                    argv.append('--greedy')
                if candidate:
                    argv.extend(['--adapter-run', str(original / 'training')])
                stage = {'name': name, 'log': log.name, 'report': path.name}
                start = time.monotonic()
                with log.open('xb') as stream:
                    try:
                        proc = subprocess.run(argv, stdout=stream, stderr=subprocess.STDOUT,
                                              env=env, check=False, timeout=stage_timeout)
                        stage['returncode'] = proc.returncode
                    except subprocess.TimeoutExpired:
                        stage['returncode'] = None
                        stage['failure'] = 'stage-timeout'
                stage['elapsed_seconds'] = time.monotonic() - start
                if stage['returncode'] == 0:
                    try:
                        data = _verified_report(path, fixture, fixtures[key], parent, hashes,
                                                candidate=candidate, tokens=tokens, greedy=greedy,
                                                input_limit=input_limit, seed=seed, device=device)
                        stage['summary'] = summarize(data)
                        stage['sha256'] = sha256(path)
                        pair[candidate] = data
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        stage['failure'] = 'invalid-report:' + type(exc).__name__
                elif 'failure' not in stage:
                    stage['failure'] = 'worker-exit'
                report['stages'].append(stage)
                save_json(report_path, report)
            result = {'configuration': label, 'comparable': len(pair) == 2}
            if len(pair) == 2:
                try:
                    if key == 'holdout':
                        result['gate'] = compare_reports(pair[True], pair[False], min_sources=40)
                        blinded = compare([output / (label + '-base.json'), output / (label + '-adapter.json')])
                        save_json(output / 'holdout-blinded.json',
                                  {'fixture_sha256': blinded['fixture_sha256'], 'cases': blinded['blinded_cases']})
                        save_json(output / 'holdout-unblind.json',
                                  {'models': blinded['models'], 'unblinding_key': blinded['unblinding_key']})
                    else:
                        result['delta'] = {k: pair[True][k] - pair[False][k]
                                           for k in ('completed','structural_passes','changed_passes')}
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    result.update(comparable=False, failure=type(exc).__name__)
            report['comparisons'].append(result)
            save_json(report_path, report)
        last = report['comparisons'][-1]
        gate = last.get('gate') if not smoke_only and last['comparable'] else None
        report['status'] = ('diagnostic-only' if smoke_only else
                            'awaiting-independent-human-review' if gate and gate['passes_structural_gate']
                            else 'quality-gate-failed-or-incomplete')
    except KeyboardInterrupt:
        report['status'] = 'interrupted'
        raise
    except Exception as exc:
        report.update(status='failed', failure=type(exc).__name__)
        raise
    finally:
        try:
            report['source_receipts_unchanged'] = preserve_receipts(original) == before
        except (OSError, ValueError):
            report['source_receipts_unchanged'] = False
        if not report['source_receipts_unchanged']:
            report['status'] = 'preserved-run-integrity-failed'
        save_json(report_path, report)
    print(report_path)
    return 0 if report['status'] == 'awaiting-independent-human-review' else 2
