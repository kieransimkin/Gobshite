import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from gobshite import diagnostic_replay as dr
from gobshite.dataset import read_jsonl
from gobshite.dpo import fingerprint_adapter, sha256


def original_run(root):
    original = root / 'original run'
    adapter = original / 'training' / 'adapter'
    adapter.mkdir(parents=True)
    (adapter / 'adapter_config.json').write_text(json.dumps({
        'peft_type':'LORA', 'base_model_name_or_path':'google/flan-t5-small'}), encoding='utf-8')
    (adapter / 'adapter_model.safetensors').write_bytes(b'mocked weights')
    for name in ('train', 'eval'):
        (original / (name + '.jsonl')).write_text('{}\n', encoding='utf-8')
    parent = {'stage':'sft', 'model':'google/flan-t5-small', 'resolved_revision':'a'*40,
              'global_step':2, 'qlora':False, 'max_length':1024,
              'adapter_sha256':fingerprint_adapter(adapter),
              **{name + '_sha256':sha256(original / (name + '.jsonl')) for name in ('train','eval')}}
    (original/'training'/'run.json').write_text(json.dumps(parent), encoding='utf-8')
    (original/'qualification.json').write_text('{"status":"failed"}', encoding='utf-8')
    return original, parent


def mock_worker(parent, *, passing=True):
    def worker(argv, **kwargs):
        assert argv[1:4] == ['-m','gobshite','benchmark-run']
        assert '--download' not in argv
        assert kwargs['env']['HF_HUB_OFFLINE'] == '1'
        assert 'GOBSHITE_API_TOKEN' not in kwargs['env']
        fixture, output = map(Path, argv[4:6])
        rows = read_jsonl(fixture)
        candidate = '--adapter-run' in argv
        greedy = '--greedy' in argv
        def arg(name):
            return argv[argv.index(name)+1]
        report = {'model':parent['model'], 'revision':parent['resolved_revision'],
                  'quantize':False, 'device':'cuda:0', 'fixture_sha256':sha256(fixture),
                  'generation_settings':{'max_tokens':int(arg('--max-tokens')),
                    'seed':int(arg('--seed')), 'temperature':None if greedy else .8,
                    'top_p':None if greedy else .9, 'greedy':greedy,
                    'max_input_tokens':int(arg('--max-input-tokens')), 'protocol':'diagnostic-v2'},
                  'stage':'sft' if candidate else 'prompted',
                  'adapter_sha256':parent['adapter_sha256'] if candidate else None,
                  'exact_training_overlap_checked':True, 'total':len(rows),
                  'distinct_sources':len({r['source_id'] for r in rows}), 'generation_seconds':1.0,
                  'cuda_peak_allocated_bytes':123, 'cases':[]}
        ok = passing or not candidate
        for row in rows:
            report['cases'].append({**row,'output':'mocked output',
                                    'validation':{'passed':ok,'warnings':[],
                                                  'errors':[] if ok else ['numeric_tokens_changed']}})
        report.update(completed=len(rows), structural_passes=len(rows) if ok else 0,
                      changed_passes=len(rows) if ok else 0)
        output.write_text(json.dumps(report), encoding='utf-8')
        return SimpleNamespace(returncode=0)
    return worker


@pytest.mark.parametrize('passing', [True, False])
def test_matrix_preserves_original_and_never_promotes(owned_tmp, monkeypatch, passing):
    original,parent = original_run(owned_tmp)
    before = dr.preserve_receipts(original)
    monkeypatch.setattr(dr, 'check_disjoint', lambda rows, root: None)
    monkeypatch.setattr(dr.subprocess, 'run', mock_worker(parent, passing=passing))
    target = owned_tmp / 'new diagnostics'
    code = dr.replay(original,target)
    result = json.loads((target/'diagnostic.json').read_text())
    assert code == (0 if passing else 2)
    assert len(result['stages']) == 10
    assert len(result['comparisons']) == 5
    assert result['comparisons'][-1]['gate']['passes_structural_gate'] is passing
    assert result['source_receipts_unchanged']
    assert not result['promotion_authorized'] and not result['quality_certified']
    assert dr.preserve_receipts(original) == before
    assert (target/'holdout-blinded.json').exists()


def test_nested_output_and_changed_training_split_refused(owned_tmp):
    original,_ = original_run(owned_tmp)
    with pytest.raises(ValueError, match='outside'):
        dr.replay(original, original/'new')
    assert not (original/'new').exists()
    (original/'train.jsonl').write_text('tampered',encoding='utf-8')
    with pytest.raises(ValueError, match='training split'):
        dr.replay(original,owned_tmp/'new')
    assert not (owned_tmp/'new').exists()


def test_timeout_records_incomplete_holdout(owned_tmp, monkeypatch):
    original,_ = original_run(owned_tmp)
    monkeypatch.setattr(dr,'check_disjoint',lambda rows,root:None)
    def timed_out(*a, **k):
        raise subprocess.TimeoutExpired(a[0],k['timeout'])
    monkeypatch.setattr(dr.subprocess,'run',timed_out)
    out = owned_tmp/'diagnostics'
    assert dr.replay(original,out,stage_timeout=1) == 2
    report = json.loads((out/'diagnostic.json').read_text())
    assert report['status'] == 'quality-gate-failed-or-incomplete'
    assert all(s['failure'] == 'stage-timeout' for s in report['stages'])


def test_tampered_original_blocks_replay(owned_tmp, monkeypatch):
    original,parent = original_run(owned_tmp)
    monkeypatch.setattr(dr,'check_disjoint',lambda rows,root:None)
    worker = mock_worker(parent)
    def mutate(*a,**k):
        result = worker(*a,**k)
        (original/'qualification.json').write_text('changed',encoding='utf-8')
        return result
    monkeypatch.setattr(dr.subprocess,'run',mutate)
    out = owned_tmp/'diagnostics'
    with pytest.raises(RuntimeError,match='Preserved run changed'):
        dr.replay(original,out)
    result = json.loads((out/'diagnostic.json').read_text())
    assert result['status'] == 'preserved-run-integrity-failed'
    assert not result['promotion_authorized']
