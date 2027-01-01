"""Audit pinned publisher originals and register pending-only speech receipts.

No network requests, audio inference, training, or live capture permissions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import wave
import zipfile

from .licensed_speech_pending import canonical_dir, read_json, score_record
from .youtube_audio import file_sha

HEX = re.compile(r"[a-f0-9]{64}")
ID = re.compile(r"[a-f0-9]{24}")
MAX = 16 * 1024**2


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def child(root, name, limit=MAX):
    require(isinstance(name, str) and name == Path(name).name and name not in (".", ".."), "Invalid local evidence locator")
    p = root / name
    require(p.is_file() and not p.is_symlink() and p.resolve() == p and 0 < p.stat().st_size <= limit, "Invalid bounded local evidence")
    return p


def digest(path, algorithm):
    h = hashlib.new(algorithm)
    with path.open("rb") as stream:
        while block := stream.read(1024**2):
            h.update(block)
    return h.hexdigest()


def jsonl(path):
    def unique(pairs):
        out = {}
        for k, v in pairs:
            require(k not in out, "Duplicate JSON key")
            out[k] = v
        return out

    return [json.loads(line, object_pairs_hook=unique) for line in path.read_text().splitlines()]


def pending_only(row):
    require(row.get("training_eligible") is False, "Never register training-eligible data")


def check_result(directory, row, result, fingerprint, duration=None):
    pending_only(row)
    require(all(result.get(k) == v for k, v in row.items()), "Result source differs")
    ident = row["id"]
    require(isinstance(ident, str) and ID.fullmatch(ident), "Invalid opaque ID")
    require(result.get("wav") == ident + ".wav" and result.get("rate") == 16000, "Invalid prepared receipt path/rate")
    wav = child(directory, ident + ".wav")
    score_path = child(directory, ident + ".score.json")
    with wave.open(str(wav), "rb") as w:
        frames = w.getnframes()
        require((w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getcomptype()) == (16000, 1, 2, "NONE"), "Invalid PCM format")
        require(1 <= frames / 16000 <= 30 and (duration is None or frames == duration), "Invalid PCM duration")
        pcm = w.readframes(frames)
    require(len(pcm) == frames * 2, "Truncated PCM")
    score = score_record(read_json(score_path), frames, fingerprint)
    expected = {
        "frames": frames, "wav_sha256": file_sha(wav), "pcm_sha256": hashlib.sha256(pcm).hexdigest(),
        "score_sha256": file_sha(score_path), "speech_gate_pass": score["passes"],
        "review": "pending" if score["passes"] else "held-acoustic", "accent_confirmed": False,
        "model_fingerprint": fingerprint, "training_eligible": False,
    }
    require(all(result.get(k) == v for k, v in expected.items()), "Prepared PCM or gate differs")
    if "clean_fraction" in result:
        require(result["clean_fraction"] == score["clean_fraction"], "Native score differs")
    return {"id": ident, **expected, "rate": 16000}


def librivox(directory, fingerprint):
    plan_path = child(directory, "source-plan.json")
    acquisition_path = child(directory, "acquisition.json")
    results_path = child(directory, "results.jsonl")
    plan, acq, results = read_json(plan_path), read_json(acquisition_path), jsonl(results_path)
    require(plan["schema"] == "gobshite.librivox-licensed-speech-source-plan/1" and plan["publisher"] == "LibriVox Volunteers" and plan["source_kind"] == "licensed-corpus", "Wrong publisher plan")
    require(plan["license_reference"] == "https://librivox.org/pages/public-domain/" and plan["speech_only_evidence"] == "https://wiki.librivox.org/index.php/Music_&_Sound_Effects_Rules", "Missing publisher licence/speech-only basis")
    require(acq["schema"] == "gobshite.librivox-licensed-speech-acquisition/1" and acq["source_plan_sha256"] == file_sha(plan_path), "Acquisition not bound")
    pending_only(plan); pending_only(acq)
    if plan.get('selection') == 'slr83-midlands-full-utterance-round-robin-v1':
        from .slr83_speech_pending import validate_plan
        require(combined_index == root/'line_index_all.csv', 'New OpenSLR plan requires its acquired combined index')
        validate_plan(root,plan)
    rows = plan["source_rows"]
    require(1 <= len(rows) <= 64 and len(rows) == len(acq["rows"]) == len(results) == plan["quota_files"], "Incomplete source cohort")
    require(sum(r["size"] for r in rows) == plan["quota_bytes"] <= 128 * 1024**2, "Source quota differs")
    output = []
    for row, acquired, result in zip(rows, acq["rows"], results):
        require(row["acquisition_route"] == "publisher-listed direct original, NOT YouTube audio extraction", "Incorrect acquisition route")
        require(row["publisher_source"] in ("https://librivox.org/celebration-of-dialects-and-accents-vol-1/", "https://librivox.org/celebration-of-dialects-and-accents-vol-2-by-aesop/"), "Unregistered publisher work")
        require(re.fullmatch(r"[a-zA-Z0-9_-]+", row["archive_item"]) and row["url"] == f"https://www.archive.org/download/{row['archive_item']}/{row['file']}", "Incorrect publisher original URL")
        p = child(directory, row["file"])
        require(p.suffix == ".mp3" and p.stat().st_size == row["size"] and digest(p, "md5") == row["published_md5"] and digest(p, "sha1") == row["published_sha1"], "Published original changed")
        require(acquired == {**row, "actual_sha256": file_sha(p)}, "Acquired original changed")
        duration = (row["sample_end_ms"] - row["sample_start_ms"]) * 16
        require(type(duration) is int and row["sample_start_ms"] >= 0 and 0 < duration <= 480000, "Invalid bounded excerpt")
        output.append({**check_result(directory, {**acquired, "training_eligible": False}, result, fingerprint, duration), "source_sha256": acquired["actual_sha256"], "source_kind": "librivox-publisher-original", "source_document": row["publisher_source"], "discovery_youtube_reference": row["youtube_reference"], "discovery_youtube_chapter": row["youtube_chapter_reference"]})
    summary = read_json(child(directory, "summary.json"))
    require(summary["schema"] == "gobshite.librivox-licensed-speech-pending-report/1" and summary["actual_youtube_audio_download"] is False and summary["acquisition_sha256"] == file_sha(acquisition_path) and summary["plan_sha256"] == file_sha(plan_path) and summary["bytes_downloaded"] == plan["quota_bytes"] and summary["youtube_linked_source_files"] == sum(bool(r["youtube_reference"]) for r in rows), "Publisher summary differs")
    return output, summary, results_path, len(rows)


def slr83(directory, fingerprint, combined_index):
    root = canonical_dir(directory.parent)
    plan_path = child(directory, "input-manifest.json")
    acquisition_path = child(root, "acquisition.json")
    results_path = child(directory, "results.jsonl")
    plan, acq, results = read_json(plan_path), read_json(acquisition_path), jsonl(results_path)
    require(plan["schema"] == "gobshite.openslr83-licensed-speech-pending/1" and plan["license_url"] == "https://creativecommons.org/licenses/by-sa/4.0/" and plan["licence"] == "CC BY-SA4.0; retain attribution and applicable share-alike terms", "Wrong licensed archive plan")
    require(acq["schema"] == "gobshite.openslr83-local-source-acquisition/1" and acq["license"] == "CC BY-SA 4.0" and acq["crc_verified"] is True and acq["published_sha256"] is None, "Wrong archive provenance")
    pending_only(plan); pending_only(acq)
    from . import slr83_acquisition as provision
    name=provision.archive_name(acq)
    max_members,max_expanded=provision.budgets(name)
    archive = child(root, name, provision.limits(name)[name])
    require(acq["archive"]["url"] == provision.BASE+name and acq["archive"]["bytes"] == archive.stat().st_size and acq["archive"]["sha256"] == plan["archive_sha256"] == file_sha(archive), "Archive differs")
    require(plan["acquisition_sha256"] == file_sha(acquisition_path) and acq["license_sha256"] == file_sha(child(root, "LICENSE")) and acq["about_sha256"] == file_sha(child(root, "about.html")) and plan["archive_index_sha256"] == file_sha(child(root, "line_index.csv")), "Publisher metadata differs")
    combined_index = Path(combined_index)
    require(combined_index.is_absolute() and combined_index.resolve() == combined_index and combined_index.is_file() and combined_index.stat().st_size <= MAX and plan["combined_index_sha256"] == file_sha(combined_index), "Combined index differs")
    rows = plan["source_rows"]
    require(1 <= len(rows) <= 64 and len(rows) == len(results), "Incomplete archive cohort")
    new_plan = plan.get('selection') in ('slr83-midlands-full-utterance-round-robin-v1',
                                         'slr83-regional-full-utterance-round-robin-v1')
    require(name==provision.ARCHIVE or new_plan,'Non-Midlands archives require regional plan evidence')
    if new_plan or ('assets' in acq and 'publisher_license_sha256' in acq):
        from .slr83_speech_pending import validate_plan
        require(new_plan and combined_index == root/'line_index_all.csv',
                'New OpenSLR plan requires its acquired combined index')
        validate_plan(root, plan)
    output = []
    with zipfile.ZipFile(archive) as z:
        names = z.infolist()
        require(len(names) == acq["archive_members"] <= max_members and len({n.filename for n in names}) == len(names) and sum(n.file_size for n in names) <= max_expanded, "Archive inventory differs")
        require(z.read("line_index.csv") == child(root, "line_index.csv").read_bytes() and z.read("LICENSE") == child(root, "LICENSE").read_bytes(), "Archive metadata differs")
        for row, result in zip(rows, results):
            require(row["source_kind"] == "licensed-corpus" and row["material_kind"] == "scripted-read-speech", "Wrong material type")
            src = child(directory, row["source_wav"])
            member = z.getinfo(row["source_member"])
            require(member.filename == Path(member.filename).name and member.filename.endswith(".wav") and member.file_size == src.stat().st_size <= MAX, "Invalid archive member")
            require(hashlib.sha256(z.read(member)).hexdigest() == row["source_wav_sha256"] == file_sha(src), "Original WAV differs")
            if new_plan:
                require(type(result.get('frames')) is int and abs(result['frames']*3-row['native_frames'])<=3,
                        'OpenSLR decoded clock differs')
            output.append({**check_result(directory, row, result, fingerprint), "source_sha256": row["source_wav_sha256"], "source_kind": "openslr83-archive-member", "source_document": "https://www.openslr.org/83/", "speaker_group_sha256": row["speaker_group_sha256"], "script_sha256": row["script_sha256"]})
    summary = read_json(child(directory, "summary.json"))
    require(summary["schema"] == "gobshite.openslr83-local-pending-report/1" and summary["input_sha256"] == file_sha(plan_path) and summary["distinct_scripts"] == len({r["script_sha256"] for r in rows}) and summary["speaker_group_count"] == len({r["speaker_group_sha256"] for r in rows}), "Archive summary differs")
    return output, summary, results_path, len(rows)


def audit(directory, kind, *, fingerprint, combined_index=None):
    require(isinstance(fingerprint, str) and HEX.fullmatch(fingerprint), "Exact model fingerprint required")
    directory = canonical_dir(directory)
    if kind == "librivox":
        rows, summary, results, count = librivox(directory, fingerprint)
    elif kind == "slr83":
        rows, summary, results, count = slr83(directory, fingerprint, combined_index)
    else:
        raise ValueError("Unknown source type")
    require(all(len({r[k] for r in rows}) == count for k in ("id", "pcm_sha256", "source_sha256")), "Duplicate cohort source or PCM")
    pending = [r for r in rows if r["speech_gate_pass"]]
    require(summary["training_eligible"] is False and summary["formal_qualification"] is False and summary["results_sha256"] == file_sha(results) and summary["pending_review"] == len(pending) and summary["held_acoustic"] == count - len(pending) and summary["pending_seconds"] == sum(r["frames"] for r in pending) / 16000, "Cohort summary mismatch")
    return {
        "schema": "gobshite.publisher-speech-pending-registry/1", "kind": kind,
        "source_count": count, "pending_review": len(pending), "held_acoustic": count - len(pending),
        "pending_seconds": summary["pending_seconds"], "results_sha256": file_sha(results),
        "formal_qualification": False, "training_eligible": False, "actual_youtube_audio_download": False,
        "audit_scope": "Pinned original, prepared PCM and native score receipt consistency; no new inference or rights grant",
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("librivox", "slr83"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--fingerprint", required=True)
    parser.add_argument("--combined-index", type=Path)
    parser.add_argument("--registry", type=Path, help="Create private pending-only registry; never overwrite")
    args = parser.parse_args()
    result = audit(args.directory, args.kind, fingerprint=args.fingerprint, combined_index=args.combined_index)
    if args.registry:
        require(args.registry.parent.resolve() == args.directory and args.registry.parent == args.directory, "Registry must stay within audited private cohort")
        import os
        with os.fdopen(os.open(args.registry, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
            json.dump(result, out, sort_keys=True, ensure_ascii=False)
            out.write("\n")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, sort_keys=True))


if __name__ == "__main__":
    main()
