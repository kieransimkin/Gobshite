from __future__ import annotations

import argparse
import json
import sqlite3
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
    training = commands.add_parser("training", help="Inspect and configure continuous daemon training")
    training.add_argument("--port", type=int)
    training.add_argument("--config-dir", type=Path)
    training_commands = training.add_subparsers(dest="training_command", required=True)
    training_commands.add_parser("status", help="Show training policy, recent trials and best comparable results")
    intake_status = training_commands.add_parser("intake", help="Show training intake bottlenecks and discovered publication metadata")
    intake_status.add_argument("--after", type=int, default=0)
    intake_status.add_argument("--limit", type=int, default=20)
    neutral = training_commands.add_parser("neutral-work", help="Inspect eligible speech awaiting neutral counterparts or current proposals")
    neutral.add_argument("--after", type=int, default=0)
    neutral.add_argument("--limit", type=int, default=20)
    neutral.add_argument("--dialect")
    neutral_action = neutral.add_mutually_exclusive_group()
    neutral_action.add_argument("--sample", help="Inspect proposals for one reviewed sample")
    neutral_action.add_argument("--submit", action="store_true", help="Explicitly submit one eligible sample for local neutral generation")
    configure = training_commands.add_parser("configure", help="Apply a live training policy patch")
    configure.add_argument("--file", type=Path, help="JSON settings patch")
    configure.add_argument("--enabled", action=argparse.BooleanOptionalAction, default=None)
    configure.add_argument("--journal")
    configure.add_argument("--intake-enabled", action=argparse.BooleanOptionalAction, default=None, help="Transfer reviewed speech pairs into pending journal review")
    configure.add_argument("--model")
    configure.add_argument("--revision")
    configure.add_argument("--pin-cached", action="store_true", help="Resolve an already cached Hub model revision without downloading")
    configure.add_argument("--device", choices=("cpu", "cuda"))
    configure.add_argument("--qlora", action=argparse.BooleanOptionalAction, default=None)
    configure.add_argument("--learning-rates", type=float, nargs="+")
    configure.add_argument("--min-examples", type=int)
    configure.add_argument("--interval-seconds", type=int)
    configure.add_argument("--rank", type=int)
    configure.add_argument("--epochs", type=float)
    configure.add_argument("--max-length", type=int)
    configure.add_argument("--gradient-accumulation", type=int)
    configure.add_argument("--seed", type=int)
    configure.add_argument("--eval-fraction", type=float)
    configure.add_argument("--min-free-mib", type=int)
    configure.add_argument("--incremental-enabled", action=argparse.BooleanOptionalAction, default=None)
    configure.add_argument("--incremental-min-new", type=int)
    configure.add_argument("--incremental-interval-seconds", type=int)
    configure.add_argument("--incremental-replay-examples", type=int)
    configure.add_argument("--incremental-learning-rate", type=float)
    configure.add_argument("--incremental-epochs", type=float)
    configure.add_argument("--dpo-enabled", action=argparse.BooleanOptionalAction, default=None)
    configure.add_argument("--dpo-min-train-pairs", type=int)
    configure.add_argument("--dpo-min-eval-pairs", type=int)
    configure.add_argument("--dpo-interval-seconds", type=int)
    configure.add_argument("--dpo-learning-rate", type=float)
    configure.add_argument("--dpo-beta", type=float)
    configure.add_argument("--dpo-epochs", type=int)
    configure.add_argument("--dpo-gradient-accumulation", type=int)
    approve = training_commands.add_parser("approve", help="Approve a qualified candidate after independent quality and rights review")
    approve.add_argument("qualification_id")
    approve.add_argument("--reviewer", required=True)
    approve.add_argument("--note", required=True)
    training_commands.add_parser("pin-serving", help="Pin the current unadapted serving base to the configured training revision")
    watch = training_commands.add_parser("watch", help="Print changed live training status until interrupted")
    watch.add_argument("--interval", type=int, default=10)
    say = commands.add_parser("say", help="Rewrite text using the running resident REST daemon")
    say.add_argument("source", nargs="?", help="Text to rewrite; quote multiple words")
    say.add_argument("--text")
    say.add_argument("--file", type=Path)
    say.add_argument("--stdin", action="store_true")
    say.add_argument("--job", help="Resume an existing native rewrite job")
    say.add_argument("--request-id", help="Stable idempotency key for submission")
    say.add_argument("--port", type=int)
    say.add_argument("--config-dir", type=Path)
    say.add_argument("--timeout", type=int, default=600)
    say.add_argument("--candidates", type=int, default=3)
    say.add_argument("--lyrics", action="store_true")
    output = say.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true")
    output.add_argument("--all", action="store_true", help="Print all structurally passing candidates")
    style_args(say)
    commands.add_parser("styles", help="List supported style dimensions")
    commands.add_parser("seed", help="Print the bundled original seed dataset as JSONL")
    commands.add_parser("regional-seed", help="Print pending regional contrast examples; review before training")
    commands.add_parser("dialects", help="Show all regional profiles, evidence counts and review status")
    commands.add_parser("lexicon-sources", help="List sources and rights status in the active lexicon pack")
    pack = commands.add_parser("lexicon-import", help="Validate and merge a locally curated JSON lexicon pack")
    pack.add_argument("input", type=Path)
    pack.add_argument("output", type=Path)
    regional = commands.add_parser("regional-plan", help="Create a balanced offline teacher input matrix")
    regional.add_argument("input", type=Path)
    regional.add_argument("output", type=Path)
    regional.add_argument("--dialect", action="append", choices=DIALECTS)
    regional.add_argument("--era", action="append", choices=ERAS)
    regional.add_argument("--level", action="append", choices=("neutral", "playful", "crude"))
    regional.add_argument("--max-rows", type=int, default=1000)
    commands.add_parser("corpus-sources", help="Print the original multi-genre source deck as JSONL")
    commands.add_parser("corpus-seed", help="Print pending contrast candidates for manual review")
    corpus = commands.add_parser("corpus-plan", help="Build a deterministic sharded, balanced corpus plan offline")
    corpus.add_argument("output_dir", type=Path)
    corpus.add_argument("--sources", type=Path)
    corpus.add_argument("--per-dialect", type=int, default=16)
    corpus.add_argument("--per-era", type=int, default=12)
    corpus.add_argument("--priority-extra", type=int, default=24)
    corpus.add_argument("--per-fusion", type=int, default=8)
    corpus.add_argument("--per-technique", type=int, default=8)
    corpus.add_argument("--seed", type=int, default=42)
    corpus.add_argument("--max-rows", type=int, default=6000)
    corpus.add_argument("--shard-size", type=int, default=500)
    corpus_teachers = commands.add_parser("corpus-teachers", help="Freeze teacher journals for all shards with a global call-count cap")
    corpus_teachers.add_argument("plan_dir", type=Path)
    corpus_teachers.add_argument("teachers", type=Path)
    corpus_teachers.add_argument("output_dir", type=Path)
    corpus_teachers.add_argument("--candidates", type=int, default=1)
    corpus_teachers.add_argument("--max-jobs", type=int, required=True)
    corpus_coverage = commands.add_parser("corpus-coverage", help="Compare planned coverage with imported and approved review groups")
    corpus_coverage.add_argument("plan_dir", type=Path)
    corpus_coverage.add_argument("journal", type=Path)
    audit = commands.add_parser("lexicon-audit", help="Report introduced lexical evidence matches and possible anachronisms")
    style_args(audit)
    input_args(audit)
    audit.add_argument("--output-file", type=Path, required=True)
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
    batch_plan = commands.add_parser("batch-plan", help="Freeze teacher requests in a resumable local journal (no inference)")
    batch_plan.add_argument("input", type=Path)
    batch_plan.add_argument("journal", type=Path)
    batch_plan.add_argument("--limit", type=int, default=100)
    batch_plan.add_argument("--candidates", type=int, default=1)
    backend_args(batch_plan)
    batch_run = commands.add_parser("batch-run", help="Submit only unattempted jobs; checkpoint each result")
    batch_run.add_argument("journal", type=Path)
    batch_run.add_argument("--max-calls", type=int, default=10)
    batch_run.add_argument("--allow-hosted", action="store_true")
    batch_run.add_argument("--download", action="store_true")
    batch_status = commands.add_parser("batch-status", help="Inspect planned, completed and uncertain jobs")
    batch_status.add_argument("journal", type=Path)
    batch_export = commands.add_parser("batch-export", help="Export completed candidates as pending JSONL")
    batch_export.add_argument("journal", type=Path)
    batch_export.add_argument("output", type=Path)
    ensemble = commands.add_parser("ensemble-plan", help="Plan identical source/style matrices across multiple teachers (offline)")
    ensemble.add_argument("input", type=Path)
    ensemble.add_argument("teachers", type=Path, help="JSON array of explicit non-secret teacher configurations")
    ensemble.add_argument("output_dir", type=Path)
    ensemble.add_argument("--candidates", type=int, default=1)
    ensemble.add_argument("--max-jobs", type=int, default=1000)
    from .review import CHECKS, RIGHTS, REASONS
    for name, description in (
        ("review-init", "Create an empty local review journal"),
        ("review-import", "Import JSONL candidates as pending (idempotent)"),
        ("review-list", "List review candidates and current revision IDs"),
        ("review-status", "Show per-dialect review and preference counts"),
        ("review-decide", "Record an explicit human review decision"),
        ("review-prefer", "Record a preference between two reviewed alternatives"),
        ("review-export", "Export SFT and DPO with one source-disjoint split"),
        ("review-gui", "Open the local blinded review workstation"),
    ):
        cmd = commands.add_parser(name, help=description)
        cmd.add_argument("journal", type=Path)
        if name == "review-import":
            cmd.add_argument("input", type=Path)
        elif name == "review-list":
            cmd.add_argument("--dialect", choices=DIALECTS)
            cmd.add_argument("--era", choices=ERAS)
            cmd.add_argument("--status", choices=("pending", "approved", "rejected"))
        elif name == "review-decide":
            cmd.add_argument("candidate")
            cmd.add_argument("--status", required=True, choices=("approved", "rejected"))
            cmd.add_argument("--reviewer", required=True)
            cmd.add_argument("--rights", required=True, choices=RIGHTS)
            cmd.add_argument("--rights-note", default="")
            cmd.add_argument("--output-file", type=Path)
            cmd.add_argument("--check", choices=CHECKS, action="append", default=[])
            cmd.add_argument("--reason", choices=REASONS, action="append", default=[])
            cmd.add_argument("--note", default="")
            cmd.add_argument("--expected-revision", type=int)
        elif name == "review-prefer":
            cmd.add_argument("chosen")
            cmd.add_argument("rejected")
            cmd.add_argument("--reviewer", required=True)
            cmd.add_argument("--reason", required=True)
            cmd.add_argument("--chosen-revision", type=int, required=True)
            cmd.add_argument("--rejected-revision", type=int, required=True)
        elif name == "review-export":
            cmd.add_argument("output_dir", type=Path)
            cmd.add_argument("--seed", type=int, default=42)
            cmd.add_argument("--eval-fraction", type=float, default=.2)
        elif name == "review-gui":
            cmd.add_argument("--seed", type=int, default=42)
    train = commands.add_parser("train", help="Local completion-only LoRA SFT (CUDA optional extra required)")
    train.add_argument("train", type=Path)
    train.add_argument("eval", type=Path)
    train.add_argument("output_dir", type=Path)
    train.add_argument("--model", default=DEFAULT_MODEL)
    train.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    train.add_argument("--revision")
    train.add_argument("--download", action="store_true")
    train.add_argument("--qlora", action=argparse.BooleanOptionalAction, default=True)
    train.add_argument("--max-length", type=int, default=1024)
    train.add_argument("--epochs", type=float, default=2)
    train.add_argument("--rank", type=int, default=16)
    train.add_argument("--seed", type=int, default=42)
    train.add_argument("--max-steps", type=int, default=-1)
    train.add_argument("--gradient-accumulation", type=int, default=16)
    train.add_argument("--learning-rate", type=float, default=1e-4)
    train.add_argument("--parent-run", type=Path)
    train.add_argument("--parent-export", type=Path)
    train.add_argument("--parent-report-sha256")
    train.add_argument("--replay-examples", type=int, default=64)
    commands.add_parser("models", help="List model candidates and architecture support (not qualification)")
    commands.add_parser("hardware-probe", help="Report local CUDA, runtime dependencies and physical GPU memory")
    dpo = commands.add_parser("train-dpo", help="Preference-train a completed SFT adapter using a joint reviewed export")
    dpo.add_argument("dataset_dir", type=Path)
    dpo.add_argument("sft_run", type=Path)
    dpo.add_argument("output_dir", type=Path)
    dpo.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    dpo.add_argument("--max-length", type=int, default=1024)
    dpo.add_argument("--epochs", type=int, default=1)
    dpo.add_argument("--beta", type=float, default=.1)
    dpo.add_argument("--learning-rate", type=float, default=5e-6)
    dpo.add_argument("--gradient-accumulation", type=int, default=8)
    dpo.add_argument("--max-steps", type=int, default=-1)
    dpo.add_argument("--seed", type=int, default=42)
    dpo.add_argument("--parent-report-sha256")
    bench = commands.add_parser("benchmark-plan", help="Write an original evaluation-only fixture spanning all dialects and eras")
    bench.add_argument("output", type=Path)
    bench.add_argument("--dialect", choices=DIALECTS, action="append")
    bench.add_argument("--era", choices=ERAS, action="append")
    bench_run = commands.add_parser("benchmark-run", help="Run a pinned local model on a fixed comparison fixture")
    bench_run.add_argument("fixture", type=Path)
    bench_run.add_argument("output", type=Path)
    bench_run.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    bench_run.add_argument("--model", required=True)
    bench_run.add_argument("--revision", required=True)
    bench_run.add_argument("--adapter-run", type=Path)
    bench_run.add_argument("--training-export", type=Path)
    bench_run.add_argument("--quantize", action="store_true")
    bench_run.add_argument("--download", action="store_true")
    bench_run.add_argument("--max-tokens", type=int, default=256)
    bench_run.add_argument("--seed", type=int, default=42)
    bench_run.add_argument("--greedy", action="store_true")
    bench_run.add_argument("--max-input-tokens", type=int, default=1024)
    bench_run.add_argument("--encoder-prompt-profile", choices=("legacy-v1", "natural-v1"), default="legacy-v1")
    experiment = commands.add_parser("prompt-experiment", help="Compare legacy and natural encoder prompts on development-only cases")
    experiment.add_argument("output_dir", type=Path)
    experiment.add_argument("--training-export", type=Path, required=True)
    experiment.add_argument("--model", required=True)
    experiment.add_argument("--revision", required=True)
    experiment.add_argument("--device", choices=("cpu","cuda"), default="cuda")
    experiment.add_argument("--max-tokens", type=int, default=256)
    experiment.add_argument("--max-input-tokens", type=int, default=1024)
    experiment.add_argument("--seed", type=int, default=42)
    experiment.add_argument("--sampled", action="store_true")
    experiment.add_argument("--stage-timeout", type=int, default=3600)
    bench_compare = commands.add_parser("benchmark-compare", help="Compare reports and produce a blinded review file")
    bench_compare.add_argument("output_dir", type=Path)
    bench_compare.add_argument("reports", nargs="+", type=Path)
    export = commands.add_parser("export-adapter", help="Export a pinned local LoRA adapter or explicitly merge unquantized weights on CPU")
    export.add_argument("run_dir", type=Path)
    export.add_argument("output_dir", type=Path)
    export.add_argument("--merge", action="store_true")
    export.add_argument("--dtype", choices=("float32", "float16"), default="float32")
    qualify = commands.add_parser("qualify", help="Run isolated device baseline, SFT and adapter reload qualification")
    qualify.add_argument("output_dir", type=Path)
    qualify.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    qualify.add_argument("--model", default=DEFAULT_MODEL)
    qualify.add_argument("--revision", required=True, help="Exact model commit SHA (or 'local' for a local model directory)")
    qualify.add_argument("--download", action="store_true")
    qualify.add_argument("--qlora", action=argparse.BooleanOptionalAction, default=True)
    qualify.add_argument("--max-length", type=int, default=1024)
    replay = commands.add_parser("diagnostic-replay", help="Read-only diagnostic matrix and independent holdout for a preserved qualification run")
    replay.add_argument("original", type=Path)
    replay.add_argument("output_dir", type=Path)
    replay.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    replay.add_argument("--seed", type=int, default=42)
    replay.add_argument("--max-input-tokens", type=int)
    replay.add_argument("--holdout-tokens", type=int, default=512)
    replay.add_argument("--holdout-greedy", action="store_true")
    replay.add_argument("--stage-timeout", type=int, default=3600)
    replay.add_argument("--smoke-only", action="store_true")
    radio_discover = commands.add_parser("radio-discover", help="Find live station candidates in the open Radio Browser database")
    radio_discover.add_argument("--name")
    radio_discover.add_argument("--tag")
    radio_discover.add_argument("--country", choices=("GB","IE"), default="GB")
    radio_discover.add_argument("--dialect")
    radio_discover.add_argument("--limit", type=int, default=100)
    radio_discover.add_argument("--confirmed-studios", action="store_true")
    radio_sources = commands.add_parser("radio-sources", help="List publisher-backed radio source leads")
    radio_sources.add_argument("--dialect")
    radio_sources.add_argument("--confirmed-studios", action="store_true")
    radio = commands.add_parser("radio-capture", help="Capture one permitted short local live radio sample")
    radio.add_argument("source_id")
    radio.add_argument("stream_url")
    radio.add_argument("output_dir", type=Path)
    radio.add_argument("--seconds", type=int, default=60)
    radio.add_argument("--permission-evidence", required=True)
    radio.add_argument("--programme")
    bootstrap = commands.add_parser("radio-bootstrap", help="Collect bounded authorised local programme samples for initial review")
    bootstrap.add_argument("plan", type=Path)
    bootstrap.add_argument("output_dir", type=Path)
    bootstrap.add_argument("--speech-config", type=Path)
    bootstrap.add_argument("--device", choices=("cpu","cuda"), default="cpu")
    speech_score = commands.add_parser("radio-speech-score", help="Score clean speech without a trained accent classifier")
    speech_score.add_argument("config", type=Path)
    speech_score.add_argument("wav", type=Path)
    speech_score.add_argument("--device", choices=("cpu","cuda"), default="cpu")
    schedule_init = commands.add_parser("radio-schedule-init", help="Freeze reviewed programme plans into a local schedule inventory")
    schedule_init.add_argument("inventory", type=Path)
    schedule_init.add_argument("speech_config", type=Path)
    schedule_init.add_argument("plans", nargs="+", type=Path)
    schedule_init.add_argument("--device", choices=("cpu","cuda"), default="cpu")
    schedule_init.add_argument("--daily-limit", type=int, default=24)
    schedule = commands.add_parser("radio-schedule", help="Run persistent local programme sampling")
    schedule.add_argument("inventory", type=Path)
    schedule.add_argument("state", type=Path)
    schedule.add_argument("--once", action="store_true")
    radio_status = commands.add_parser("radio-schedule-status", help="Inspect persistent radio sampling counters")
    radio_status.add_argument("state", type=Path)
    radio_recover = commands.add_parser("radio-schedule-recover", help="Mark interrupted capture attempts without replay")
    radio_recover.add_argument("state", type=Path)
    radio_recover.add_argument("--confirm-stopped", action="store_true")
    radio_asr = commands.add_parser("radio-transcribe", help="Transcribe permissioned retained radio clips through StemLab")
    radio_asr.add_argument("root", type=Path)
    radio_asr.add_argument("plan", type=Path)
    radio_asr.add_argument("output_dir", type=Path)
    radio_asr.add_argument("--limit", type=int, default=20)
    radio_builder = commands.add_parser("radio-transcription-plan-build", help="Stage immutable ASR plans from explicitly permissioned captures")
    radio_builder.add_argument("root", type=Path)
    radio_builder.add_argument("permissions", type=Path)
    radio_builder.add_argument("output_dir", type=Path)
    radio_builder.add_argument("--heldout-plan", type=Path, action="append", required=True)
    radio_builder.add_argument("--prior-plan", type=Path, action="append", default=[])
    radio_builder.add_argument("--limit", type=int, default=100)
    radio_eval = commands.add_parser("radio-transcript-evaluate", help="Score held-out human references against existing local ASR receipts")
    radio_eval.add_argument("root", type=Path)
    radio_eval.add_argument("plan", type=Path)
    radio_eval.add_argument("receipts", type=Path)
    radio_eval.add_argument("references", type=Path)
    radio_eval.add_argument("output", type=Path)
    radio_eval.add_argument("--max-wer", type=float, required=True)
    for command, help_text in (
            ("radio-transcript-review-init", "Prepare a private human transcript review manifest"),
            ("radio-transcript-review-refresh", "Discover new receipts while preserving previous human decisions"),
            ("radio-transcript-review-import", "Import reviewed attributed transcripts into the pending local registry")):
        transcript_review = commands.add_parser(command, help=help_text)
        transcript_review.add_argument("root", type=Path)
        transcript_review.add_argument("plan", type=Path)
        transcript_review.add_argument("receipts", type=Path)
        if command.endswith("-init"):
            transcript_review.add_argument("output", type=Path)
        elif command.endswith("-refresh"):
            transcript_review.add_argument("review", type=Path)
            transcript_review.add_argument("output", type=Path)
        else:
            transcript_review.add_argument("review", type=Path)
            transcript_review.add_argument("registry", type=Path)
        transcript_review.add_argument("--heldout-plan", type=Path, action="append", required=True)
    radio_review = commands.add_parser("radio-review-init", help="Create pending local accent review file from captured radio clips")
    radio_review.add_argument("root", type=Path)
    radio_review.add_argument("output", type=Path)
    radio_export = commands.add_parser("radio-review-export", help="Export explicitly approved radio intervals to an acoustic preparation manifest")
    radio_export.add_argument("root", type=Path)
    radio_export.add_argument("review", type=Path)
    radio_export.add_argument("output", type=Path)
    monitor = commands.add_parser("radio-monitor", help="Continuously listen to a documented local station and retain scorer-selected clips")
    monitor.add_argument("source_id")
    monitor.add_argument("stream_url")
    monitor.add_argument("output_dir", type=Path)
    monitor.add_argument("--dialect", required=True)
    scoring = monitor.add_mutually_exclusive_group(required=True)
    scoring.add_argument("--scorer", type=Path)
    scoring.add_argument("--acoustic-config", type=Path)
    monitor.add_argument("--qualification", type=Path)
    monitor.add_argument("--device", choices=("cpu","cuda"), default="cpu")
    cv_accent = commands.add_parser("accent-corpus-cv", help="Audit local British Common Voice metadata and emit pending accent review leads")
    cv_accent.add_argument("root", type=Path)
    cv_accent.add_argument("output_dir", type=Path)
    cv_accent.add_argument("--per-speaker", type=int, default=8)
    cv_accent.add_argument("--acknowledge-terms", action="store_true")
    cv_accent.add_argument("--include-ambiguous", action="store_true", help="Export conflicting self-reports as separate pending review leads")
    accent_prepare = commands.add_parser("accent-prepare", help="Prepare reviewed source intervals as trainer-ready local WAV files")
    accent_prepare.add_argument("manifest", type=Path)
    accent_prepare.add_argument("output_dir", type=Path)
    accent_plan = commands.add_parser("accent-plan", help="Audit reviewed regional audio and train/dev group coverage")
    accent_plan.add_argument("manifest", type=Path)
    accent_train = commands.add_parser("accent-train", help="Train an offline frozen-backbone WavLM regional classifier")
    accent_train.add_argument("manifest", type=Path)
    accent_train.add_argument("base", type=Path)
    accent_train.add_argument("output_dir", type=Path)
    accent_train.add_argument("--base-id", required=True)
    accent_train.add_argument("--revision", required=True)
    accent_train.add_argument("--device", choices=("cpu","cuda"), default="cpu")
    accent_train.add_argument("--epochs", type=int, default=10)
    accent_train.add_argument("--learning-rate", type=float, default=.001)
    accent_train.add_argument("--seed", type=int, default=42)
    acoustic = commands.add_parser("radio-acoustic-score", help="Score local WAV using explicitly provisioned acoustic models")
    acoustic.add_argument("config", type=Path)
    acoustic.add_argument("wav", type=Path)
    acoustic.add_argument("--dialect", required=True)
    acoustic.add_argument("--device", choices=("cpu","cuda"), default="cpu")
    radio_qual = commands.add_parser("radio-acoustic-qualify", help="Qualify acoustic scoring on reviewed independent radio windows")
    radio_qual.add_argument("config", type=Path)
    radio_qual.add_argument("manifest", type=Path)
    radio_qual.add_argument("output", type=Path)
    radio_qual.add_argument("--dialect", required=True)
    radio_qual.add_argument("--device", choices=("cpu","cuda"), default="cpu")
    radio_qual.add_argument("--speech-threshold", type=float, default=.9)
    radio_qual.add_argument("--accent-threshold", type=float, default=.85)
    monitor.add_argument("--permission-evidence", required=True)
    monitor.add_argument("--local-production-evidence", required=True)
    monitor.add_argument("--seconds", type=int, default=30)
    monitor.add_argument("--speech-threshold", type=float, default=.9)
    monitor.add_argument("--accent-threshold", type=float, default=.85)
    monitor.add_argument("--max-clips", type=int, default=100)
    contrast = commands.add_parser("corpus-contrast", help="Compare Scots research evidence with deduplicated OpenSLR read scripts")
    contrast.add_argument("target", type=Path)
    contrast.add_argument("reference", type=Path)
    contrast.add_argument("output_dir", type=Path)
    contrast.add_argument("--reference-kind", choices=("scripted","spontaneous"), default="scripted")
    contrast.add_argument("--min-speakers", type=int, default=2)
    contrast.add_argument("--min-clips", type=int, default=3)
    contrast.add_argument("--max-leads", type=int, default=200)
    discovery = commands.add_parser("corpus-analyse", help="Discover recurrent expressions and grammar leads in local Scots evidence")
    discovery.add_argument("evidence", type=Path)
    discovery.add_argument("output_dir", type=Path)
    discovery.add_argument("--min-speakers", type=int, default=2)
    discovery.add_argument("--min-clips", type=int, default=3)
    discovery.add_argument("--max-leads", type=int, default=200)
    english = commands.add_parser("corpus-import-english", help="Index local spontaneous English train-split reference transcripts")
    english.add_argument("index", type=Path)
    english.add_argument("output_dir", type=Path)
    english.add_argument("--acknowledge-license", action="store_true")
    scots = commands.add_parser("corpus-import-scots", help="Index local Common Voice spontaneous Scots train-split transcripts")
    scots.add_argument("index", type=Path)
    scots.add_argument("output_dir", type=Path)
    scots.add_argument("--acknowledge-license", action="store_true")
    decte_queue = commands.add_parser("decte-queue-build", help="Build a host-pinned multi-recording DECTE review queue from task configs")
    decte_queue.add_argument("task_config_directory", type=Path, help="Directory containing validated *.task.json host configurations")
    decte_queue.add_argument("output", type=Path, help="New queue manifest path, outside the task and private review directories")
    corpus = commands.add_parser("corpus-import-slr83", help="Import the local OpenSLR 83 master transcript index as research evidence")
    corpus.add_argument("index", type=Path)
    corpus.add_argument("output", type=Path)
    corpus.add_argument("--acknowledge-license", action="store_true")
    seed_train = commands.add_parser("seed-train", help="Train the experimental tiny CPU model")
    seed_train.add_argument("output_dir", type=Path)
    seed_train.add_argument("--steps", type=int, default=120)
    seed_train.add_argument("--seed", type=int, default=42)
    seed_train.add_argument("--threads", type=int, default=2)
    seed_reload = commands.add_parser("seed-reload", help="Independently reload the experimental model")
    seed_reload.add_argument("run_dir", type=Path)
    commands.add_parser("desktop", help="Open the local creative workbench")
    for name, description in (("rewrite-batch", "Transform JSONL source rows using one local model"),
                              ("serve", "Run the full authenticated REST daemon in the foreground"),
                              ("daemon-start", "Start a detached user-mode REST daemon")):
        command = commands.add_parser(name, help=description)
        command.add_argument("--model", default=DEFAULT_MODEL)
        command.add_argument("--revision")
        command.add_argument("--adapter")
        command.add_argument("--download", action="store_true")
        command.add_argument("--quantize", action="store_true")
        command.add_argument("--max-tokens", type=int, default=1024)
        command.add_argument("--seed", type=int, default=42)
        command.add_argument("--pronunciations", type=Path)
        command.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
        if name == "rewrite-batch":
            command.add_argument("input", type=Path)
            command.add_argument("output", type=Path)
            command.add_argument("--max-jobs", type=int, default=100)
        else:
            command.add_argument("--port", type=int, default=8765)
            command.add_argument("--workspace", type=Path)
            command.add_argument("--lan-address", help="Optional literal RFC1918 IPv4 address assigned to this host")
            command.add_argument("--lan-subnet", help="Allowed private peer CIDR; default address /24")
            command.add_argument("--allow-hosted", action="store_true", help="Allow explicitly authorised hosted jobs")
            command.add_argument("--allow-downloads", action="store_true", help="Allow explicitly authorised weight downloads")
            if name == "daemon-start":
                command.add_argument("--startup-timeout", type=int, default=60,
                                     help="Authenticated readiness timeout in seconds (1–300)")
    for name in ("daemon-status", "daemon-stop"):
        command = commands.add_parser(name, help="Inspect or gracefully stop the authenticated daemon")
        command.add_argument("--port", type=int, default=8765)
    prosody = commands.add_parser("prosody", help="Compare lyric layout, estimated syllables and annotated rhyme/stress")
    input_args(prosody)
    prosody.add_argument("--output-file", type=Path, required=True)
    prosody.add_argument("--pronunciations", type=Path)
    return p


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = build_parser()
    args = p.parse_args(argv)
    try:
        if args.command == "training":
            from .training_cli import run
            return run(args)
        elif args.command == "say":
            from .say import run
            return run(args, get_style(args))
        elif args.command == "styles":
            emit({"eras": ERAS, "dialects": DIALECTS, "registers": REGISTERS, "authenticity": AUTHENTICITY, "controls": TECHNIQUES, "defaults": Style().to_dict()})
        elif args.command in {"seed", "regional-seed"}:
            filename = "seed.jsonl" if args.command == "seed" else "regional-seeds.jsonl"
            print(files("gobshite.data").joinpath(filename).read_text(encoding="utf-8"), end="")
        elif args.command in {"corpus-sources", "corpus-seed"}:
            filename = "corpus-sources.jsonl" if args.command == "corpus-sources" else "corpus-contrasts.jsonl"
            print(files("gobshite.data").joinpath(filename).read_text(encoding="utf-8"), end="")
        elif args.command == "decte-queue-build":
            from .panel_decte import build_queue
            emit(build_queue(args.task_config_directory, args.output))
        elif args.command == "corpus-plan":
            from .corpus import bundled, write_plan
            emit(write_plan(args.output_dir, read_jsonl(args.sources) if args.sources else bundled('corpus-sources.jsonl'),
                            per_dialect=args.per_dialect, per_era=args.per_era, priority_extra=args.priority_extra,
                            per_fusion=args.per_fusion, per_technique=args.per_technique, seed=args.seed,
                            max_rows=args.max_rows, shard_size=args.shard_size))
        elif args.command == "corpus-teachers":
            from .corpus import teacher_journals
            emit(teacher_journals(args.plan_dir, json.loads(args.teachers.read_text(encoding="utf-8-sig")),
                                  args.output_dir, candidates=args.candidates, max_jobs=args.max_jobs))
        elif args.command == "corpus-coverage":
            from .corpus import review_coverage
            emit(review_coverage(args.plan_dir, args.journal))
        elif args.command == "dialects":
            from .regions import coverage
            emit(coverage())
        elif args.command == "lexicon-sources":
            from .lexicon import load_pack
            emit(load_pack()["sources"])
        elif args.command == "lexicon-import":
            from .lexicon import load_pack, merge_packs
            import os, tempfile
            merged = merge_packs(load_pack(), json.loads(args.input.read_text(encoding="utf-8-sig")))
            args.output.parent.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(prefix=".lexicon-", suffix=".tmp", dir=args.output.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                    json.dump(merged, stream, ensure_ascii=False, indent=2)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.link(name, args.output)  # Atomic no-clobber publication.
            finally:
                Path(name).unlink(missing_ok=True)
            emit({"entries": len(merged["entries"]), "sources": len(merged["sources"])})
        elif args.command == "lexicon-audit":
            from .lexicon import audit
            emit({"findings": audit(get_text(args), args.output_file.read_text(encoding="utf-8-sig"), get_style(args)),
                  "limitations": "Known introduced headwords only; senses, dialect grammar and overall historical authenticity require review."})
        elif args.command == "regional-plan":
            from .regional_plan import plan
            rows = plan(read_jsonl(args.input), dialects=args.dialect, eras=args.era, levels=args.level, max_rows=args.max_rows)
            write_jsonl(args.output, rows)
            emit({"rows": len(rows), "dialects": len({r["style"]["dialect"] for r in rows}), "source_groups": len({r["source_id"] for r in rows})})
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
        elif args.command.startswith("batch-"):
            from . import batch
            if args.command == "batch-plan":
                if not 1 <= args.limit <= 1000 or args.max_tokens <= 0:
                    raise ValueError("Invalid batch limits")
                if args.backend == "flowproviders" and (not args.provider or not args.model):
                    raise ValueError("Explicit hosted provider and model required")
                if args.backend == "flowproviders" and (args.adapter or args.revision or args.quantize):
                    raise ValueError("Local adapter, revision and quantization flags do not apply to hosted models")
                config = {name: getattr(args, name) for name in ("backend", "provider", "model", "protocol", "adapter", "revision", "quantize", "seed", "max_tokens")}
                config["model"] = config["model"] or DEFAULT_MODEL
                rows = read_jsonl(args.input)
                if len(rows) > args.limit and any("plan" in r for r in rows):
                    raise ValueError("Balanced plan exceeds --limit; increase limit or split explicitly")
                emit(batch.plan(args.journal, rows[:args.limit], config, candidates=args.candidates))
            elif args.command == "batch-status":
                emit(batch.status(args.journal))
            elif args.command == "batch-export":
                emit({"exported": batch.export(args.journal, args.output)})
            else:
                config = batch.teacher_config(args.journal)
                if not 1 <= args.max_calls <= 1000:
                    raise ValueError("max-calls must be 1–1000")
                if not batch.status(args.journal)["planned"]:
                    result = batch.status(args.journal)
                    emit(result)
                    return 2 if result["failed"] or result["inflight"] else 0
                backend = get_backend(argparse.Namespace(**config, allow_hosted=args.allow_hosted, download=args.download))
                result = batch.run(args.journal, backend, max_calls=args.max_calls)
                emit(result)
                return 1 if result["stopped_on_error"] else (2 if result["failed"] or result["inflight"] else 0)
        elif args.command == "ensemble-plan":
            from .ensemble import plan
            emit(plan(read_jsonl(args.input), json.loads(args.teachers.read_text(encoding="utf-8-sig")),
                      args.output_dir, candidates=args.candidates, max_jobs=args.max_jobs))
        elif args.command.startswith("review-"):
            from . import review
            if args.command == "review-init":
                review.init(args.journal)
                emit({"journal": str(args.journal), "created": True})
            elif args.command == "review-import":
                emit(review.import_rows(args.journal, read_jsonl(args.input)))
            elif args.command == "review-list":
                emit(review.entries(args.journal, dialect=args.dialect, era=args.era, status=args.status))
            elif args.command == "review-status":
                emit(review.summary(args.journal))
            elif args.command == "review-decide":
                emit(review.decide(args.journal, args.candidate, status=args.status, reviewer=args.reviewer,
                                   rights=args.rights, rights_note=args.rights_note,
                                   output=args.output_file.read_text(encoding="utf-8-sig") if args.output_file else None,
                                   checks=args.check, reasons=args.reason, note=args.note,
                                   expected_revision=args.expected_revision))
            elif args.command == "review-prefer":
                emit(review.prefer(args.journal, args.chosen, args.rejected, reviewer=args.reviewer,
                                   reason=args.reason, chosen_revision=args.chosen_revision,
                                   rejected_revision=args.rejected_revision))
            elif args.command == "review-export":
                emit(review.export(args.journal, args.output_dir, seed=args.seed, eval_fraction=args.eval_fraction))
            else:
                from .review_gui import run_gui
                run_gui(args.journal, seed=args.seed)
        elif args.command == "desktop":
            from .desktop import run_gui
            run_gui()
        elif args.command == "daemon-start":
            from .daemon_control import start
            emit(start(args))
        elif args.command in {"daemon-status", "daemon-stop"}:
            from .client import DaemonClient
            client = DaemonClient(port=args.port)
            emit(client.health() if args.command == "daemon-status" else client.shutdown())
        elif args.command in {"rewrite-batch", "serve"}:
            from .workbench import ModelSettings, Session, batch_file
            from .prosody import load_pronunciations
            settings = ModelSettings(model=args.model, revision=args.revision, adapter=args.adapter,
                                     download=args.download, quantize=args.quantize, max_tokens=args.max_tokens, seed=args.seed, device=args.device)
            session = Session(dictionary=load_pronunciations(args.pronunciations))
            if args.command == "serve":
                from .daemon import serve
                serve(settings, workspace=args.workspace, port=args.port, session=session,
                      allow_hosted=args.allow_hosted, allow_download=args.allow_downloads or args.download,
                      lan_address=args.lan_address, lan_subnet=args.lan_subnet)
            else:
                emit(batch_file(args.input, args.output, settings, session, max_jobs=args.max_jobs))
        elif args.command == "prosody":
            from .prosody import compare, load_pronunciations
            emit(compare(get_text(args), args.output_file.read_text(encoding="utf-8-sig"), load_pronunciations(args.pronunciations)))
        elif args.command == "models":
            from .models import MODELS
            emit(MODELS)
        elif args.command == "hardware-probe":
            from .qualify import environment
            emit(environment())
        elif args.command == "train-dpo":
            from .dpo import train_dpo
            emit(train_dpo(args.dataset_dir, args.sft_run, args.output_dir, max_length=args.max_length,
                           epochs=args.epochs, beta=args.beta, learning_rate=args.learning_rate,
                           gradient_accumulation=args.gradient_accumulation, seed=args.seed, max_steps=args.max_steps, device=args.device, parent_report_sha256=args.parent_report_sha256))
        elif args.command == "benchmark-plan":
            from .benchmark import cases
            rows = [row for row in cases() if (not args.dialect or row['style']['dialect'] in args.dialect or row['style']['fusion_dialect'] in args.dialect)
                    and (not args.era or row['style']['era'] in args.era)]
            if not rows:
                raise ValueError("No benchmark cases match filters")
            write_jsonl(args.output, rows)
            emit({"cases": len(rows), "source_groups": len({r['source_id'] for r in rows}), "evaluation_only": True})
        elif args.command == "benchmark-run":
            from .benchmark import run
            emit(run(args.fixture, args.output, model=args.model, revision=args.revision, adapter_run=args.adapter_run,
                     dataset_dir=args.training_export, download=args.download, quantize=args.quantize,
                     max_tokens=args.max_tokens, seed=args.seed, device=args.device,
                     greedy=args.greedy, max_input_tokens=args.max_input_tokens,
                     encoder_prompt_profile=args.encoder_prompt_profile))
        elif args.command == "prompt-experiment":
            from .prompt_experiment import experiment
            return experiment(args.output_dir, args.training_export, model=args.model, revision=args.revision,
                              device=args.device, max_tokens=args.max_tokens, max_input_tokens=args.max_input_tokens,
                              seed=args.seed, sampled=args.sampled, timeout=args.stage_timeout)
        elif args.command == "benchmark-compare":
            from .benchmark import compare
            from .qualify import save_json
            comparison = compare(args.reports)
            args.output_dir.mkdir(parents=True, exist_ok=False)
            save_json(args.output_dir / 'blinded.json', {'fixture_sha256': comparison['fixture_sha256'], 'cases': comparison.pop('blinded_cases')})
            save_json(args.output_dir / 'unblind.json', comparison)
            emit({"cases": len(comparison['unblinding_key']), "models": len(comparison['models']), "quality_certified": False})
        elif args.command == "export-adapter":
            from .export import export_adapter
            emit(export_adapter(args.run_dir, args.output_dir, merge=args.merge, dtype=args.dtype))
        elif args.command == "qualify":
            from .qualify import qualify
            return qualify(args.output_dir, model=args.model, revision=args.revision, download=args.download,
                           qlora=args.qlora, max_length=args.max_length, device=args.device)
        elif args.command == "diagnostic-replay":
            from .diagnostic_replay import replay
            return replay(args.original, args.output_dir, device=args.device, seed=args.seed,
                          max_input_tokens=args.max_input_tokens, holdout_tokens=args.holdout_tokens,
                          holdout_greedy=args.holdout_greedy, stage_timeout=args.stage_timeout,
                          smoke_only=args.smoke_only)
        elif args.command == "radio-discover":
            from .radio_browser import discover
            emit(discover(name=args.name,tag=args.tag,country=args.country,dialect=args.dialect,limit=args.limit,confirmed_studios=args.confirmed_studios))
        elif args.command == "radio-sources":
            from .radio_capture import stations
            emit(stations(args.dialect,confirmed_studios=args.confirmed_studios))
        elif args.command == "accent-corpus-cv":
            from .accent_corpus import scan
            emit(scan(args.root,args.output_dir,per_speaker=args.per_speaker,acknowledge_terms=args.acknowledge_terms,include_ambiguous=args.include_ambiguous))
        elif args.command == "accent-prepare":
            from .accent_prepare import prepare as prepare_accent
            emit(prepare_accent(args.manifest,args.output_dir))
        elif args.command == "accent-plan":
            from .accent_training import plan
            emit(plan(args.manifest))
        elif args.command == "accent-train":
            from .accent_training import train
            emit(train(args.manifest,args.base,args.output_dir,base_id=args.base_id,
                       revision=args.revision,device=args.device,epochs=args.epochs,
                       learning_rate=args.learning_rate,seed=args.seed))
        elif args.command == "radio-acoustic-score":
            from .radio_acoustic import AcousticScorer
            emit(AcousticScorer(args.config,device=args.device).score(args.wav,args.dialect))
        elif args.command == "radio-acoustic-qualify":
            from .radio_qualification import qualify
            result=qualify(args.config,args.manifest,args.output,dialect=args.dialect,device=args.device,
                           speech_threshold=args.speech_threshold,accent_threshold=args.accent_threshold)
            emit(result)
            return 0 if result['metrics']['passes'] else 2
        elif args.command == "radio-bootstrap":
            from .radio_bootstrap import bootstrap
            gate=None
            if args.speech_config is not None:
                from .radio_speech import SpeechGate
                gate=SpeechGate(args.speech_config,device=args.device)
            emit(bootstrap(args.plan,args.output_dir,speech_gate=gate))
        elif args.command == "radio-speech-score":
            from .radio_speech import SpeechGate
            emit(SpeechGate(args.config,device=args.device).score(args.wav))
        elif args.command == "radio-schedule-init":
            from .radio_schedule import create
            emit(create(args.inventory,args.speech_config,args.plans,device=args.device,daily_limit=args.daily_limit))
        elif args.command == "radio-schedule":
            from .radio_schedule import run
            emit(run(args.inventory,args.state,once=args.once))
        elif args.command == "radio-schedule-status":
            from .radio_schedule import status
            emit(status(args.state))
        elif args.command == "radio-schedule-recover":
            from .radio_schedule import recover
            emit(recover(args.state,confirm_stopped=args.confirm_stopped))
        elif args.command == "radio-transcribe":
            from .radio_transcription import transcribe
            emit(transcribe(args.root,args.plan,args.output_dir,limit=args.limit))
        elif args.command == "radio-transcription-plan-build":
            from .radio_plan_builder import build as build_radio_asr_plan
            from .radio_transcript_review import cli_progress
            with cli_progress() as progress:
                emit(build_radio_asr_plan(args.root,args.permissions,args.output_dir,
                    heldout=args.heldout_plan,prior=args.prior_plan,limit=args.limit,progress=progress))
        elif args.command == "radio-transcript-evaluate":
            from .radio_transcript_eval import evaluate
            import time
            started = time.monotonic()
            def progress(phase):
                print(f"gobshite: {phase} ({time.monotonic()-started:.1f}s elapsed)", file=sys.stderr, flush=True)
            result = evaluate(args.root,args.plan,args.receipts,args.references,args.output,
                              max_wer=args.max_wer,progress=progress)
            emit(result)
            return 0 if result['passes'] else 2
        elif args.command in {"radio-transcript-review-init", "radio-transcript-review-refresh", "radio-transcript-review-import"}:
            from .radio_transcript_review import cli_progress, init_review, refresh_review, import_review
            with cli_progress() as progress:
                if args.command.endswith("-init"):
                    result = init_review(args.root,args.plan,args.receipts,args.output,
                                         heldout=args.heldout_plan,progress=progress)
                elif args.command.endswith("-refresh"):
                    result = refresh_review(args.root,args.plan,args.receipts,args.review,args.output,
                                            heldout=args.heldout_plan,progress=progress)
                else:
                    result = import_review(args.root,args.plan,args.receipts,args.review,args.registry,
                                           heldout=args.heldout_plan,progress=progress)
            emit(result)
        elif args.command == "radio-review-init":
            from .radio_review import init
            emit(init(args.root,args.output))
        elif args.command == "radio-review-export":
            from .radio_review import export
            emit(export(args.root,args.review,args.output))
        elif args.command == "radio-monitor":
            from .radio_monitor import monitor
            result = monitor(args.source_id,args.stream_url,args.output_dir,dialect=args.dialect,scorer=args.scorer,
                             permission_evidence=args.permission_evidence,local_production_evidence=args.local_production_evidence,
                             seconds=args.seconds,speech_threshold=args.speech_threshold,
                             accent_threshold=args.accent_threshold,max_clips=args.max_clips,
                             acoustic_config=args.acoustic_config,qualification=args.qualification,device=args.device)
            emit(result)
            return 2 if result['scorer_failures'] else 0
        elif args.command == "radio-capture":
            from .radio_capture import capture
            emit(capture(args.source_id,args.stream_url,args.output_dir,seconds=args.seconds,
                         permission_evidence=args.permission_evidence,programme=args.programme))
        elif args.command == "corpus-contrast":
            from .corpus_contrast import compare
            emit(compare(args.target,args.reference,args.output_dir,min_speakers=args.min_speakers,
                         min_clips=args.min_clips,max_leads=args.max_leads,reference_kind=args.reference_kind))
        elif args.command == "corpus-analyse":
            from .corpus_discovery import analyse
            emit(analyse(args.evidence,args.output_dir,min_speakers=args.min_speakers,
                         min_clips=args.min_clips,max_leads=args.max_leads))
        elif args.command == "corpus-import-english":
            from .spontaneous_corpus import import_english
            emit(import_english(args.index,args.output_dir,acknowledge_license=args.acknowledge_license))
        elif args.command == "corpus-import-scots":
            from .spontaneous_corpus import import_scots
            emit(import_scots(args.index,args.output_dir,acknowledge_license=args.acknowledge_license))
        elif args.command == "corpus-import-slr83":
            from .corpus_index import import_slr83
            emit(import_slr83(args.index,args.output,acknowledge_license=args.acknowledge_license))
        elif args.command == "seed-train":
            from .seed_experiment import run
            run(args.output_dir, steps=args.steps, seed=args.seed, threads=args.threads)
        elif args.command == "seed-reload":
            from .seed_experiment import reload
            emit(reload(args.run_dir))
        elif args.command == "train":
            if args.max_length <= 0 or args.rank <= 0 or args.epochs <= 0 or args.max_steps == 0 or args.max_steps < -1 or args.gradient_accumulation <= 0:
                raise ValueError("Invalid training configuration")
            from .train import train_sft
            train_sft(args.train, args.eval, args.output_dir, model=args.model, revision=args.revision,
                      download=args.download, qlora=args.qlora, max_length=args.max_length, epochs=args.epochs,
                      rank=args.rank, seed=args.seed, max_steps=args.max_steps, gradient_accumulation=args.gradient_accumulation, device=args.device, learning_rate=args.learning_rate,
                      parent_run=args.parent_run, parent_export=args.parent_export,
                      parent_report_sha256=args.parent_report_sha256, replay_examples=args.replay_examples)
        return 0
    except KeyboardInterrupt:
        print("gobshite: interrupted; existing batch claims are not retried automatically", file=sys.stderr)
        return 130
    except (ValueError, OSError, RuntimeError, ImportError, KeyError, TypeError, sqlite3.Error) as exc:
        # Do not expose potentially sensitive provider exceptions or raw data by default.
        if (args.command == "batch-run" or (args.command in {"rewrite", "generate"} and getattr(args, "backend", None) == "flowproviders")) and not isinstance(exc, (PermissionError, FileExistsError, ImportError)):
            print(f"gobshite: hosted operation failed ({type(exc).__name__}); inspect provider locally", file=sys.stderr)
        else:
            print(f"gobshite: {exc}", file=sys.stderr)
        return 1
