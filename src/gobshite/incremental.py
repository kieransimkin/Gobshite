"""Warm-start LoRA from a verified parent; preserve its entire train provenance."""
from __future__ import annotations

from collections import defaultdict, deque
import hashlib
import json

from .dataset import read_jsonl


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def row_id(row):
    # Cluster representatives can change as the corpus grows; content cannot.
    data = [row['source_id'], row['prompt'], row['completion']]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def select_replay(train, previous, *, limit, seed):
    if type(limit) is not int or not 1 <= limit <= 100000:
        raise ValueError('Replay limit must be 1–100000')
    old = {row_id(r) for r in previous}
    current = {row_id(r) for r in train}
    if not old or not old <= current:
        raise ValueError('Parent training examples must all remain in the current training split')
    fresh = [r for r in train if row_id(r) not in old]
    if not fresh:
        raise ValueError('No new training examples')
    from .dpo import _source
    groups = defaultdict(list)
    for row in train:
        if row_id(row) in old:
            _, style = _source(row)
            groups[style.dialect].append(row)
    buckets = [deque(sorted(groups[d], key=lambda r: hashlib.sha256(
        f'{seed}:{row_id(r)}'.encode()).hexdigest())) for d in sorted(groups)]
    replay = []
    while buckets and len(replay) < limit:
        for bucket in buckets:
            if len(replay) == limit:
                break
            replay.append(bucket.popleft())
        buckets = [bucket for bucket in buckets if bucket]
    selected = sorted(fresh + replay, key=lambda r: hashlib.sha256(
        f'{seed}:mix:{row_id(r)}'.encode()).hexdigest())
    return selected, {'new_examples': len(fresh), 'replay_examples': len(replay),
                      'selected_sha256': hashlib.sha256(
                          json.dumps([row_id(r) for r in selected]).encode()).hexdigest()}


def verify_parent(run, dataset, report_sha, *, model, revision, rank, qlora):
    from .export import inspect_run
    if not report_sha or sha(run / 'run.json') != report_sha:
        raise ValueError('Parent run report hash mismatch')
    report, adapter, resolved, hashes = inspect_run(run)
    if (report.get('stage') != 'sft' or report['model'] != model or resolved != revision
            or report.get('rank') != rank or report.get('qlora') != qlora
            or not report.get('adapter_sha256') or hashes != report['adapter_sha256']):
        raise ValueError('Parent training recipe or adapter mismatch')
    for name in ('train', 'eval'):
        if sha(dataset / (name + '.jsonl')) != report[name + '_sha256']:
            raise ValueError('Parent training export changed')
    return adapter, read_jsonl(dataset / 'train.jsonl')
