"""Explicit candidate registry; architecture support is not hardware qualification."""
from __future__ import annotations

MODELS = (
    {"id": "Qwen/Qwen3-4B-Instruct-2507", "architecture": "causal", "parameters_b": 4, "recommended": "qlora", "status": "candidate", "notes": "Primary creative comparator; non-thinking instruct model."},
    {"id": "Qwen/Qwen3-1.7B", "architecture": "causal", "parameters_b": 1.7, "recommended": "qlora", "status": "experimental", "notes": "Non-thinking template must pass the completion prefix check."},
    {"id": "HuggingFaceTB/SmolLM3-3B", "architecture": "causal", "parameters_b": 3, "recommended": "qlora", "status": "experimental", "notes": "Non-thinking template and GPU stack require qualification."},
    {"id": "google/flan-t5-base", "architecture": "seq2seq", "parameters_b": .25, "recommended": "lora", "status": "candidate", "notes": "Separate encoder source and decoder target; CPU inference candidate."},
    {"id": "google/flan-t5-small", "architecture": "seq2seq", "parameters_b": .08, "recommended": "lora", "status": "candidate", "notes": "Very small latency comparator; quality unmeasured."},
    {"id": "google/flan-t5-large", "architecture": "seq2seq", "parameters_b": .78, "recommended": "lora", "status": "candidate", "notes": "Larger encoder-decoder comparator."},
    {"id": "Qwen/Qwen3.5-2B", "architecture": "multimodal-causal", "parameters_b": 2, "recommended": "bf16-lora", "status": "not-supported", "notes": "Separate multimodal architecture/runtime qualification needed; no silent substitution."},
)


def model_policy(model: str, quantize: bool) -> None:
    for entry in MODELS:
        if entry['id'].casefold() == model.casefold():
            if entry['status'] == 'not-supported':
                raise ValueError(f"{model}: {entry['notes']}")
            if quantize and entry['architecture'] == 'seq2seq':
                raise ValueError('FLAN-T5 requires unquantized LoRA; use --no-qlora (training) or omit --quantize (inference)')


def architecture(config) -> str:
    return 'seq2seq' if config.is_encoder_decoder else 'causal'


def template_options(tokenizer) -> dict:
    template = getattr(tokenizer, 'chat_template', '')
    return {'enable_thinking': False} if isinstance(template, str) and 'enable_thinking' in template else {}


def render_encoder_prompt(messages: list[dict[str, str]]) -> str:
    """Use exactly the same prompt serialisation for T5 train and inference."""
    if not messages or any(m.get('role') not in ('system', 'user') or not isinstance(m.get('content'), str) for m in messages):
        raise ValueError('Encoder input must be a nonempty system/user prompt')
    return '\n\n'.join(f"{m['role'].upper()}:\n{m['content']}" for m in messages) + '\n\nREWRITE:'


def encode_seq2seq(tokenizer, row: dict, max_length: int) -> dict:
    prompt = render_encoder_prompt(row['prompt'])
    completion = row['completion']
    if len(completion) != 1 or completion[0]['role'] != 'assistant' or not completion[0]['content'].strip():
        raise ValueError('Exactly one nonempty assistant target required')
    src = tokenizer(prompt, truncation=False, add_special_tokens=True)
    target = tokenizer(text_target=completion[0]['content'], truncation=False, add_special_tokens=True)
    if not src['input_ids'] or not target['input_ids'] or max(len(src['input_ids']), len(target['input_ids'])) > max_length:
        raise ValueError(f'Encoder or decoder target exceeds {max_length} tokens (no silent truncation)')
    return {'input_ids': src['input_ids'], 'attention_mask': src['attention_mask'], 'labels': target['input_ids']}


def resolve_device(torch, requested: str, quantize: bool = False) -> str:
    """Explicit CPU/CUDA selection. Training callers default to CUDA, never auto."""
    if requested not in ('cpu', 'cuda', 'auto'):
        raise ValueError('Device must be cpu, cuda or auto')
    actual = ('cuda' if torch.cuda.is_available() else 'cpu') if requested == 'auto' else requested
    if actual == 'cpu' and quantize:
        raise ValueError('4-bit training/inference requires CUDA; choose unquantized LoRA for CPU')
    if actual == 'cuda' and not torch.cuda.is_available():
        raise RuntimeError('CUDA unavailable; no implicit CPU fallback')
    return actual


def device_metrics(torch, actual: str) -> dict:
    cuda = actual == 'cuda'
    return {'runtime_device': actual, 'device': torch.cuda.get_device_name(0) if cuda else 'cpu',
            'cuda_peak_allocated_bytes': torch.cuda.max_memory_allocated() if cuda else None,
            'cuda_peak_reserved_bytes': torch.cuda.max_memory_reserved() if cuda else None,
            'torch_version': str(torch.__version__), 'cuda_version': torch.version.cuda}
