"""Optional local LoRA/QLoRA SFT. No model or GPU is needed to prepare datasets."""
from __future__ import annotations

import json
from pathlib import Path

from .dataset import read_jsonl
from .backends import DEFAULT_MODEL


def encode_example(tokenizer, row: dict, max_length: int) -> dict:
    prompt = row["prompt"]
    completion = row["completion"]
    prefix = tokenizer.apply_chat_template(prompt, tokenize=True, add_generation_prompt=True)
    full = tokenizer.apply_chat_template(prompt + completion, tokenize=True, add_generation_prompt=False)
    if not isinstance(prefix, list) or not isinstance(full, list) or full[:len(prefix)] != prefix:
        raise ValueError("Chat template is not prefix-compatible; use an instruct model with a supported template")
    if len(full) <= len(prefix):
        raise ValueError("No completion tokens")
    if len(full) > max_length:
        raise ValueError(f"Example exceeds {max_length} tokens; shorten it or raise the context limit (no silent truncation)")
    return {"input_ids": full, "attention_mask": [1] * len(full), "labels": [-100] * len(prefix) + full[len(prefix):]}


def train_sft(train_path: Path, eval_path: Path, output: Path, *, model: str = DEFAULT_MODEL,
              revision: str | None = None, download: bool = False, qlora: bool = True,
              max_length: int = 1024, epochs: float = 2, rank: int = 16, seed: int = 42, max_steps: int = -1) -> None:
    train_rows, eval_rows = read_jsonl(train_path), read_jsonl(eval_path)
    if not train_rows or not eval_rows:
        raise ValueError("Train and evaluation splits must be non-empty")
    if {r["source_id"] for r in train_rows} & {r["source_id"] for r in eval_rows}:
        raise ValueError("Source leakage between splits")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Output must be a new or empty directory")
    import torch
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import (AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig,
                              DataCollatorForSeq2Seq, Trainer, TrainingArguments, set_seed)
    if not torch.cuda.is_available():
        raise RuntimeError("This training entrypoint requires a CUDA GPU; use prepare on CPU")
    set_seed(seed)
    opts = {"revision": revision, "local_files_only": not download, "trust_remote_code": False}
    tokenizer = AutoTokenizer.from_pretrained(model, **opts)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    train = [encode_example(tokenizer, r, max_length) for r in train_rows]
    evaluation = [encode_example(tokenizer, r, max_length) for r in eval_rows]
    bf16 = torch.cuda.is_bf16_supported()
    dtype = torch.bfloat16 if bf16 else torch.float16
    model_opts = {**opts, "torch_dtype": dtype, "device_map": {"": 0}}
    if qlora:
        model_opts["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype)
    base = AutoModelForCausalLM.from_pretrained(model, **model_opts)
    base.config.use_cache = False
    if qlora:
        base = prepare_model_for_kbit_training(base, use_gradient_checkpointing=True)
    else:
        base.enable_input_require_grads()
    adapted = get_peft_model(base, LoraConfig(r=rank, lora_alpha=rank * 2, lora_dropout=0.05,
                                               target_modules="all-linear", task_type="CAUSAL_LM"))
    args = TrainingArguments(output_dir=str(output), per_device_train_batch_size=1,
                             per_device_eval_batch_size=1, gradient_accumulation_steps=16,
                             learning_rate=1e-4, num_train_epochs=epochs, max_steps=max_steps,
                             gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False},
                             bf16=bf16, fp16=not bf16, optim="paged_adamw_8bit" if qlora else "adamw_torch",
                             eval_strategy="epoch", save_strategy="epoch", save_total_limit=2,
                             report_to="none", logging_steps=5, seed=seed, remove_unused_columns=False,
                             dataloader_num_workers=0)
    collator = DataCollatorForSeq2Seq(tokenizer, padding=True, label_pad_token_id=-100, return_tensors="pt")
    trainer = Trainer(model=adapted, args=args, train_dataset=train, eval_dataset=evaluation,
                      data_collator=collator, processing_class=tokenizer)
    trainer.train()
    final = output / "adapter"
    trainer.save_model(str(final))
    tokenizer.save_pretrained(final)
    (output / "run.json").write_text(json.dumps({"model": model, "revision_requested": revision,
        "resolved_revision": getattr(base.config, "_commit_hash", None), "qlora": qlora, "rank": rank,
        "seed": seed, "max_length": max_length, "epochs": epochs, "max_steps": max_steps,
        "train_examples": len(train), "eval_examples": len(evaluation)}, indent=2), encoding="utf-8")
