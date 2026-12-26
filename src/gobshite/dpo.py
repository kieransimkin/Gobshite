"""Single-model DPO with fixed SFT reference scores and explicit review gates."""
from __future__ import annotations

import hashlib
import json
import math
import random
import time
from contextlib import nullcontext
from pathlib import Path

from .dataset import read_jsonl, source_id
from .models import architecture, encode_seq2seq, model_policy, resolve_device, device_metrics
from .style import Style
from .train import encode_example
from .validate import validate


def sha256(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def fingerprint_adapter(path: Path) -> dict[str, str]:
    # PEFT LoRA weights and config are the inputs that determine the adapter.
    names = ('adapter_config.json', 'adapter_model.safetensors')
    if not path.is_dir() or any(not (path / name).is_file() for name in names):
        raise ValueError('Expected a local PEFT adapter with config and safetensors weights')
    return {name: sha256(path / name) for name in names}


def _assistant(value) -> str:
    if not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], dict) or value[0].get('role') != 'assistant':
        raise ValueError('Expected exactly one assistant completion')
    text = value[0].get('content')
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Empty or invalid completion')
    return text


def _source(row: dict) -> tuple[str, Style]:
    prompt = row['prompt']
    if not isinstance(prompt, list) or len(prompt) != 2 or [m['role'] for m in prompt] != ['system', 'user']:
        raise ValueError('Expected Gobshite system/user prompt')
    payload = json.loads(prompt[1]['content'])
    source = payload['source']
    if not isinstance(source, str) or not source.strip() or source_id(source) != row['source_id']:
        raise ValueError('Invalid source identity in prepared dataset')
    return source, Style.from_dict(payload['style'])


def _key(row: dict, completion: list) -> str:
    return json.dumps([row['source_id'], row['prompt'], completion], sort_keys=True, ensure_ascii=False)


def load_review_export(root: Path) -> tuple[dict, list[dict], list[dict]]:
    """Require a complete review export; never consume pending preference rows."""
    manifests = read_jsonl(root / 'manifest.jsonl')
    if len(manifests) != 1 or manifests[0].get('version') not in (1, 2):
        raise ValueError('A complete Gobshite review-export manifest is required')
    manifest = manifests[0]
    groups, counts = manifest['source_groups'], manifest['counts']
    names = ('train', 'eval', 'dpo-train', 'dpo-eval')
    datasets = {name: read_jsonl(root / f'{name}.jsonl') for name in names}
    for name, rows in datasets.items():
        if not rows or counts.get(name) != len(rows):
            raise ValueError(f'{name} must be nonempty and match review manifest counts')
        if manifest['version'] == 2 and sha256(root / f'{name}.jsonl') != manifest['sha256'][name]:
            raise ValueError(f'{name} differs from reviewed export hash')
        split = name.removeprefix('dpo-')
        for row in rows:
            _source(row)
            if groups.get(row['source_id']) != split:
                raise ValueError('Source leakage or manifest mismatch')
    from .source_clusters import require_disjoint
    require_disjoint(datasets['train'], datasets['eval'], {r['source_id']: _source(r)[0] for name in ('train', 'eval') for r in datasets[name]})
    if 'source_clusters' in manifest:
        clusters = manifest['source_clusters']
        if set(clusters) != set(groups) or set(clusters.values()) - set(groups):
            raise ValueError('Invalid cluster manifest')
        cluster_splits = {}
        for source, cluster in clusters.items():
            if cluster_splits.setdefault(cluster, groups[source]) != groups[source]:
                raise ValueError('Source cluster leakage')
        for rows in datasets.values():
            if any(r.get('source_cluster') != clusters[r['source_id']] for r in rows):
                raise ValueError('Source cluster mismatch')
    if set(groups) != {r['source_id'] for n in ('train', 'eval') for r in datasets[n]}:
        raise ValueError('SFT source groups differ from review manifest')
    for split in ('train', 'eval'):
        chosen_keys = {_key(r, r['completion']) for r in datasets[split]}
        pairs = set()
        for row in datasets['dpo-' + split]:
            source, style = _source(row)
            a, b = _assistant(row['chosen']), _assistant(row['rejected'])
            prov = row['provenance']
            if row.get('review') != 'approved' or not prov.get('reviewer') or not prov.get('reason') or not prov.get('preference_id'):
                raise ValueError('DPO requires an explicitly reviewed preference')
            for side in ('chosen', 'rejected'):
                side_prov = prov[side]
                if side_prov.get('rights') not in ('original', 'public-domain', 'licensed-for-training') or not side_prov.get('human_review', {}).get('reviewer') or not side_prov['human_review'].get('rights_note'):
                    raise ValueError('Both preference alternatives require reviewed training rights')
            if _key(row, row['chosen']) not in chosen_keys:
                raise ValueError('Preference winner is not in the corresponding approved SFT split')
            result = validate(source, a, style)
            if a.strip() == b.strip() or not result.passed or 'unchanged_output' in result.warnings:
                raise ValueError('Invalid preference winner or identical alternatives')
            pair = json.dumps([row['source_id'], row['prompt'], sorted((a, b))], sort_keys=True, ensure_ascii=False)
            if pair in pairs:
                raise ValueError('Duplicate or contradictory preference comparison')
            pairs.add(pair)
    return manifest, datasets['dpo-train'], datasets['dpo-eval']


def encode_pair(tokenizer, row: dict, max_length: int, *, kind: str) -> tuple[dict, dict]:
    encoder = encode_seq2seq if kind == 'seq2seq' else encode_example
    return tuple(encoder(tokenizer, {'prompt': row['prompt'], 'completion': row[key]}, max_length) for key in ('chosen', 'rejected'))


def completion_logprob(logits, labels, *, seq2seq: bool):
    """Summed target-token log probability (causal shift only for decoder-only)."""
    import torch
    import torch.nn.functional as F
    if not seq2seq:
        logits, labels = logits[:, :-1, :], labels[:, 1:]
    if logits.shape[:-1] != labels.shape:
        raise ValueError('Logits and targets have incompatible shapes')
    mask = labels != -100
    if not bool(mask.any(dim=1).all()):
        raise ValueError('All examples must contain scored completion tokens')
    # Select only target positions before FP32 CE, avoiding the prompt-sized FP32 logits copy.
    scores = -F.cross_entropy(logits[mask].float(), labels[mask], reduction='none')
    return torch.zeros(labels.shape[0], device=logits.device, dtype=scores.dtype).scatter_add(0, mask.nonzero()[:, 0], scores)


def dpo_loss(chosen, rejected, ref_chosen, ref_rejected, beta: float):
    import torch.nn.functional as F
    margin = beta * ((chosen - rejected) - (ref_chosen - ref_rejected))
    return -F.logsigmoid(margin).mean(), margin


def score(model, encoded: dict, *, kind: str, device):
    import torch
    batch = {k: torch.tensor([v], dtype=torch.long, device=device) for k, v in encoded.items()}
    labels = batch['labels']
    if kind == 'causal':
        batch.pop('labels')  # no redundant full-vocabulary model loss
    else:
        batch['decoder_input_ids'] = model.prepare_decoder_input_ids_from_labels(labels=labels)
        batch.pop('labels')
    logits = model(**batch, use_cache=False).logits
    return completion_logprob(logits, labels, seq2seq=kind == 'seq2seq')


def reference_scores(model, pairs, *, kind, device, amp_dtype=None):
    import torch
    model.eval()
    result = []
    with torch.no_grad():
        for a, b in pairs:
            with torch.autocast(device_type='cuda', dtype=amp_dtype) if amp_dtype is not None else nullcontext():
                values = [score(model, x, kind=kind, device=device).item() for x in (a, b)]
            if not all(math.isfinite(v) for v in values):
                raise RuntimeError('Non-finite frozen reference score')
            result.append(tuple(values))
    return result


def train_policy(model, train, evaluation, *, kind: str, device, beta: float, learning_rate: float,
                 epochs: int, gradient_accumulation: int, seed: int, max_steps: int = -1, amp_dtype=None, progress=None) -> dict:
    """Reference cache is computed before ANY update; never use changing policy as reference."""
    import torch
    if not train or not evaluation or not math.isfinite(beta) or beta <= 0 or not math.isfinite(learning_rate) or learning_rate <= 0 or epochs < 1 or gradient_accumulation < 1 or max_steps == 0 or max_steps < -1:
        raise ValueError('Invalid DPO training parameters')
    params = [p for p in model.parameters() if p.requires_grad]
    if not params:
        raise ValueError('No trainable adapter parameters')
    # PEFT generally upcasts adapters itself. Explicitly keep trainable weights FP32 for Adam/GradScaler.
    for param in params:
        if param.dtype in (torch.float16, torch.bfloat16):
            param.data = param.data.float()
    if progress:
        progress({'phase': 'reference-scoring', 'global_step': 0})
    refs = reference_scores(model, train, kind=kind, device=device, amp_dtype=amp_dtype)
    eval_refs = reference_scores(model, evaluation, kind=kind, device=device, amp_dtype=amp_dtype)
    opt = torch.optim.AdamW(params, lr=learning_rate)
    scaler = torch.amp.GradScaler('cuda', enabled=amp_dtype == torch.float16)
    rng = random.Random(seed)
    losses, steps = [], 0
    def pair_loss(pair, ref):
        with torch.autocast(device_type='cuda', dtype=amp_dtype) if amp_dtype is not None else nullcontext():
            a, b = (score(model, x, kind=kind, device=device) for x in pair)
            loss, margin = dpo_loss(a, b, a.new_tensor(ref[0]), b.new_tensor(ref[1]), beta)
        if not bool(torch.isfinite(loss)) or not bool(torch.isfinite(margin).all()):
            raise RuntimeError('Non-finite DPO loss')
        return loss, margin
    # Disable module dropout for preference consistency (architecture-specific functional
    # dropout still follows the base model configuration). Train mode retains checkpointing.
    for module in model.modules():
        if isinstance(module, torch.nn.Dropout):
            module.p = 0.0
    model.train()
    total_steps = min(epochs * math.ceil(len(train) / gradient_accumulation), max_steps) if max_steps > 0 else epochs * math.ceil(len(train) / gradient_accumulation)
    for epoch in range(epochs):
        order = list(range(len(train)))
        rng.shuffle(order)
        for start in range(0, len(order), gradient_accumulation):
            chunk = order[start:start + gradient_accumulation]
            opt.zero_grad(set_to_none=True)
            for i in chunk:
                loss, _ = pair_loss(train[i], refs[i])
                scaler.scale(loss / len(chunk)).backward()
                losses.append(loss.detach().item())
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(params, 1.0, error_if_nonfinite=True)
            scaler.step(opt)
            scaler.update()
            steps += 1
            if progress:
                progress({'phase': 'training', 'global_step': steps, 'max_steps': total_steps,
                          'epoch': epoch + 1, 'metrics': {'loss': sum(losses[-len(chunk):])/len(chunk), 'learning_rate': learning_rate}})
            if max_steps > 0 and steps >= max_steps:
                break
        if max_steps > 0 and steps >= max_steps:
            break
    if progress:
        progress({'phase': 'evaluation', 'global_step': steps, 'max_steps': total_steps})
    model.eval()
    eval_losses, margins = [], []
    with torch.no_grad():
        for pair, ref in zip(evaluation, eval_refs):
            loss, margin = pair_loss(pair, ref)
            eval_losses.append(loss.item())
            margins.append(margin.item())
    return {'global_step': steps, 'train_loss': sum(losses)/len(losses), 'eval_loss': sum(eval_losses)/len(eval_losses),
            'eval_preference_accuracy': sum(x > 0 for x in margins)/len(margins), 'eval_mean_reward_margin': sum(margins)/len(margins),
            'reference': 'initial SFT adapter (fixed precomputed sequence log probabilities)'}


def train_dpo(dataset_dir: Path, sft_run: Path, output: Path, *, max_length: int = 1024, beta: float = .1,
              learning_rate: float = 5e-6, epochs: int = 1, gradient_accumulation: int = 8, seed: int = 42,
              max_steps: int = -1, device: str = "cuda", parent_report_sha256: str | None = None) -> dict:
    if max_length <= 0 or epochs <= 0 or gradient_accumulation <= 0 or max_steps == 0 or max_steps < -1 or not math.isfinite(beta) or beta <= 0 or not math.isfinite(learning_rate) or learning_rate <= 0:
        raise ValueError('Invalid DPO parameters')
    dataset_hashes = {n: sha256(dataset_dir / f'{n}.jsonl') for n in ('train', 'eval', 'dpo-train', 'dpo-eval')}
    _, train_rows, eval_rows = load_review_export(dataset_dir)
    parent_hash = sha256(sft_run / 'run.json')
    if parent_report_sha256 is not None and parent_hash != parent_report_sha256:
        raise ValueError('SFT parent report hash mismatch')
    parent = json.loads((sft_run / 'run.json').read_text(encoding='utf-8'))
    if parent.get('stage', 'sft') != 'sft' or parent.get('global_step', 0) < 1:
        raise ValueError('DPO must start from a completed SFT run')
    for name in ('train', 'eval'):
        if sha256(dataset_dir / f'{name}.jsonl') != parent.get(f'{name}_sha256'):
            raise ValueError('SFT must use the same joint review-export train/eval files')
    model, qlora = parent['model'], parent['qlora']
    revision = parent.get('resolved_revision')
    if Path(model).is_dir():
        # Local path isn't content pinned. Refuse to silently treat it as a verified reference.
        raise ValueError('DPO currently requires an exact cached Hub base revision from SFT; local base directories are not content-pinned')
    import re
    if not isinstance(revision, str) or not re.fullmatch('[0-9a-fA-F]{40}', revision):
        raise ValueError('SFT run must record an exact resolved base model commit SHA')
    adapter = sft_run / 'adapter'
    fingerprint = fingerprint_adapter(adapter)
    if parent.get('adapter_sha256') is not None and parent['adapter_sha256'] != fingerprint:
        raise ValueError('SFT adapter differs from recorded hashes')
    model_policy(model, qlora)
    if device not in ("cuda", "cpu") or (device == "cpu" and qlora):
        raise ValueError("CPU DPO requires an unquantized SFT parent")
    if output.exists():
        raise FileExistsError('Use a new DPO output directory')
    import torch
    from peft import PeftModel, prepare_model_for_kbit_training
    from transformers import AutoConfig, AutoTokenizer, AutoModelForCausalLM, AutoModelForSeq2SeqLM, BitsAndBytesConfig, set_seed
    actual = resolve_device(torch, device, qlora)
    cuda = actual == "cuda"
    if cuda:
        torch.cuda.reset_peak_memory_stats()
    started = time.monotonic()
    set_seed(seed)
    opts = {'revision': revision, 'local_files_only': True, 'trust_remote_code': False}
    kind = architecture(AutoConfig.from_pretrained(model, **opts))
    if kind == 'seq2seq' and qlora:
        raise ValueError('Encoder-decoder DPO requires unquantized weights')
    if parent.get('architecture', kind) != kind:
        raise ValueError('SFT architecture mismatch')
    tokenizer = AutoTokenizer.from_pretrained(str(adapter), local_files_only=True, trust_remote_code=False)
    train = [encode_pair(tokenizer, r, max_length, kind=kind) for r in train_rows]
    evaluation = [encode_pair(tokenizer, r, max_length, kind=kind) for r in eval_rows]
    dtype = (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16) if cuda else torch.float32
    model_opts = {**opts, 'torch_dtype': dtype, 'device_map': {'': 0 if cuda else 'cpu'}}
    if qlora:
        model_opts['quantization_config'] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4', bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype)
    loader = AutoModelForSeq2SeqLM if kind == 'seq2seq' else AutoModelForCausalLM
    base = loader.from_pretrained(model, **model_opts)
    if getattr(base.config, '_commit_hash', None) != revision:
        raise ValueError('Loaded base revision differs from SFT reference')
    base.config.use_cache = False
    if qlora:
        base = prepare_model_for_kbit_training(base, use_gradient_checkpointing=True, gradient_checkpointing_kwargs={'use_reentrant': False})
    elif cuda:
        base.enable_input_require_grads()
        base.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant': False})
    policy = PeftModel.from_pretrained(base, str(adapter), is_trainable=True, local_files_only=True)
    if not all('lora_' in name for name, p in policy.named_parameters() if p.requires_grad):
        raise ValueError('DPO currently permits only LoRA trainable parameters')
    output.mkdir(parents=True, exist_ok=False)
    from .qualify import save_json
    metrics = train_policy(policy, train, evaluation, kind=kind, device=policy.device, beta=beta, learning_rate=learning_rate,
                           epochs=epochs, gradient_accumulation=gradient_accumulation, seed=seed, max_steps=max_steps, amp_dtype=dtype if cuda else None,
                           progress=lambda data: save_json(output / 'progress.json', data))
    if dataset_hashes != {n: sha256(dataset_dir / f'{n}.jsonl') for n in dataset_hashes}:
        raise RuntimeError('Training data changed; no completed run recorded')
    if sha256(sft_run / 'run.json') != parent_hash or fingerprint_adapter(adapter) != fingerprint:
        raise RuntimeError('SFT parent changed during DPO; no completed run recorded')
    final = output / 'adapter'
    policy.peft_config['default'].revision = revision
    policy.save_pretrained(final, safe_serialization=True)
    tokenizer.save_pretrained(final)
    report = {**metrics, 'stage': 'dpo', 'model': model, 'architecture': kind, 'resolved_revision': revision, 'qlora': qlora,
              'reference_adapter_sha256': fingerprint, 'adapter_sha256': fingerprint_adapter(final), 'reference_run_sha256': parent_hash,
              'dataset_sha256': dataset_hashes,
              'train_examples': len(train), 'eval_examples': len(evaluation), 'beta': beta, 'learning_rate': learning_rate,
              'epochs': epochs, 'max_steps': max_steps, 'max_length': max_length, 'seed': seed, 'gradient_accumulation': gradient_accumulation,
              'elapsed_seconds': time.monotonic() - started, **device_metrics(torch, actual),
              'quality_certified': False}
    save_json(output / 'run.json', report)
    return report
