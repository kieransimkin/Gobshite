import json
from contextlib import closing
from pathlib import Path

import pytest

from gobshite import batch, qualify
from gobshite.cli import main
from gobshite.dataset import check_record, read_jsonl


def inputs():
    return [{"source": "The update failed.", "style": {"dialect": "scouse"},
             "provenance": {"origin": "test", "rights": "original"}},
            {"source": "The update failed.", "style": {"era": "shakespearean"},
             "provenance": {"origin": "test", "rights": "original"}}]


class Teacher:
    def __init__(self):
        self.calls = []
        self.last_usage = {"total_tokens": 11}

    def generate(self, messages):
        self.calls.append(messages)
        return "The bloody update has failed."


def test_plan_resume_export(owned_tmp):
    db = owned_tmp / "space ☃.sqlite"
    rows = inputs()
    config = {"model": "teacher", "provider": "fixture"}
    assert batch.plan(db, rows + rows, config, candidates=2)["planned"] == 4
    with pytest.raises(FileExistsError):
        batch.plan(db, rows, config)
    first, second = Teacher(), Teacher()
    assert batch.run(db, first, max_calls=1)["completed"] == 1
    assert batch.run(db, second, max_calls=10)["completed"] == 4
    assert len(first.calls) == 1 and len(second.calls) == 3
    assert batch.run(db, first)["attempted"] == 0
    out = owned_tmp / "pending.jsonl"
    assert batch.export(db, out) == 4
    records = read_jsonl(out)
    assert len({r["candidate_id"] for r in records}) == 4
    assert len({r["source_id"] for r in records}) == 1
    for record in records:
        check_record(record)
        assert record["review"] == "pending"
        assert record["provenance"]["rights"] == "unverified"
        assert record["provenance"]["usage"] == {"total_tokens": 11}
    with pytest.raises(FileExistsError):
        batch.export(db, out)


def test_interrupted_claim_not_replayed(owned_tmp):
    db = owned_tmp / "journal.sqlite"
    batch.plan(db, inputs(), {"model": "teacher"}, candidates=2)
    with closing(batch.connect(db)) as conn1, closing(batch.connect(db)) as conn2:
        a, b = batch.claim(conn1), batch.claim(conn2)
        assert a["id"] != b["id"]
    # The first two calls may have reached a remote provider; never replay them.
    teacher = Teacher()
    report = batch.run(db, teacher)
    assert report["inflight"] == 2 and report["completed"] == 2
    assert len(teacher.calls) == 2


def test_failed_submission_stops_and_retains_prior_result(owned_tmp):
    db = owned_tmp / "journal.sqlite"
    batch.plan(db, inputs(), {"model": "teacher"}, candidates=2)
    class Broken(Teacher):
        def generate(self, messages):
            if self.calls:
                raise RuntimeError("sensitive response body")
            return super().generate(messages)
    result = batch.run(db, Broken())
    assert result["completed"] == 1 and result["failed"] == 1 and result["planned"] == 2
    assert result["stopped_on_error"] == "RuntimeError"
    assert b"sensitive response body" not in db.read_bytes()
    assert batch.run(db, Teacher())["completed"] == 3
    assert batch.status(db)["failed"] == 1


def test_rights_and_read_only_status(owned_tmp):
    db = owned_tmp / "journal.sqlite"
    bad = inputs()[0]
    bad["provenance"]["rights"] = "unverified"
    with pytest.raises(ValueError):
        batch.plan(db, [bad], {})
    assert not db.exists()
    assert main(["batch-status", str(db)]) == 1
    assert not db.exists()


def test_cli_plan_requires_no_credentials_and_run_requires_consent(owned_tmp, capsys):
    from gobshite.dataset import write_jsonl
    sources, db = owned_tmp / "sources.jsonl", owned_tmp / "journal.sqlite"
    write_jsonl(sources, inputs())
    assert main(["batch-plan", str(sources), str(db), "--backend", "flowproviders", "--provider", "groq", "--model", "test", "--candidates", "2"]) == 0
    assert json.loads(capsys.readouterr().out)["planned"] == 4
    assert main(["batch-run", str(db)]) == 1
    assert "allow-hosted" in capsys.readouterr().err
    assert batch.status(db)["planned"] == 4


def test_pin_validation(owned_tmp):
    assert qualify.pinned_revision("Qwen/example", "a" * 40) == "a" * 40
    with pytest.raises(ValueError): qualify.pinned_revision("Qwen/example", "main")
    assert qualify.pinned_revision(str(owned_tmp), "local") is None


def test_cpu_block_is_reported_without_starting_stages(owned_tmp, monkeypatch):
    env = {"cuda_available": False, "packages": {name: None for name in qualify.PACKAGES}}
    monkeypatch.setattr(qualify, "environment", lambda: env)
    monkeypatch.setattr(qualify, "run_stage", lambda *a: pytest.fail("No subprocess expected"))
    root = owned_tmp / "blocked"
    assert qualify.qualify(root, model="Qwen/example", revision="a"*40, download=False, qlora=True, max_length=1024) == 2
    report = json.loads((root / "qualification.json").read_text())
    assert report["status"] == "blocked" and report["stages"] == []
    assert not report["quality_certified"]


@pytest.mark.parametrize("good", [True, False])
def test_qualification_stage_contract(owned_tmp, monkeypatch, good):
    sha = "a" * 40
    env = {"cuda_available": True, "packages": {name: "test" for name in qualify.PACKAGES}}
    monkeypatch.setattr(qualify, "environment", lambda: env)
    calls = []
    def stage(name, root, args):
        calls.append((name, args))
        if name == "train":
            (root / "training").mkdir()
            qualify.save_json(root / "training" / "run.json", {"resolved_revision": sha, "global_step": 2,
                            "train_metrics": {"train_loss": 1.0}, "eval_metrics": {"eval_loss": 1.0 if good else float("inf")} if good else {"eval_loss": "invalid"}})
        else:
            qualify.save_json(root / f"{name}.json", {"revision": sha, "all_generations_completed": True, "all_structural_checks_passed": True})
        return {"stage": name, "returncode": 0}
    monkeypatch.setattr(qualify, "run_stage", stage)
    root = owned_tmp / "qual"
    assert qualify.qualify(root, model="Qwen/example", revision=sha, download=True, qlora=True, max_length=1024) == (0 if good else 2)
    assert [name for name, _ in calls] == ["baseline", "train", "reload"]
    assert "--download" in calls[0][1] and all("--download" not in args for _, args in calls[1:])
    assert "--gradient-accumulation" in calls[1][1]
    report = json.loads((root / "qualification.json").read_text())
    assert report["status"] == ("passed" if good else "failed")
    assert not report["quality_certified"]
