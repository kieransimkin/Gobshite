"""Optional local LoRA/QLoRA SFT. No model or GPU is needed to prepare datasets."""
from __future__ import annotations

import hashlib
import math
import time
from pathlib import Path

from .dataset import read_jsonl
from .backends import DEFAULT_MODEL
from .models import architecture, encode_seq2seq, encoder_limit, model_policy, template_options, resolve_device, device_metrics


def encode_example(tokenizer, row: dict, max_length: int) -> dict:
    prompt = row["prompt"]
    completion = row["completion"]
    prefix = tokenizer.apply_chat_template(prompt, tokenize=True, add_generation_prompt=True, **template_options(tokenizer))
    full = tokenizer.apply_chat_template(prompt + completion, tokenize=True, add_generation_prompt=False, **template_options(tokenizer))
    if not isinstance(prefix, list) or not isinstance(full, list) or full[:len(prefix)] != prefix:
        raise ValueError("Chat template is not prefix-compatible; use an instruct model with a supported template")
    if len(full) <= len(prefix):
        raise ValueError("No completion tokens")
    if len(full) > max_length:
        raise ValueError(f"Example exceeds {max_length} tokens; shorten it or raise the context limit (no silent truncation)")
    return {"input_ids": full, "attention_mask": [1] * len(full), "labels": [-100] * len(prefix) + full[len(prefix):]}


def train_sft(train_path: Path, eval_path: Path, output: Path, *, model: str = DEFAULT_MODEL,
              revision: str | None = None, download: bool = False, qlora: bool = True,
              max_length: int = 1024, epochs: float = 2, rank: int = 16, seed: int = 42, max_steps: int = -1, gradient_accumulation: int = 16, device: str = "cuda", learning_rate: float = 1e-4,
              parent_run: Path | None = None, parent_export: Path | None = None,
              parent_report_sha256: str | None = None, replay_examples: int = 64) -> None:
    if gradient_accumulation <= 0 or max_length <= 0 or rank <= 0 or epochs <= 0 or max_steps == 0 or max_steps < -1:
        raise ValueError("Invalid training configuration")
    if type(learning_rate) not in (int, float) or not math.isfinite(learning_rate) or not 1e-7 <= learning_rate <= 1e-2:
        raise ValueError("Learning rate must be between 1e-7 and 1e-2")
    model_policy(model, qlora)
    if device not in ("cuda", "cpu") or (device == "cpu" and qlora):
        raise ValueError("Choose explicit CUDA, or CPU with --no-qlora")
    split_hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in (train_path, eval_path)]
    train_rows, eval_rows = read_jsonl(train_path), read_jsonl(eval_path)
    if not train_rows or not eval_rows:
        raise ValueError("Train and evaluation splits must be non-empty")
    from .dpo import _source, _assistant
    from .validate import validate
    from .source_clusters import require_disjoint
    sources = {}
    for row in train_rows + eval_rows:
        source, style = _source(row)
        if not validate(source, _assistant(row['completion']), style).passed:
            raise ValueError('Prepared SFT example fails structural validation')
        sources[row['source_id']] = source
    require_disjoint(train_rows, eval_rows, sources)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Output must be a new or empty directory")
    parent_adapter, incremental = None, None
    if any(x is not None for x in (parent_run, parent_export, parent_report_sha256)):
        if not all(x is not None for x in (parent_run, parent_export, parent_report_sha256)):
            raise ValueError('All parent run, export and report hash fields are required')
        from .incremental import verify_parent, select_replay
        parent_adapter, previous = verify_parent(parent_run, parent_export, parent_report_sha256,
                                                 model=model, revision=revision, rank=rank, qlora=qlora)
        train_rows, incremental = select_replay(train_rows, previous, limit=replay_examples, seed=seed)
        incremental['parent_report_sha256'] = parent_report_sha256
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
    from transformers import (AutoConfig, AutoModelForCausalLM, AutoModelForSeq2SeqLM, AutoTokenizer, BitsAndBytesConfig,
                              DataCollatorForSeq2Seq, Trainer, TrainerCallback, TrainingArguments, set_seed)
    actual = resolve_device(torch, device, qlora)
    cuda = actual == "cuda"
    if cuda:
        torch.cuda.reset_peak_memory_stats()
    started = time.monotonic()
    set_seed(seed)
    opts = {"revision": revision, "local_files_only": not download, "trust_remote_code": False}
    config = AutoConfig.from_pretrained(model, **opts)
    kind = architecture(config)
    if kind == "seq2seq" and qlora:
        raise ValueError("Encoder-decoder training requires --no-qlora")
    encoder = encode_seq2seq if kind == "seq2seq" else encode_example
    tokenizer = AutoTokenizer.from_pretrained(model, **opts)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    budget_reports = {"train": [], "eval": []}
    effective_max_length = encoder_limit(tokenizer, max_length, config) if kind == "seq2seq" else max_length
    if kind == "seq2seq":
        train = [encoder(tokenizer, r, effective_max_length, budget_report=budget_reports["train"]) for r in train_rows]
        evaluation = [encoder(tokenizer, r, effective_max_length, budget_report=budget_reports["eval"]) for r in eval_rows]
    else:
        train = [encoder(tokenizer, r, max_length) for r in train_rows]
        evaluation = [encoder(tokenizer, r, max_length) for r in eval_rows]
    bf16 = cuda and torch.cuda.is_bf16_supported()
    dtype = torch.bfloat16 if bf16 else torch.float16 if cuda else torch.float32
    model_opts = {**opts, "torch_dtype": dtype, "device_map": {"": 0 if cuda else "cpu"}}
    if qlora:
        model_opts["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype)
    loader = AutoModelForSeq2SeqLM if kind == "seq2seq" else AutoModelForCausalLM
    base = loader.from_pretrained(model, **model_opts)
    if revision and len(revision) == 40 and not Path(model).is_dir() and getattr(base.config, "_commit_hash", None) != revision.lower():
        raise ValueError("Loaded base revision differs from requested commit")
    base.config.use_cache = False
    if qlora:
        base = prepare_model_for_kbit_training(base, use_gradient_checkpointing=True)
    elif cuda:
        base.enable_input_require_grads()
    if parent_adapter is not None:
        adapted = PeftModel.from_pretrained(base, str(parent_adapter), is_trainable=True, local_files_only=True)
    else:
        adapted = get_peft_model(base, LoraConfig(r=rank, lora_alpha=rank * 2, lora_dropout=0.05,
                                                   target_modules="all-linear", task_type="SEQ_2_SEQ_LM" if kind == "seq2seq" else "CAUSAL_LM"))
    adapted.peft_config["default"].revision = getattr(base.config, "_commit_hash", None)
    args = TrainingArguments(output_dir=str(output), per_device_train_batch_size=1,
                             per_device_eval_batch_size=1, gradient_accumulation_steps=gradient_accumulation,
                             learning_rate=learning_rate, num_train_epochs=epochs, max_steps=max_steps,
                             gradient_checkpointing=cuda, gradient_checkpointing_kwargs={"use_reentrant": False},
                             use_cpu=not cuda, bf16=bf16, fp16=cuda and not bf16, optim="paged_adamw_8bit" if qlora else "adamw_torch",
                             eval_strategy="epoch", save_strategy="epoch", save_total_limit=2,
                             report_to="none", logging_steps=5, seed=seed, remove_unused_columns=False,
                             dataloader_num_workers=0)
    collator = DataCollatorForSeq2Seq(tokenizer, model=adapted if kind == "seq2seq" else None, padding=True, label_pad_token_id=-100, return_tensors="pt")
    from .qualify import save_json

    class LiveProgress(TrainerCallback):
        def publish(self, state, logs=None):
            metrics = {k: v for k, v in (logs or {}).items()
                       if k in ('loss', 'eval_loss', 'learning_rate', 'grad_norm', 'epoch')
                       and type(v) in (int, float) and math.isfinite(v)}
            save_json(output / 'progress.json', {
                'global_step': state.global_step, 'max_steps': state.max_steps,
                'epoch': state.epoch if state.epoch is not None and math.isfinite(state.epoch) else None,
                'metrics': metrics,
            })

        def on_train_begin(self, args, state, control, **kwargs):
            self.publish(state)

        def on_log(self, args, state, control, logs=None, **kwargs):
            self.publish(state, logs)

    trainer = Trainer(model=adapted, args=args, train_dataset=train, eval_dataset=evaluation,
                      data_collator=collator, processing_class=tokenizer, callbacks=[LiveProgress()])
    result = trainer.train()
    eval_metrics = trainer.evaluate()
    if not all(math.isfinite(x) for x in (result.metrics["train_loss"], eval_metrics["eval_loss"])):
        raise RuntimeError("Non-finite training or evaluation loss")
    if split_hashes != [hashlib.sha256(p.read_bytes()).hexdigest() for p in (train_path, eval_path)]:
        raise RuntimeError("Training split changed during training; no completed run recorded")
    if parent_adapter is not None:
        verify_parent(parent_run, parent_export, parent_report_sha256, model=model, revision=revision, rank=rank, qlora=qlora)
    final = output / "adapter"
    trainer.save_model(str(final))
    tokenizer.save_pretrained(final)
    from .dpo import fingerprint_adapter
    save_json(output / "run.json", {"stage": "sft", "adapter_sha256": fingerprint_adapter(final), "model": model, "revision_requested": revision,
        "resolved_revision": getattr(base.config, "_commit_hash", None), "architecture": kind, "qlora": qlora, "rank": rank,
        "seed": seed, "max_length": max_length, "effective_max_length": effective_max_length,
        "encoder_prompt_budget": budget_reports if kind == "seq2seq" else None,
        "epochs": epochs, "max_steps": max_steps, "incremental": incremental,
        "train_examples": len(train), "eval_examples": len(evaluation),
        "gradient_accumulation": gradient_accumulation, "learning_rate": learning_rate, "train_sha256": split_hashes[0],
        "eval_sha256": split_hashes[1], "global_step": trainer.state.global_step,
        "train_metrics": result.metrics, "eval_metrics": eval_metrics, "elapsed_seconds": time.monotonic() - started,
        **device_metrics(torch, actual)})
