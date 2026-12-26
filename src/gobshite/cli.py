from __future__ import annotations

import argparse
import json
import sys
from importlib.resources import files
from pathlib import Path
from . import __version__
from .backends import DEFAULT_MODEL, FlowBackend, LocalBackend
from .dataset import prepare, read_jsonl, source_id, write_jsonl
from .engine import rewrite
from .lexicon import retrieve
from .prompt import messages
from .style import AUTHENTICITY, DIALECTS, ERAS, REGISTERS, TECHNIQUES, Style
from .validate import validate


def style_args(parser):
    parser.add_argument("--style", type=Path, help="JSON profile; explicit CLI options override it")
    for name, choices in (("era", ERAS), ("dialect", DIALECTS), ("register", REGISTERS), ("authenticity", AUTHENTICITY), ("fusion-era", ERAS), ("fusion-dialect", DIALECTS)):
        parser.add_argument(f"--{name}", choices=choices)
    parser.add_argument("--year", type=int)
    for name in TECHNIQUES:
        parser.add_argument(f"--{name.replace('_', '-')}", type=int)
    for name in ("preserve_structure", "preserve_lines", "preserve_rhyme_scheme", "preserve_syllables"):
        parser.add_argument(f"--{name.replace('_', '-')}", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--protect", dest="protected_terms", action="append")


def get_style(args):
    data = json.loads(args.style.read_text(encoding="utf-8-sig")) if args.style else {}
    if not isinstance(data, dict):
        raise ValueError("Style file must contain a JSON object")
    for name in Style.__dataclass_fields__:
        value = getattr(args, name, None)
        if value is not None:
            data[name] = value
    return Style.from_dict(data)


def input_args(parser):
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--text")
    source.add_argument("--file", type=Path)
    source.add_argument("--stdin", action="store_true")


def get_text(args):
    if args.text is not None:
        return args.text
    if args.file:
        return args.file.read_text(encoding="utf-8-sig")
    return sys.stdin.read()


def backend_args(parser):
    parser.add_argument("--backend", choices=("local", "flowproviders"), default="local")
    parser.add_argument("--model")
    parser.add_argument("--adapter")
    parser.add_argument("--revision")
    parser.add_argument("--download", action="store_true", help="Allow Hugging Face model download")
    parser.add_argument("--quantize", action="store_true", help="4-bit CUDA model")
    parser.add_argument("--provider")
    parser.add_argument("--protocol", choices=("openai", "anthropic", "gemini"), default="openai")
    parser.add_argument("--allow-hosted", action="store_true", help="Authorize sending text to selected provider and possible billing")
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--seed", type=int, default=42)


def get_backend(args):
    if args.max_tokens <= 0:
        raise ValueError("max-tokens must be positive")
    if args.backend == "flowproviders":
        if not args.provider or not args.model:
            raise ValueError("Hosted calls require explicit --provider and --model")
        if not args.allow_hosted:
            raise PermissionError("Hosted calls require --allow-hosted")
        return FlowBackend(args.provider, args.model, args.allow_hosted, args.max_tokens, args.protocol)
    return LocalBackend(args.model or DEFAULT_MODEL, adapter=args.adapter, revision=args.revision, download=args.download,
                        max_tokens=args.max_tokens, quantize=args.quantize, seed=args.seed)


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def build_parser():
    p = argparse.ArgumentParser(prog="gobshite", description="British linguistic bollocks, without losing the plot.")
    p.add_argument("--version", action="version", version=__version__)
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("styles", help="List supported style dimensions")
    commands.add_parser("seed", help="Print the bundled original seed dataset as JSONL")
    for name in ("prompt", "rewrite", "validate", "lexicon"):
        command = commands.add_parser(name)
        style_args(command)
        if name != "lexicon":
            input_args(command)
        if name == "rewrite":
            backend_args(command)
            command.add_argument("--candidates", type=int, default=1)
            command.add_argument("--json", action="store_true")
        if name == "validate":
            command.add_argument("--output-file", type=Path, required=True)
    prep = commands.add_parser("prepare", help="Export approved records into source-disjoint SFT datasets")
    prep.add_argument("input", type=Path)
    prep.add_argument("output_dir", type=Path)
    prep.add_argument("--eval-fraction", type=float, default=0.2)
    prep.add_argument("--seed", type=int, default=42)
    gen = commands.add_parser("generate", help="Generate a bounded batch of pending training candidates")
    gen.add_argument("input", type=Path, help="JSONL rows with source, style, provenance")
    gen.add_argument("output", type=Path)
    gen.add_argument("--limit", type=int, default=10, help="Maximum number of source rows")
    gen.add_argument("--candidates", type=int, default=1)
    backend_args(gen)
    train = commands.add_parser("train", help="Local completion-only LoRA SFT (CUDA optional extra required)")
    train.add_argument("train", type=Path)
    train.add_argument("eval", type=Path)
    train.add_argument("output_dir", type=Path)
    train.add_argument("--model", default=DEFAULT_MODEL)
    train.add_argument("--revision")
    train.add_argument("--download", action="store_true")
    train.add_argument("--qlora", action=argparse.BooleanOptionalAction, default=True)
    train.add_argument("--max-length", type=int, default=1024)
    train.add_argument("--epochs", type=float, default=2)
    train.add_argument("--rank", type=int, default=16)
    train.add_argument("--seed", type=int, default=42)
    train.add_argument("--max-steps", type=int, default=-1)
    return p


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = build_parser()
    args = p.parse_args(argv)
    try:
        if args.command == "styles":
            emit({"eras": ERAS, "dialects": DIALECTS, "registers": REGISTERS, "authenticity": AUTHENTICITY, "controls": TECHNIQUES, "defaults": Style().to_dict()})
        elif args.command == "seed":
            print(files("gobshite.data").joinpath("seed.jsonl").read_text(encoding="utf-8"), end="")
        elif args.command == "lexicon":
            emit(retrieve(get_style(args)))
        elif args.command == "prompt":
            emit(messages(get_text(args), get_style(args)))
        elif args.command == "validate":
            result = validate(get_text(args), args.output_file.read_text(encoding="utf-8-sig"), get_style(args))
            emit(result.to_dict())
            return 0 if result.passed else 2
        elif args.command == "rewrite":
            source, style = get_text(args), get_style(args)
            if not source.strip() or not 1 <= args.candidates <= 20:
                raise ValueError("Non-empty source and 1–20 candidates required")
            results = rewrite(source, style, get_backend(args), candidates=args.candidates)
            passing = [r for r in results if r["validation"]["passed"]]
            if args.json:
                emit(results)
            elif passing:
                print(passing[0]["output"])
            else:
                print("No structurally valid candidate; use --json to inspect", file=sys.stderr)
            return 0 if passing else 2
        elif args.command == "prepare":
            train, evaluation = prepare(read_jsonl(args.input), eval_fraction=args.eval_fraction, seed=args.seed)
            if args.output_dir.exists():
                raise FileExistsError("Output directory already exists; use a new directory")
            args.output_dir.mkdir(parents=True)
            write_jsonl(args.output_dir / "train.jsonl", train)
            write_jsonl(args.output_dir / "eval.jsonl", evaluation)
            emit({"train": len(train), "eval": len(evaluation)})
        elif args.command == "generate":
            if not 1 <= args.limit <= 1000 or not 1 <= args.candidates <= 20:
                raise ValueError("limit must be 1–1000 and candidates 1–20")
            if args.output.exists():
                raise FileExistsError("Output already exists")
            rows = read_jsonl(args.input)[:args.limit]
            if not rows:
                raise ValueError("No source rows")
            validated = []
            for row in rows:
                source, style = row["source"], Style.from_dict(row.get("style", {}))
                provenance = row.get("provenance", {})
                if not isinstance(source, str) or not source.strip() or not provenance.get("origin") or provenance.get("rights") not in {"original", "public-domain", "licensed-for-training"}:
                    raise ValueError("Every input needs source text and explicit source training rights")
                validated.append((source, style, provenance))
            backend = get_backend(args)
            def generate_rows():
                for source, style, provenance in validated:
                    for result in rewrite(source, style, backend, candidates=args.candidates):
                        yield {"source_id": source_id(source), "source": source, "style": style.to_dict(), **result,
                               "review": "pending", "provenance": {"origin": "synthetic", "rights": "unverified", "source_provenance": provenance,
                               "teacher": {"backend": args.backend, "provider": args.provider, "model": args.model or DEFAULT_MODEL, "revision": args.revision}}}
            write_jsonl(args.output, generate_rows())
        elif args.command == "train":
            if args.max_length <= 0 or args.rank <= 0 or args.epochs <= 0 or args.max_steps == 0 or args.max_steps < -1:
                raise ValueError("Invalid training configuration")
            from .train import train_sft
            train_sft(args.train, args.eval, args.output_dir, model=args.model, revision=args.revision,
                      download=args.download, qlora=args.qlora, max_length=args.max_length, epochs=args.epochs,
                      rank=args.rank, seed=args.seed, max_steps=args.max_steps)
        return 0
    except (ValueError, OSError, RuntimeError, ImportError, KeyError, TypeError) as exc:
        # Do not expose potentially sensitive provider exceptions or raw data by default.
        if args.command in {"rewrite", "generate"} and getattr(args, "backend", None) == "flowproviders" and not isinstance(exc, (PermissionError, ValueError, FileExistsError, ImportError)):
            print(f"gobshite: hosted operation failed ({type(exc).__name__}); inspect provider locally", file=sys.stderr)
        else:
            print(f"gobshite: {exc}", file=sys.stderr)
        return 1
