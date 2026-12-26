"""Local-first creative session shared by desktop, batch and HTTP interfaces."""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from threading import Lock
from uuid import uuid4

from .backends import DEFAULT_MODEL, LocalBackend
from .dataset import read_jsonl, source_id, write_jsonl
from .engine import rewrite
from .models import model_policy
from .prosody import compare
from .style import Style

MAX_SOURCE = 20_000
MAX_CANDIDATES = 8
MAX_BATCH_JOBS = 1000


def digest_file(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@dataclass(frozen=True)
class ModelSettings:
    model: str = DEFAULT_MODEL
    revision: str | None = None
    adapter: str | None = None
    download: bool = False
    quantize: bool = False
    max_tokens: int = 1024
    seed: int = 42
    device: str = "auto"

    def __post_init__(self):
        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError('Choose a local model or explicit Hub model ID')
        if self.revision is not None and not isinstance(self.revision, str):
            raise ValueError('Invalid model revision')
        if self.adapter is not None and (not isinstance(self.adapter, str) or not self.adapter.strip()):
            raise ValueError('Invalid adapter path')
        if type(self.max_tokens) is not int or not 1 <= self.max_tokens <= 4096 or type(self.seed) is not int or not 0 <= self.seed < 2**32:
            raise ValueError('Token budget must be 1–4096 and seed an unsigned 32-bit integer')
        if type(self.download) is not bool or type(self.quantize) is not bool:
            raise ValueError('Download and quantize must be booleans')
        if self.device not in ("auto", "cpu", "cuda") or (self.device == "cpu" and self.quantize):
            raise ValueError("Invalid model device/quantization combination")
        model_policy(self.model, self.quantize)


def verified_export(path: Path) -> dict:
    """Check the complete exported inventory, not just the adapter's config."""
    manifest_path = path / 'gobshite-export.json'
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError('Expected a local Gobshite export manifest')
    data = json.loads(manifest_path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('Invalid export manifest')
    hashes = data.get('files_sha256')
    if not isinstance(hashes, dict) or not hashes:
        raise ValueError('Export has no file hashes')
    for name, expected in hashes.items():
        rel = PurePosixPath(name)
        if (not name or rel.is_absolute() or '..' in rel.parts or '\\' in name or ':' in name
                or rel.as_posix() != name or name == 'gobshite-export.json'
                or not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected)):
            raise ValueError('Unsafe export manifest entry')
    actual = set()
    for item in path.rglob('*'):
        if item.is_symlink():
            raise ValueError('Export contains symbolic links')
        if item.is_file() and item != manifest_path:
            actual.add(item.relative_to(path).as_posix())
    if actual != set(hashes):
        raise ValueError('Export inventory differs from manifest')
    for name, expected in hashes.items():
        if digest_file(path / name) != expected:
            raise ValueError(f'Export hash mismatch: {name}')
    if data.get('format') not in ('peft-lora-safetensors', 'hf-merged-safetensors') or not isinstance(data.get('model'), str) or not re.fullmatch('[0-9a-f]{40}', data.get('base_revision') or ''):
        raise ValueError('Unknown export format or missing pinned revision')
    return data


def select_export(path: Path, settings: ModelSettings | None = None) -> ModelSettings:
    path = path.resolve(strict=True)
    manifest = verified_export(path)
    settings = settings or ModelSettings()
    if manifest['format'] == 'hf-merged-safetensors':
        if not (path / 'config.json').is_file() or not list(path.glob('*.safetensors')):
            raise ValueError('Merged export is missing config or weights')
        return replace(settings, model=str(path), revision=None, adapter=None, download=False)
    return replace(settings, model=manifest['model'], revision=manifest['base_revision'], adapter=str(path))


def resolve_settings(settings: ModelSettings) -> ModelSettings:
    if Path(settings.model).is_dir():
        path = Path(settings.model).resolve()
        if (path / 'gobshite-export.json').exists():
            data = verified_export(path)
            if data['format'] != 'hf-merged-safetensors':
                raise ValueError('Select a PEFT export as an adapter, not a base model')
        settings = replace(settings, model=str(path), revision=None, download=False)
    if settings.adapter:
        path = Path(settings.adapter).resolve(strict=True)
        # Accept completed training directories as well as exported adapter dirs.
        if (path / 'run.json').is_file():
            from .export import inspect_run
            report, path, revision, _ = inspect_run(path)
            if settings.model != report['model'] or (settings.revision and settings.revision != revision):
                raise ValueError('Training run base model or revision does not match')
            settings = replace(settings, revision=revision)
        if (path / 'gobshite-export.json').exists():
            manifest = verified_export(path)
            if manifest['format'] != 'peft-lora-safetensors' or settings.model != manifest['model'] or (settings.revision and settings.revision != manifest['base_revision']):
                raise ValueError('Export base model or revision does not match')
            settings = replace(settings, revision=manifest['base_revision'])
        cfg = json.loads((path / 'adapter_config.json').read_text(encoding='utf-8'))
        if cfg.get('peft_type') != 'LORA' or not (path / 'adapter_model.safetensors').is_file() or cfg.get('base_model_name_or_path') != settings.model:
            raise ValueError('Expected matching PEFT LoRA safetensors adapter')
        pinned = cfg.get('revision')
        if pinned and settings.revision and pinned != settings.revision:
            raise ValueError('Adapter base revision mismatch')
        revision = pinned or settings.revision
        if not Path(settings.model).is_dir() and not re.fullmatch('[0-9a-f]{40}', revision or ''):
            raise ValueError('Adapter requires an exact 40-character base revision')
        settings = replace(settings, adapter=str(path), revision=revision)
    return settings


def request(data: dict) -> tuple[str, Style, int, bool]:
    if not isinstance(data, dict) or set(data) - {'source', 'style', 'candidates', 'lyrics'}:
        raise ValueError('Expected source, optional style, candidates and lyrics')
    source = data.get('source')
    count, lyrics = data.get('candidates', 1), data.get('lyrics', False)
    if not isinstance(source, str) or not source.strip() or len(source) > MAX_SOURCE:
        raise ValueError(f'Source must contain 1–{MAX_SOURCE} characters')
    if type(count) is not int or not 1 <= count <= MAX_CANDIDATES or type(lyrics) is not bool:
        raise ValueError(f'Candidates must be 1–{MAX_CANDIDATES}; lyrics must be boolean')
    style = Style.from_dict(data.get('style', {}))
    if lyrics:
        style = replace(style, preserve_structure=True, preserve_lines=True, preserve_rhyme_scheme=True, preserve_syllables=True)
    return source, style, count, lyrics


class Session:
    """Own one model at a time; serialize access and never silently fall back."""
    def __init__(self, *, factory=LocalBackend, dictionary=None):
        self.factory, self.dictionary = factory, dictionary or {}
        self.lock = Lock()
        self.settings = self.backend = None

    def _load(self, settings: ModelSettings):
        # Do not rehash gigabytes of weights for every call. Model settings
        # are frozen for a loaded session; restart/unload to inspect edits.
        if settings != self.settings or self.backend is None:
            self.backend = self.settings = None
            resolved = resolve_settings(settings)
            self.backend = self.factory(resolved.model, adapter=resolved.adapter, revision=resolved.revision,
                                        download=resolved.download, quantize=resolved.quantize,
                                        max_tokens=resolved.max_tokens, seed=resolved.seed, device=resolved.device)
            self.settings, self.resolved = settings, resolved

    def load(self, settings: ModelSettings):
        with self.lock:
            self._load(settings)

    def run(self, settings: ModelSettings, data: dict) -> dict:
        source, style, count, lyrics = request(data)
        with self.lock:
            self._load(settings)
            backend = self.backend
            results = rewrite(source, style, backend, candidates=count)
            for result in results:
                if lyrics:
                    report = compare(source, result['output'], self.dictionary)
                    result['prosody'] = report
            return {'request_id': uuid4().hex, 'source': source, 'style': style.to_dict(), 'lyrics': lyrics,
                    'model': {'id': self.resolved.model, 'revision': getattr(backend, 'resolved_revision', None) or self.resolved.revision,
                              'adapter': self.resolved.adapter, 'quantize': self.resolved.quantize}, 'candidates': results}

    def generate_messages(self, settings: ModelSettings, messages: list[dict[str,str]]):
        with self.lock:
            self._load(settings)
            value=self.backend.generate(messages)
            return value, {'id':self.resolved.model,'revision':getattr(self.backend,'resolved_revision',None) or self.resolved.revision,'adapter':self.resolved.adapter}

    def unload(self):
        with self.lock:
            self.backend = self.settings = None


def queue_for_review(path: Path, result: dict) -> dict:
    from . import review
    # A creative session never confers training rights or approvals. Explicitly
    # queued candidates use the immutable source/style snapshot, not GUI edits.
    rows = [{'source_id': source_id(result['source']), 'source': result['source'], 'style': result['style'],
             'candidate_id': f"{result['request_id']}:{i}", 'output': c['output'], 'review': 'pending',
             'provenance': {'origin': 'local-creative-session', 'rights': 'unverified', 'teacher': result['model']}}
            for i, c in enumerate(result['candidates'])]
    if not path.exists():
        review.init(path)
    return review.import_rows(path, rows)


def batch_file(source: Path, output: Path, settings: ModelSettings, session: Session, *, max_jobs=100) -> dict:
    if output.exists():
        raise FileExistsError('Choose a new output file')
    if type(max_jobs) is not int or not 1 <= max_jobs <= MAX_BATCH_JOBS:
        raise ValueError('max_jobs must be 1–1000')
    rows = read_jsonl(source)
    if not rows or sum(request(row)[2] for row in rows) > max_jobs:
        raise ValueError('Empty batch or candidate count exceeds explicit job limit')
    counts = {'rows': len(rows), 'candidates': 0, 'passing': 0}
    def results():
        for row in rows:
            result = session.run(settings, row)
            counts['candidates'] += len(result['candidates'])
            counts['passing'] += sum(c['validation']['passed'] for c in result['candidates'])
            yield result
    write_jsonl(output, results())
    return counts
