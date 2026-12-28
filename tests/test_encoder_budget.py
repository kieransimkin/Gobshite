"""Short-context encoder fitting preserves the approved rewrite pairs."""
import copy
import json
import re

import pytest

from gobshite.models import (encode_seq2seq, encoder_limit, fit_encoder_prompt,
                             render_encoder_prompt)
from gobshite.prompt import messages
from gobshite.style import Style


class Tokenizer:
    model_max_length = 512

    def __call__(self, text=None, *, text_target=None, truncation=False, add_special_tokens=True):
        assert not truncation and add_special_tokens
        words = re.findall(r"\w+|[^\w\s]", text if text is not None else text_target)
        ids = [sum(map(ord, word)) for word in words] + [1]
        return {"input_ids": ids, "attention_mask": [1] * len(ids)}


def test_encoder_native_budget_caps_requested_length():
    tok = Tokenizer()
    assert encoder_limit(tok, 1024) == 512
    assert encoder_limit(tok, 128) == 128
    with pytest.raises(ValueError, match="positive"):
        encoder_limit(tok, 0)


def test_encoder_compaction_preserves_source_labels_and_explicit_controls():
    tok = Tokenizer()
    source = "The backup contains 12 files. Do not delete the original."
    original = messages(source, Style(dialect="scouse", protected_terms=("12 files",)))
    payload = json.loads(original[1]["content"])
    hints = [{"expression": "example", "meaning": "advisory", "observations": ["evidence " * 500]},
             {"expression": "mate", "meaning": "friend", "observations": ["small"]}]
    payload["vocabulary_suggestions"] = hints
    original[1]["content"] = json.dumps(payload)
    row = {"prompt": original, "completion": [{"role": "assistant", "content": "Keep all 12 files."}]}
    before = copy.deepcopy(row)
    fitted, budget = fit_encoder_prompt(tok, original, 1024)
    assert budget["profile"] == "compact-v1"
    assert 0 < budget["input_tokens"] <= 512
    body = json.loads(fitted.split("USER:\n", 1)[1].rsplit("\n\nREWRITE:", 1)[0])
    assert body["source"] == source
    assert body["style"]["protected_terms"] == ["12 files"]
    for name, value in payload["style"].items():
        if value is not None and value != []:
            assert body["style"][name] == value
    assert hints[0] not in body["vocabulary_suggestions"]
    assert all(h in hints for h in body["vocabulary_suggestions"])
    reports = []
    encoded = encode_seq2seq(tok, row, 1024, budget_report=reports)
    assert encoded["input_ids"] == tok(fitted)["input_ids"]
    assert encoded["labels"] == tok(text_target=row["completion"][0]["content"])["input_ids"]
    assert row == before and reports[0]["input_tokens"] == budget["input_tokens"]
    assert fit_encoder_prompt(tok, original, 1024) == (fitted, budget)


def test_never_compact_arbitrary_system_or_truncate_mandatory_source():
    tok = Tokenizer()
    generic = [{"role": "system", "content": "Keep my instructions."},
               {"role": "user", "content": "text " * 1000}]
    with pytest.raises(ValueError, match="no silent truncation") as generic_error:
        fit_encoder_prompt(tok, generic, 1024)
    assert generic_error.value.diagnostic["profile"] == "noncanonical"
    canonical = messages("word " * 1000, Style())
    with pytest.raises(ValueError, match="Mandatory source and style") as canonical_error:
        fit_encoder_prompt(tok, canonical, 1024)
    diagnostic = canonical_error.value.diagnostic
    assert diagnostic["profile"] == "mandatory-compact-v1"
    assert diagnostic["input_tokens"] > diagnostic["limit"] == 512


def test_small_generic_prompt_is_unchanged_and_long_target_is_rejected():
    tok = Tokenizer()
    prompt = [{"role": "system", "content": "Rewrite"}, {"role": "user", "content": "Hello"}]
    fitted, budget = fit_encoder_prompt(tok, prompt, 1024)
    assert fitted == render_encoder_prompt(prompt) and budget["profile"] == "full"
    row = {"prompt": prompt, "completion": [{"role": "assistant", "content": "reply " * 600}]}
    with pytest.raises(ValueError, match="no silent truncation"):
        encode_seq2seq(tok, row, 1024)
