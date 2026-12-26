"""Portable local adapter export and explicit offline unquantized HF merge."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .dpo import fingerprint_adapter, sha256
from .models import architecture, model_policy
from .qualify import pinned_revision, save_json

TOKENIZER_FILES = {'tokenizer.json', 'tokenizer_config.json', 'special_tokens_map.json', 'added_tokens.json',
                   'vocab.json', 'merges.txt', 'vocab.txt', 'tokenizer.model', 'spiece.model', 'chat_template.jinja'}


def inspect_run(run_dir: Path) -> tuple[dict, Path, str, dict]:
    report = json.loads((run_dir / 'run.json').read_text(encoding='utf-8'))
    if report.get('stage', 'sft') not in ('sft', 'dpo') or report.get('global_step', 0) < 1:
        raise ValueError('Expected completed training run')
    model = report['model']
    revision = report.get('resolved_revision')
    if Path(model).is_dir() or not revision:
        raise ValueError('Portable export requires a content-pinned Hub base model revision')
    pinned_revision(model, revision)
    adapter = run_dir / 'adapter'
    hashes = fingerprint_adapter(adapter)
    if report.get('adapter_sha256') is not None and report['adapter_sha256'] != hashes:
        raise ValueError('Adapter changed since training')
    config = json.loads((adapter / 'adapter_config.json').read_text(encoding='utf-8'))
    if config.get('peft_type') != 'LORA' or config.get('base_model_name_or_path') != model:
        raise ValueError('Only a matching local PEFT LoRA adapter can be exported')
    return report, adapter, revision, hashes


def export_adapter(run_dir: Path, output: Path, *, merge: bool = False, dtype: str = 'float32') -> dict:
    parent, adapter, revision, hashes = inspect_run(run_dir)
    model = parent['model']
    if dtype not in ('float32', 'float16'):
        raise ValueError('Merge dtype must be float32 or float16')
    if output.exists():
        raise FileExistsError('Choose a new export directory')
    output.mkdir(parents=True, exist_ok=False)
    if merge:
        import torch
        from transformers import AutoConfig, AutoModelForCausalLM, AutoModelForSeq2SeqLM, AutoTokenizer
        from peft import PeftModel
        model_policy(model, False)
        opts = {'revision': revision, 'local_files_only': True, 'trust_remote_code': False}
        kind = architecture(AutoConfig.from_pretrained(model, **opts))
        loader = AutoModelForSeq2SeqLM if kind == 'seq2seq' else AutoModelForCausalLM
        base = loader.from_pretrained(model, **opts, torch_dtype=getattr(torch, dtype), device_map={'': 'cpu'})
        if getattr(base.config, '_commit_hash', None) != revision:
            raise ValueError('Cached base revision mismatch')
        merged = PeftModel.from_pretrained(base, str(adapter), local_files_only=True).merge_and_unload(safe_merge=True)
        merged.config.use_cache = True
        merged.save_pretrained(output, safe_serialization=True, max_shard_size='2GB')
        AutoTokenizer.from_pretrained(str(adapter), local_files_only=True, trust_remote_code=False).save_pretrained(output)
    else:
        for name in sorted(set(hashes) | TOKENIZER_FILES):
            source = adapter / name
            if source.is_file():
                shutil.copyfile(source, output / name)
        # Ensure the copied adapter config names the immutable base revision.
        config_path = output / 'adapter_config.json'
        config = json.loads(config_path.read_text(encoding='utf-8'))
        config['revision'] = revision
        save_json(config_path, config)
    manifest = {'format': 'hf-merged-safetensors' if merge else 'peft-lora-safetensors',
                'model': model, 'base_revision': revision, 'stage': parent.get('stage', 'sft'), 'merge_dtype': dtype if merge else None,
                'source_adapter_sha256': hashes, 'source_run_sha256': sha256(run_dir / 'run.json'),
                'files_sha256': {p.relative_to(output).as_posix(): sha256(p) for p in sorted(output.rglob('*')) if p.is_file()},
                'quality_certified': False, 'limitations': 'Local export only; confirm base/adapter licences before distribution. Merge and reload must be qualified; no GGUF conversion or publication.'}
    save_json(output / 'gobshite-export.json', manifest)
    return manifest
