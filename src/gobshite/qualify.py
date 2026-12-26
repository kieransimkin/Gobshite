"""Explicit GPU qualification, with separate processes for each VRAM lifecycle."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import os
import platform
import re
import subprocess
import sys
import time
from importlib.resources import files
from pathlib import Path

from .dataset import prepare, write_jsonl
from .engine import rewrite
from .style import Style

PACKAGES = ("torch", "transformers", "peft", "accelerate", "bitsandbytes", "safetensors", "huggingface-hub", "FlowProviders")
CASES = (
    ("The update has not fixed the problem. The service is still offline.", Style(era="contemporary", dialect="scouse")),
    ("The update has not fixed the problem. The service is still offline.", Style(era="shakespearean", year=1600, register="theatrical")),
    ("The backup contains 12 files. Do not delete the original.", Style(era="contemporary", dialect="scouse", protected_terms=("12 files",))),
)


def environment() -> dict:
    versions = {}
    for name in PACKAGES:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    report = {"python": platform.python_version(), "platform": platform.platform(), "packages": versions,
              "cuda_available": False, "devices": [], "torch_cuda_version": None, "bf16_supported": None}
    try:
        import torch
        report["torch_cuda_version"] = torch.version.cuda
        report["cuda_available"] = torch.cuda.is_available()
        if report["cuda_available"]:
            report["devices"] = [{"index": i, "name": torch.cuda.get_device_name(i),
                                  "total_memory_bytes": torch.cuda.get_device_properties(i).total_memory,
                                  "compute_capability": list(torch.cuda.get_device_capability(i))} for i in range(torch.cuda.device_count())]
            report["bf16_supported"] = torch.cuda.is_bf16_supported()
    except (ImportError, RuntimeError, OSError) as exc:
        report["probe_error"] = type(exc).__name__
    return report


def save_json(path: Path, data: dict) -> None:
    # Temporary sibling is exclusively created, closed before replacement (Windows).
    import tempfile
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def pinned_revision(model: str, revision: str) -> str | None:
    if Path(model).is_dir():
        if revision != "local":
            raise ValueError("For local model directories use --revision local")
        return None
    if not re.fullmatch(r"[0-9a-fA-F]{40}", revision):
        raise ValueError("Specify the exact 40-character Hugging Face model commit SHA")
    return revision.lower()


def inference_stage(output: Path, model: str, revision: str | None, *, qlora: bool,
                    download: bool, adapter: str | None = None) -> dict:
    import torch
    from .backends import LocalBackend
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable; CPU fallback is not qualification")
    torch.cuda.reset_peak_memory_stats()
    start = time.monotonic()
    backend = LocalBackend(model, revision=revision, download=download, quantize=qlora,
                           adapter=adapter, max_tokens=256)
    loaded = time.monotonic() - start
    results = []
    for source, style in CASES:
        before = time.monotonic()
        try:
            result = rewrite(source, style, backend)[0]
            results.append({"source": source, "style": style.to_dict(), **result, "elapsed_seconds": time.monotonic() - before})
        except RuntimeError as exc:
            # A failed generation is evidence, not a passing smoke test.
            results.append({"source": source, "style": style.to_dict(), "error": type(exc).__name__, "elapsed_seconds": time.monotonic() - before})
    report = {"model": model, "revision": backend.resolved_revision, "adapter": adapter, "load_seconds": loaded,
              "elapsed_seconds": time.monotonic() - start, "cuda_peak_allocated_bytes": torch.cuda.max_memory_allocated(),
              "cuda_peak_reserved_bytes": torch.cuda.max_memory_reserved(), "cases": results,
              "all_structural_checks_passed": all(r.get("validation", {}).get("passed", False) for r in results),
              "all_generations_completed": all("output" in r and bool(r["output"].strip()) for r in results)}
    save_json(output, report)
    return report


def run_stage(stage: str, root: Path, args: list[str]) -> dict:
    started = time.monotonic()
    log = root / f"{stage}.log"
    with log.open("xb") as stream:
        completed = subprocess.run([sys.executable, *args], stdout=stream, stderr=subprocess.STDOUT, check=False)
    return {"stage": stage, "returncode": completed.returncode, "elapsed_seconds": time.monotonic() - started, "log": log.name}


def qualify(root: Path, *, model: str, revision: str, download: bool, qlora: bool, max_length: int) -> int:
    if max_length <= 0:
        raise ValueError("max-length must be positive")
    resolved = pinned_revision(model, revision)
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    env = environment()
    report = {"model": model, "revision_requested": revision, "qlora": qlora, "max_length": max_length,
              "environment": env, "stages": [], "status": "running", "quality_certified": False}
    path = root / "qualification.json"
    save_json(path, report)
    missing = [p for p in ("torch", "transformers", "peft", "accelerate", "bitsandbytes") if (p != "bitsandbytes" or qlora) and env["packages"][p] is None]
    if not env["cuda_available"] or missing:
        report.update(status="blocked", reason="CUDA unavailable" if not env["cuda_available"] else "Missing optional dependencies", missing_packages=missing)
        save_json(path, report)
        print(path)
        return 2
    # Generate splits from the immutable bundled source corpus, with source groups.
    rows = [json.loads(line) for line in files("gobshite.data").joinpath("seed.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    train, evaluation = prepare(rows)
    train_path, eval_path = root / "train.jsonl", root / "eval.jsonl"
    write_jsonl(train_path, train)
    write_jsonl(eval_path, evaluation)
    report["dataset_sha256"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (train_path, eval_path)}
    # Hub model is explicitly pinned. Reload always offline; local directory is
    # operator supplied, not content-pinned, and reported as such.
    common = ["--model", model] + (["--revision", resolved] if resolved else [])
    infer = ["-m", "gobshite.qualify", "infer"] + common + (["--quantize"] if qlora else [])
    try:
        stages = [
            ("baseline", infer + ["--output", str(root / "baseline.json")] + (["--download"] if download else [])),
            ("train", ["-m", "gobshite", "train", str(train_path), str(eval_path), str(root / "training"), *common,
                       "--qlora" if qlora else "--no-qlora", "--max-length", str(max_length), "--max-steps", "2", "--gradient-accumulation", "1"]),
            ("reload", infer + ["--output", str(root / "reload.json"), "--adapter", str(root / "training" / "adapter")]),
        ]
        for name, command in stages:
            result = run_stage(name, root, command)
            report["stages"].append(result)
            save_json(path, report)
            if result["returncode"]:
                report["status"] = "failed"
                break
        else:
            train_report = json.loads((root / "training" / "run.json").read_text(encoding="utf-8"))
            baseline = json.loads((root / "baseline.json").read_text(encoding="utf-8"))
            reload = json.loads((root / "reload.json").read_text(encoding="utf-8"))
            finite = all(isinstance(value, (int, float)) and math.isfinite(value) for value in
                         (train_report["train_metrics"].get("train_loss"), train_report["eval_metrics"].get("eval_loss")))
            revision_ok = resolved is None or all(r == resolved for r in (baseline["revision"], train_report["resolved_revision"], reload["revision"]))
            report["checks"] = {"two_optimizer_steps": train_report["global_step"] == 2, "finite_losses": finite,
                                "pinned_revision_matches": revision_ok, "baseline_and_reload_generated": baseline["all_generations_completed"] and reload["all_generations_completed"],
                                "baseline_structure": baseline["all_structural_checks_passed"], "reload_structure": reload["all_structural_checks_passed"]}
            report["status"] = "passed" if all(report["checks"].values()) else "failed"
    except KeyboardInterrupt:
        report["status"] = "interrupted"
        save_json(path, report)
        raise
    except Exception as exc:
        report.update(status="failed", error=type(exc).__name__)
        save_json(path, report)
        raise
    save_json(path, report)
    print(path)
    return 0 if report["status"] == "passed" else 2


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Isolated inference worker for Gobshite qualification")
    parser.add_argument("action", choices=["infer"])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--revision")
    parser.add_argument("--adapter")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--quantize", action="store_true")
    args = parser.parse_args()
    report = inference_stage(args.output, args.model, args.revision, qlora=args.quantize, download=args.download, adapter=args.adapter)
    return 0 if report["all_generations_completed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
