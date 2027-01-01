"""Model-free receipt fixtures; no actual speech inference or remote requests."""
import hashlib
import json
import wave

import pytest

from gobshite.publisher_speech_pending import audit, child, main

FP = "a" * 64
ID = "b" * 24


def put(path, obj):
    path.write_text(json.dumps(obj))
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def fixture(tmp_path):
    root = tmp_path.resolve()
    original = root / "fixture.mp3"
    original.write_bytes(b"synthetic publisher-byte fixture")
    row = {
        "id": ID, "acquisition_route": "publisher-listed direct original, NOT YouTube audio extraction",
        "archive_item": "test_item", "url": "https://www.archive.org/download/test_item/fixture.mp3",
        "file": original.name, "sample_start_ms": 1000, "sample_end_ms": 2000,
        "size": original.stat().st_size, "published_md5": hashlib.md5(original.read_bytes()).hexdigest(),
        "published_sha1": hashlib.sha1(original.read_bytes()).hexdigest(),
        "publisher_source": "https://librivox.org/celebration-of-dialects-and-accents-vol-1/",
        "youtube_reference": "", "youtube_chapter_reference": "",
    }
    plan = put(root / "source-plan.json", {
        "schema": "gobshite.librivox-licensed-speech-source-plan/1", "publisher": "LibriVox Volunteers",
        "source_kind": "licensed-corpus", "license_reference": "https://librivox.org/pages/public-domain/",
        "speech_only_evidence": "https://wiki.librivox.org/index.php/Music_&_Sound_Effects_Rules",
        "training_eligible": False, "source_rows": [row], "quota_files": 1, "quota_bytes": row["size"],
    })
    acquired = {**row, "actual_sha256": hashlib.sha256(original.read_bytes()).hexdigest()}
    acq = put(root / "acquisition.json", {
        "schema": "gobshite.librivox-licensed-speech-acquisition/1", "source_plan_sha256": plan,
        "training_eligible": False, "rows": [acquired],
    })
    pcm = bytes(32000)
    wav = root / (ID + ".wav")
    with wave.open(str(wav), "wb") as w:
        w.setparams((1, 2, 16000, 16000, "NONE", ""))
        w.writeframes(pcm)
    score = put(root / (ID + ".score.json"), {
        "backend": "stemlab.speech_events", "frames": 16000, "model_fingerprint": FP,
        "accent_confirmed": False, "training_eligible": False, "passes": True, "clean_fraction": 1.0, "windows": 1,
        "thresholds": {"speech_event_threshold": .5, "music_event_threshold": .25, "min_clean_fraction": .8},
        "model_id": "synthetic-fixture", "stemlab_version": "fixture",
    })
    result = {**acquired, "training_eligible": False, "accent_confirmed": False, "wav": wav.name,
              "wav_sha256": hashlib.sha256(wav.read_bytes()).hexdigest(), "pcm_sha256": hashlib.sha256(pcm).hexdigest(),
              "frames": 16000, "rate": 16000, "speech_gate_pass": True, "review": "pending",
              "model_fingerprint": FP, "score_sha256": score}
    results = put(root / "results.jsonl", result)
    put(root / "summary.json", {
        "schema": "gobshite.librivox-licensed-speech-pending-report/1", "actual_youtube_audio_download": False,
        "acquisition_sha256": acq, "plan_sha256": plan, "bytes_downloaded": row["size"], "youtube_linked_source_files": 0,
        "training_eligible": False, "formal_qualification": False, "results_sha256": results,
        "pending_review": 1, "held_acoustic": 0, "pending_seconds": 1.0,
    })
    return root


def test_audit_and_private_registry(fixture, monkeypatch, capsys):
    result = audit(fixture, "librivox", fingerprint=FP)
    assert result["pending_review"] == 1
    assert result["actual_youtube_audio_download"] is False
    assert result["training_eligible"] is False
    registry = fixture / "registry.json"
    monkeypatch.setattr("sys.argv", ["publisher", "librivox", str(fixture), "--fingerprint", FP, "--registry", str(registry)])
    main()
    assert json.loads(registry.read_text()) == result
    assert "rows" not in json.loads(capsys.readouterr().out)
    with pytest.raises(FileExistsError):
        main()


@pytest.mark.parametrize("name,field,value", [
    ("source-plan.json", "training_eligible", True),
    ("acquisition.json", "source_plan_sha256", "c" * 64),
    ("summary.json", "actual_youtube_audio_download", True),
    ("summary.json", "formal_qualification", True),
    ("summary.json", "pending_review", 2),
    ("results.jsonl", "review", "approved"),
    ("results.jsonl", "training_eligible", True),
    ("results.jsonl", "pcm_sha256", "c" * 64),
    (ID + ".score.json", "passes", False),
])
def test_reject_mutated_receipts(fixture, name, field, value):
    path = fixture / name
    row = json.loads(path.read_text())
    row[field] = value
    put(path, row)
    with pytest.raises(ValueError):
        audit(fixture, "librivox", fingerprint=FP)


def test_reject_mutated_original_and_path(fixture):
    (fixture / "fixture.mp3").write_bytes(b"wrong")
    with pytest.raises(ValueError):
        audit(fixture, "librivox", fingerprint=FP)
    with pytest.raises(ValueError):
        child(fixture, "../other")


def test_reject_wrong_model(fixture):
    with pytest.raises(ValueError):
        audit(fixture, "librivox", fingerprint="c" * 64)
