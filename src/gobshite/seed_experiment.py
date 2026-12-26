"""CPU-only, randomly initialized training experiment on approved original seeds.

Not a pretrained adapter or production rewrite backend. No network access,
external teachers, pending examples or model downloads.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import time
from importlib.resources import files
from pathlib import Path

import torch
from torch import nn
from safetensors.torch import load_file, save_file

from .dataset import prepare, write_jsonl, read_jsonl
from .qualify import environment, save_json
from .style import Style
from .validate import validate

PAD, BOS, EOS = 256, 257, 258
VOCAB, LIMIT, DIM, VERSION = 259, 512, 48, 1


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def approved_seed():
    raw = files('gobshite.data').joinpath('seed.jsonl').read_text(encoding='utf-8')
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if any(r['review'] != 'approved' or r['provenance']['rights'] != 'original' for r in rows):
        raise ValueError('Expected only approved original bundled seeds')
    train, evaluation = prepare(rows)
    return train, evaluation, hashlib.sha256(raw.encode('utf-8')).hexdigest()


def tokens(row):
    data = json.loads(row['prompt'][1]['content'])
    style = Style.from_dict(data['style'])
    # Fixed UTF-8 vocabulary; no tokenizer fitted to evaluation material.
    text = json.dumps(list(style.to_dict().values()), ensure_ascii=False, separators=(',', ':')) + '\n' + data['source']
    src = [*text.encode('utf-8'), EOS]
    target = [BOS, *row['completion'][0]['content'].encode('utf-8'), EOS]
    if max(len(src), len(target)) > LIMIT:
        raise ValueError('Seed example exceeds context; no silent truncation')
    return src, target


class TinyRewrite(nn.Module):
    def __init__(self):
        super().__init__()
        self.embedding = nn.Embedding(VOCAB, DIM, padding_idx=PAD)
        self.positions = nn.Embedding(LIMIT, DIM)
        self.network = nn.Transformer(d_model=DIM, nhead=4, num_encoder_layers=1,
                                      num_decoder_layers=1, dim_feedforward=96,
                                      dropout=0., batch_first=True)
        self.output = nn.Linear(DIM, VOCAB)

    def embed(self, ids):
        return self.embedding(ids) * math.sqrt(DIM) + self.positions(torch.arange(ids.size(1), device=ids.device))

    def encode(self, src):
        return self.network.encoder(self.embed(src), src_key_padding_mask=src.eq(PAD))

    def decode(self, src, memory, target):
        mask = torch.ones((target.size(1), target.size(1)), dtype=torch.bool, device=target.device).triu(1)
        states = self.network.decoder(self.embed(target), memory, tgt_mask=mask,
                                      tgt_key_padding_mask=target.eq(PAD), memory_key_padding_mask=src.eq(PAD))
        return self.output(states)

    def forward(self, src, target):
        return self.decode(src, self.encode(src), target)


def collate(rows):
    sources, targets = zip(*rows)
    def pad(values):
        length = max(map(len, values))
        return torch.tensor([v + [PAD] * (length - len(v)) for v in values], dtype=torch.long)
    return pad(sources), pad(targets)


def loss(model, rows, *, reduction='mean'):
    src, target = collate(rows)
    logits = model(src, target[:, :-1])
    return nn.functional.cross_entropy(logits.reshape(-1, VOCAB), target[:, 1:].reshape(-1), ignore_index=PAD, reduction=reduction)


@torch.no_grad()
def mean_loss(model, rows):
    model.eval()
    total = sum(loss(model, rows[i:i+4], reduction='sum').item() for i in range(0, len(rows), 4))
    value = total / sum(len(t) - 1 for _, t in rows)
    if not math.isfinite(value):
        raise RuntimeError('Non-finite evaluation loss')
    return value


@torch.no_grad()
def generate(model, src_ids, max_bytes=160):
    model.eval()
    src = torch.tensor([src_ids], dtype=torch.long)
    memory = model.encode(src)
    target = torch.tensor([[BOS]], dtype=torch.long)
    result = []
    for _ in range(max_bytes):
        scores = model.decode(src, memory, target)[0, -1].clone()
        scores[PAD] = scores[BOS] = -torch.inf
        token = int(scores.argmax())
        if token == EOS:
            try:
                return bytes(result).decode('utf-8'), True
            except UnicodeDecodeError:
                return bytes(result).decode('utf-8', errors='replace'), False
        result.append(token)
        target = torch.cat([target, torch.tensor([[token]])], dim=1)
    return bytes(result).decode('utf-8', errors='replace'), False


def evaluate(model, rows):
    results = []
    for row in rows:
        src, _ = tokens(row)
        data = json.loads(row['prompt'][1]['content'])
        output, complete = generate(model, src)
        verdict = validate(data['source'], output, Style.from_dict(data['style'])) if output.strip() else None
        results.append({'source_id': row['source_id'], 'source': data['source'], 'style': data['style'],
                        'target': row['completion'][0]['content'], 'output': output, 'complete': complete,
                        'validation': verdict.to_dict() if verdict is not None else None})
    return {'total': len(results), 'completed': sum(r['complete'] and bool(r['output'].strip()) for r in results),
            'exact_matches': sum(r['output'] == r['target'] for r in results),
            'structural_passes': sum(bool(r['complete'] and r['validation'] and r['validation']['passed']) for r in results),
            'cases': results}


def run(root: Path, *, steps: int = 120, seed: int = 42, threads: int = 2) -> dict:
    if not 1 <= steps <= 2000 or not 1 <= threads <= 8:
        raise ValueError('steps must be 1–2000 and threads 1–8')
    train, evaluation, seed_hash = approved_seed()
    tr, ev = [tokens(r) for r in train], [tokens(r) for r in evaluation]
    root.mkdir(parents=True, exist_ok=False)
    write_jsonl(root/'train.jsonl', train)
    write_jsonl(root/'eval.jsonl', evaluation)
    torch.set_num_threads(threads)
    torch.manual_seed(seed)
    rng = random.Random(seed)
    model = TinyRewrite()
    initial = {'train_loss': mean_loss(model, tr), 'eval_loss': mean_loss(model, ev)}
    optimizer = torch.optim.AdamW(model.parameters(), lr=.002)
    started = time.monotonic()
    history = []
    for step in range(1, steps + 1):
        model.train()
        batch = rng.sample(tr, min(4, len(tr)))
        optimizer.zero_grad(set_to_none=True)
        value = loss(model, batch)
        if not bool(torch.isfinite(value)):
            raise RuntimeError('Non-finite training loss')
        value.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 1., error_if_nonfinite=True)
        optimizer.step()
        if step == 1 or step % 40 == 0 or step == steps:
            record = {'step': step, 'train_loss': mean_loss(model, tr), 'eval_loss': mean_loss(model, ev)}
            history.append(record)
            print(json.dumps(record), flush=True)
    weights = root/'weights.safetensors'
    save_file({k: v.detach().contiguous() for k, v in model.state_dict().items()}, str(weights))
    report = {'version': VERSION, 'architecture': 'randomly initialized byte Transformer, 1 encoder + 1 decoder layer',
              'device': 'cpu', 'parameters': sum(p.numel() for p in model.parameters()),
              'seed': seed, 'threads': threads, 'steps': steps, 'seed_sha256': seed_hash,
              'train_examples': len(tr), 'eval_examples': len(ev),
              'train_source_groups': len({r['source_cluster'] for r in train}),
              'eval_source_groups': len({r['source_cluster'] for r in evaluation}),
              'files_sha256': {p.name: sha(p) for p in (root/'train.jsonl', root/'eval.jsonl', weights)},
              'initial': initial, 'final': history[-1], 'history': history,
              'training_seconds': time.monotonic()-started, 'environment': environment(),
              'quality_certified': False, 'pretrained': False, 'production_backend': False}
    report['heldout'] = evaluate(model, evaluation)
    save_json(root/'experiment.json', report)
    return report


def reload(root: Path) -> dict:
    report = json.loads((root/'experiment.json').read_text(encoding='utf-8'))
    if report['version'] != VERSION:
        raise ValueError('Unsupported experiment version')
    for name in ('train.jsonl', 'eval.jsonl', 'weights.safetensors'):
        if sha(root/name) != report['files_sha256'][name]:
            raise ValueError(f'Experiment file hash mismatch: {name}')
    torch.set_num_threads(report['threads'])
    model = TinyRewrite()
    model.load_state_dict(load_file(str(root/'weights.safetensors'), device='cpu'), strict=True)
    rows = read_jsonl(root/'eval.jsonl')
    actual = evaluate(model, rows)
    result = {'weights_sha256': sha(root/'weights.safetensors'), 'eval_loss': mean_loss(model, [tokens(r) for r in rows]),
              'output_parity': json.dumps(actual, sort_keys=True) == json.dumps(report['heldout'], sort_keys=True), 'quality_certified': False}
    result['loss_parity'] = math.isclose(result['eval_loss'], report['final']['eval_loss'], rel_tol=1e-6, abs_tol=1e-6)
    save_json(root/'reload.json', result)
    if not (result['output_parity'] and result['loss_parity']):
        raise RuntimeError('Independent reload does not reproduce experiment')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('train', 'reload'))
    parser.add_argument('root', type=Path)
    parser.add_argument('--steps', type=int, default=120)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--threads', type=int, default=2)
    args = parser.parse_args(argv)
    if args.action == 'train':
        run(args.root, steps=args.steps, seed=args.seed, threads=args.threads)
    else:
        print(json.dumps(reload(args.root), indent=2))


if __name__ == '__main__':
    main()
