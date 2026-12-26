from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Protocol
from .encoder_prompts import LEGACY, NATURAL, PROFILES, fit_natural
from .models import architecture, model_policy, fit_encoder_prompt, encoder_limit, template_options, resolve_device, EncoderBudgetError

DEFAULT_MODEL = "Qwen/Qwen3-4B-Instruct-2507"

class Backend(Protocol):
    def generate(self, messages: list[dict[str, str]]) -> str: ...


def extract_text(output) -> str:
    """Decode documented native chat response shapes; fail rather than stringify errors."""
    if isinstance(output, str) and output.strip():
        return output.strip()
    if isinstance(output, dict):
        if output.get("choices"):
            choice = output["choices"][0]
            content = choice.get("message", {}).get("content")
            if isinstance(content, str) and content.strip() and choice.get("finish_reason") not in {"length", "content_filter"}:
                return content.strip()
        message = output.get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str) and output.get("done_reason") != "length":
            return message["content"].strip()
        if isinstance(output.get("content"), list) and output.get("stop_reason") != "max_tokens":
            value = "\n".join(b.get("text", "") for b in output["content"] if b.get("type") == "text")
            if value.strip():
                return value.strip()
        if output.get("candidates"):
            candidate = output["candidates"][0]
            if candidate.get("finishReason") not in {"MAX_TOKENS", "SAFETY"}:
                value = "\n".join(p.get("text", "") for p in candidate.get("content", {}).get("parts", []) if not p.get("thought"))
                if value.strip():
                    return value.strip()
    raise RuntimeError("Provider returned no complete supported text response")

@dataclass
class FlowBackend:
    provider: str
    model: str
    allow_hosted: bool = False
    max_tokens: int = 1024
    protocol: str = "openai"
    last_usage: dict | None = field(default=None, init=False)

    def generate(self, messages: list[dict[str, str]]) -> str:
        self.last_usage = None
        if not self.allow_hosted:
            raise PermissionError("Explicit hosted disclosure/billing consent is required (--allow-hosted)")
        from flowproviders import InferenceRequest, UniversalProviderClient
        if self.protocol == "openai":
            inputs, params = {"messages": messages}, {"max_tokens": self.max_tokens}
        elif self.protocol == "anthropic":
            inputs = {"system": messages[0]["content"], "messages": messages[1:]}
            params = {"max_tokens": self.max_tokens}
        elif self.protocol == "gemini":
            inputs = {"systemInstruction": {"parts": [{"text": messages[0]["content"]}]}, "contents": [{"role": "user", "parts": [{"text": messages[1]["content"]}]}]}
            params = {"generationConfig": {"maxOutputTokens": self.max_tokens}}
        else:
            raise ValueError("Unsupported protocol")
        request = InferenceRequest(provider=self.provider, operation="chat", model=self.model,
                                   inputs=inputs, parameters=params, timeout_seconds=60, max_response_bytes=2 * 1024 * 1024)
        def authorize(candidate):
            if candidate.provider != self.provider or candidate.model != self.model or candidate.operation != "chat":
                raise PermissionError("Unapproved destination or operation")
        with UniversalProviderClient(authorize=authorize) as client:
            result = client.submit(request)
        # Only retain numeric usage counters, never raw provider payloads or credentials.
        usage = getattr(result, "usage", None)
        if hasattr(usage, "to_dict"):
            usage = usage.to_dict()
        if isinstance(usage, dict):
            keys = {"input_tokens", "output_tokens", "prompt_tokens", "completion_tokens", "total_tokens", "cached_tokens"}
            self.last_usage = {key: value for key, value in usage.items() if key in keys and type(value) is int and value >= 0} or None
        return extract_text(result.output)

class LocalBackend:
    def __init__(self, model: str = DEFAULT_MODEL, *, adapter: str | None = None, revision: str | None = None,
                 download: bool = False, max_tokens: int = 1024, quantize: bool = False, seed: int = 42, device: str = "auto",
                 max_input_tokens: int = 1024, do_sample: bool = True,
                 encoder_prompt_profile: str = LEGACY):
        model_policy(model, quantize)
        if encoder_prompt_profile not in PROFILES:
            raise ValueError('Unknown encoder prompt profile')
        if encoder_prompt_profile != LEGACY and adapter:
            raise ValueError('Experimental encoder format is only supported for an unadapted base model')
        self.encoder_prompt_profile = encoder_prompt_profile
        if adapter:
            cfg = json.loads((Path(adapter) / 'adapter_config.json').read_text(encoding='utf-8'))
            if cfg.get('base_model_name_or_path') != model:
                raise ValueError('Adapter base model does not match --model')
            pinned = cfg.get('revision')
            if pinned:
                if revision and revision != pinned:
                    raise ValueError('Adapter base revision does not match --revision')
                revision = pinned
        import torch
        from transformers import AutoConfig, AutoModelForCausalLM, AutoModelForSeq2SeqLM, AutoTokenizer, BitsAndBytesConfig, set_seed
        self.torch, self.max_tokens = torch, max_tokens
        self.do_sample = do_sample
        self.last_generation = None
        set_seed(seed)
        opts = {"local_files_only": not download, "trust_remote_code": False, "revision": revision}
        config = AutoConfig.from_pretrained(model, **opts)
        self.architecture = architecture(config)
        if encoder_prompt_profile != LEGACY and self.architecture != "seq2seq":
            raise ValueError("Experimental encoder format requires an encoder-decoder model")
        if self.architecture == "seq2seq" and quantize:
            raise ValueError("Encoder-decoder inference requires unquantized weights")
        self.tokenizer = AutoTokenizer.from_pretrained(model, **opts)
        self.encoder_max_length = encoder_limit(self.tokenizer, max_input_tokens, config) if self.architecture == "seq2seq" else None
        self.last_prompt_budget = None
        cuda = resolve_device(torch, device, quantize) == "cuda"
        dtype = torch.bfloat16 if cuda and torch.cuda.is_bf16_supported() else (torch.float16 if cuda else torch.float32)
        kwargs = {**opts, "torch_dtype": dtype, "device_map": {"": 0 if cuda else "cpu"}}
        if quantize:
            kwargs["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=dtype, bnb_4bit_use_double_quant=True)
        loader = AutoModelForSeq2SeqLM if self.architecture == "seq2seq" else AutoModelForCausalLM
        self.model = loader.from_pretrained(model, **kwargs)
        if adapter:
            from peft import PeftModel
            self.model = PeftModel.from_pretrained(self.model, adapter, local_files_only=True)
        self.model.eval()
        self.resolved_revision = getattr(self.model.config, "_commit_hash", None)
        if revision and not Path(model).is_dir() and len(revision) == 40 and self.resolved_revision != revision:
            raise ValueError("Loaded base revision differs from requested commit")

    def generate(self, messages: list[dict[str, str]]) -> str:
        self.last_prompt_budget = None
        self.last_generation = {'phase': 'prompt-fit', 'architecture': self.architecture,
                                'max_new_tokens': self.max_tokens}
        try:
            if self.architecture == "seq2seq":
                if getattr(self, 'encoder_prompt_profile', LEGACY) == NATURAL:
                    prompt, self.last_prompt_budget = fit_natural(self.tokenizer, messages, self.encoder_max_length)
                else:
                    prompt, self.last_prompt_budget = fit_encoder_prompt(self.tokenizer, messages, self.encoder_max_length)
                encoded = self.tokenizer(prompt, return_tensors="pt", truncation=False, add_special_tokens=True)
            else:
                encoded = self.tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=True, return_tensors="pt", return_dict=True, **template_options(self.tokenizer))
            self.last_generation['phase'] = 'encode'
            encoded = encoded.to(self.model.device)
            length = encoded["input_ids"].shape[-1]
            self.last_generation['input_tokens'] = length
            maximum = getattr(self.model.config, "max_position_embeddings", None)
            if maximum and (length if self.architecture == "seq2seq" else length + self.max_tokens) > maximum:
                self.last_generation['reason'] = 'context-budget'
                raise ValueError("Input and output budget exceed model context")
            self.last_generation['phase'] = 'generate'
            with self.torch.inference_mode():
                ids = self.model.generate(**encoded, max_new_tokens=self.max_tokens, do_sample=self.do_sample,
                                          **({"temperature": 0.8, "top_p": 0.9} if self.do_sample else {}),
                                          pad_token_id=self.tokenizer.pad_token_id if self.tokenizer.pad_token_id is not None else self.tokenizer.eos_token_id)
            generated = ids[0, 1:] if self.architecture == "seq2seq" else ids[0, length:]
            self.last_generation['phase'] = 'decode'
            eos = getattr(getattr(self.model, 'generation_config', None), 'eos_token_id', None)
            if eos is None:
                eos = self.tokenizer.eos_token_id
            eos_ids = set(eos if isinstance(eos, (list, tuple)) else [eos]) - {None}
            token_ids = generated.tolist()
            terminated = any(token in eos_ids for token in token_ids)
            self.last_generation.update(output_tokens=len(token_ids), eos_observed=terminated)
            # EOS in the last allowed slot is a complete generation, not truncation.
            if len(token_ids) >= self.max_tokens and not terminated:
                self.last_generation['reason'] = 'output-budget-without-eos'
                raise RuntimeError("Generation reached token budget without EOS; increase --max-tokens")
            output = self.tokenizer.decode(generated, skip_special_tokens=True).strip()
            if not output:
                self.last_generation['reason'] = 'empty-decoded-output'
                raise RuntimeError("Generation produced no decoded text")
            self.last_generation['phase'] = 'complete'
            return output
        except EncoderBudgetError as exc:
            self.last_prompt_budget = exc.diagnostic
            self.last_generation['reason'] = 'mandatory-encoder-budget'
            raise
        except (RuntimeError, ValueError, OSError):
            self.last_generation.setdefault('reason', 'failure-' + self.last_generation['phase'])
            raise
