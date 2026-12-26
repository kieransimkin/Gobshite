from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from gobshite import backends
from gobshite.benchmark import cases
from gobshite.models import EncoderBudgetError
from gobshite.style import Style
from gobshite.training_qualification import compare_reports
from gobshite.validate import validate


class Tokens(list):
    def tolist(self):
        return list(self)


class Generated:
    def __init__(self, tokens):
        self.tokens = tokens

    def __getitem__(self, key):
        row, part = key
        assert row == 0
        return Tokens(self.tokens[part])


class Encoded(dict):
    def to(self, device):
        return self


def fake_backend(monkeypatch, tokens, decoded='A rewritten sentence.'):
    monkeypatch.setattr(backends, 'fit_encoder_prompt', lambda *args: ('prompt', {'profile':'full','input_tokens':4,'limit':512}))
    backend = backends.LocalBackend.__new__(backends.LocalBackend)
    backend.architecture = 'seq2seq'
    backend.encoder_max_length = 512
    backend.max_tokens = 3
    backend.do_sample = False
    backend.torch = SimpleNamespace(inference_mode=nullcontext)
    class Tokenizer:
        pad_token_id, eos_token_id = 0, 1
        def __call__(self, *args, **kwargs):
            return Encoded(input_ids=SimpleNamespace(shape=(1,4)))
        def decode(self, *args, **kwargs):
            return decoded
    backend.tokenizer = Tokenizer()
    backend.model = SimpleNamespace(device='cpu', config=SimpleNamespace(),
        generation_config=SimpleNamespace(eos_token_id=1),
        generate=lambda **kwargs:Generated(tokens))
    return backend


def test_exact_budget_with_eos_is_complete(monkeypatch):
    backend = fake_backend(monkeypatch, [0,4,5,1])
    assert backend.generate([]) == 'A rewritten sentence.'
    assert backend.last_generation['eos_observed'] is True
    assert backend.last_generation['phase'] == 'complete'


def test_budget_without_eos_is_failure(monkeypatch):
    backend = fake_backend(monkeypatch, [0,4,5,6])
    with pytest.raises(RuntimeError, match='without EOS'):
        backend.generate([])
    assert backend.last_generation['reason'] == 'output-budget-without-eos'
    assert backend.last_generation['output_tokens'] == 3


def test_mandatory_overflow_has_counts(monkeypatch):
    backend = fake_backend(monkeypatch, [0,1])
    def overflow(*args):
        raise EncoderBudgetError(512, 601, 'mandatory-compact-v1')
    monkeypatch.setattr(backends, 'fit_encoder_prompt', overflow)
    with pytest.raises(ValueError):
        backend.generate([])
    assert backend.last_prompt_budget['input_tokens'] == 601
    assert backend.last_generation['reason'] == 'mandatory-encoder-budget'


def test_empty_decode_is_failure(monkeypatch):
    backend = fake_backend(monkeypatch, [0,1], decoded='')
    with pytest.raises(RuntimeError):
        backend.generate([])
    assert backend.last_generation['reason'] == 'empty-decoded-output'


def test_prompt_contamination_is_not_repaired():
    assert 'prompt_output_contamination' in validate('The door is open.', 'SYSTEM: The door is open.', Style()).errors
    assert 'prompt_output_contamination' in validate('The door is open.', '{"dialect_guidance": "something"}', Style()).errors
    assert 'prompt_output_contamination' not in validate('SYSTEM: Check the door.', 'SYSTEM: Look at the door.', Style()).errors
    assert 'numeric_tokens_changed' in validate('There are 12 files.', 'There are 13 files.', Style()).errors


def test_expanded_holdout_and_absolute_gate():
    rows = cases()
    assert len({r['source_id'] for r in rows}) == 40
    assert all(r['provenance']['rights'] == 'evaluation-only' for r in rows)
    cases_ = [{'case_id':str(i), 'source_id':str(i)} for i in range(40)]
    reference = {'fixture_sha256':'x','generation_settings':{},'model':'x','revision':'x',
                 'quantize':False,'device':'cpu','total':40,'cases':cases_,
                 'completed':0,'structural_passes':0,'changed_passes':0}
    candidate = {**reference,'completed':40,'structural_passes':1,'changed_passes':1}
    assert not compare_reports(candidate,reference,min_sources=40)['passes_structural_gate']
    candidate.update(structural_passes=36,changed_passes=32)
    assert compare_reports(candidate,reference,min_sources=40)['passes_structural_gate']
    assert not compare_reports(candidate,reference,min_sources=41)['passes_structural_gate']
