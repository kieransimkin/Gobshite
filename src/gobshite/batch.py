"""Durable, bounded teacher generation. SQLite is a local journal, not a training corpus."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .dataset import source_id, write_jsonl
from .prompt import messages
from .style import Style
from .validate import validate


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(path: Path):
    # mode=rw prevents accidental creation when a path is misspelled.
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=rw", uri=True, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA synchronous=FULL")
    return db


def plan(path: Path, rows: list[dict], teacher: dict, *, candidates: int = 1) -> dict:
    """Freeze the precise prompts, provenance and teacher parameters before any call."""
    if not rows or not 1 <= candidates <= 20:
        raise ValueError("Need source rows and 1–20 candidates per row")
    jobs = {}
    for row in rows:
        source = row["source"]
        style = Style.from_dict(row.get("style", {}))
        provenance = row.get("provenance", {})
        if (not isinstance(source, str) or not source.strip() or not isinstance(provenance, dict)
                or not provenance.get("origin") or provenance.get("rights") not in
                {"original", "public-domain", "licensed-for-training"}):
            raise ValueError("Every source needs text and explicit source training rights")
        payload = {"source_id": source_id(source), "source": source, "style": style.to_dict(),
                   "source_provenance": provenance, "messages": messages(source, style), "teacher": teacher}
        for index in range(candidates):
            request = {**payload, "candidate_index": index}
            jobs[digest(request)] = canonical(request)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Reserve exclusively so a second planner cannot overwrite an existing journal.
    with path.open("xb"):
        pass
    try:
        with closing(connect(path)) as db, db:
            db.execute("CREATE TABLE meta (version INTEGER NOT NULL, teacher TEXT NOT NULL)")
            db.execute("INSERT INTO meta VALUES (1, ?)", (canonical(teacher),))
            db.execute("""CREATE TABLE jobs (
                id TEXT PRIMARY KEY, request TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'planned',
                started TEXT, finished TEXT, result TEXT, error TEXT,
                CHECK(status IN ('planned','inflight','completed','failed'))
            )""")
            db.executemany("INSERT INTO jobs(id,request) VALUES (?,?)", sorted(jobs.items()))
    except BaseException:
        # This file was exclusively created by this invocation.
        path.unlink(missing_ok=True)
        raise
    return status(path)


def teacher_config(path: Path) -> dict:
    with closing(connect(path)) as db:
        row = db.execute("SELECT version,teacher FROM meta").fetchone()
        if row is None or row["version"] != 1:
            raise ValueError("Unsupported batch journal version")
        return json.loads(row["teacher"])


def status(path: Path) -> dict:
    teacher = teacher_config(path)
    with closing(connect(path)) as db:
        counts = dict(db.execute("SELECT status, count(*) FROM jobs GROUP BY status").fetchall())
    return {"teacher": teacher, **{name: counts.get(name, 0) for name in ("planned", "inflight", "completed", "failed")}}


def claim(db):
    # Claim and commit *before* calling the teacher. Concurrent runners cannot
    # submit the same job. Crash between claim and completion is ambiguous; never
    # automatically replay it (including crash after provider accepted a request).
    db.execute("BEGIN IMMEDIATE")
    try:
        row = db.execute("SELECT id,request FROM jobs WHERE status='planned' ORDER BY id LIMIT 1").fetchone()
        if row is not None:
            db.execute("UPDATE jobs SET status='inflight',started=? WHERE id=?", (now(), row["id"]))
        db.commit()
        return row
    except BaseException:
        db.rollback()
        raise


def run(path: Path, backend, *, max_calls: int = 10) -> dict:
    if not 1 <= max_calls <= 1000:
        raise ValueError("max_calls must be 1–1000")
    teacher_config(path)
    attempted = 0
    with closing(connect(path)) as db:
        while attempted < max_calls:
            job = claim(db)
            if job is None:
                break
            attempted += 1
            request = json.loads(job["request"])
            try:
                output = backend.generate(request["messages"])
                if not isinstance(output, str) or not output.strip():
                    raise ValueError("Teacher returned empty output")
                verdict = validate(request["source"], output, Style.from_dict(request["style"]))
                record = {"candidate_id": job["id"], "source_id": request["source_id"], "source": request["source"],
                          "style": request["style"], "output": output, "validation": verdict.to_dict(), "review": "pending",
                          "provenance": {"origin": "synthetic", "rights": "unverified", "source_provenance": request["source_provenance"],
                                         "teacher": request["teacher"], "prompt_sha256": digest(request["messages"]), "generated_at": now(),
                                         "usage": getattr(backend, "last_usage", None)}}
                encoded = canonical(record)
            except Exception as exc:
                # Do not store provider error bodies, which may contain secrets.
                # A failed submission may have incurred costs. Stop rather than retry.
                with db:
                    db.execute("UPDATE jobs SET status='failed',finished=?,error=? WHERE id=?", (now(), type(exc).__name__, job["id"]))
                return {**status(path), "attempted": attempted, "stopped_on_error": type(exc).__name__}
            with db:
                db.execute("UPDATE jobs SET status='completed',finished=?,result=? WHERE id=?", (now(), encoded, job["id"]))
    return {**status(path), "attempted": attempted, "stopped_on_error": None}


def export(path: Path, output: Path) -> int:
    teacher_config(path)
    with closing(connect(path)) as db:
        rows = [json.loads(row[0]) for row in db.execute("SELECT result FROM jobs WHERE status='completed' ORDER BY id")]
    write_jsonl(output, rows)
    return len(rows)
