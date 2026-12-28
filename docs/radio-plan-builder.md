# Incremental radio ASR plan preparation

`radio-transcription-plan-build` discovers retained, verified captures and prepares
one new immutable StemLab plan per invocation. It does not record, transcribe,
activate a scheduler, approve regional identity or admit training data.

Use a private permission inventory, separate from captures, models and the
append-only plan spool. The inventory must document permission for **local
transcription and transcript retention**, not merely permission to record or
listen. The following is an illustrative shape (replace paths, digests and
permission descriptions with actual evidence):

```json
{
  "schema": "gobshite.radio-asr-permissions.v1",
  "model": {"path": "/absolute/local/whisper-model", "model_id": "local-model", "revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
  "device": "cpu",
  "vad_mode": "speech",
  "clips": [
    {
      "audio_sha256": "<exact audio digest>",
      "receipt_sha256": "<exact capture receipt digest>",
      "bootstrap_sha256": null,
      "transcription_permission_evidence": "<actual source-specific permission>"
    }
  ],
  "capture_plans": [
    {
      "path": "/absolute/local/bootstrap-plan.json",
      "sha256": "<exact bootstrap plan digest>",
      "transcription_permission_evidence": "<actual permission for transcription and retention of captures from this specific plan>"
    }
  ]
}
```

Either list may be empty. For exact clips, copy the audio, receipt and bootstrap
hashes from `radio-review-init` metadata (bootstrap hash is null for monitor
clips). A capture-plan grant applies only to validated bootstrap captures with
matching plan digest, source, programme, stream, original recording permission,
local production metadata and capture interval inside the authorised window.
Monitor receipt times do not prove on-air programme timing; those clips require
exact approval. Evidence is operator-attested, not a cryptographic licence or
independent verification of rights. Never invent it or infer it from capture
success, station identity, speech scores or permission to listen.

Create an empty private plan spool directory and invoke:

```sh
uv run --no-sync gobshite radio-transcription-plan-build CAPTURE_ROOT PERMISSIONS_JSON PLAN_SPOOL --heldout-plan EVAL_PLAN --limit 100
```

Repeat after new capture batches or from a local scheduled command. The spool
lease serializes cooperating builders. The command scans only root clips and
one session level, checks actual capture bytes and permission bindings, excludes
all audio identities in supplied held-out plans, prior plans and the existing
spool, and reports counts for unpermissioned, invalid, duplicate, held-out and
already-planned clips. It selects up to 500 clips (100 default), using stable
relative-path ordering. No new work means no new file. Include every existing
external training plan using repeated `--prior-plan` options; do not omit or
remove old plans from the history unless supplying them as prior plans. A plan
history name contains the SHA-256 of the exact file bytes; edits fail closed.
The tool checks exact audio hashes, not speaker identity or near-duplicate
recordings. Human speaker/source-group independence remains mandatory.

The JSON stdout summary contains the new plan path, plan SHA-256 and model
fingerprint, for use in the existing `GOBSHITE_RADIO_ASR_SCHEDULE` inventory.
See [regional intake](regional-intake.md) for scheduler setup, recovery and
review-queue configuration. Use a separate existing receipts directory and
explicitly activate the new pinned plan only after the previous scheduler is
stopped and its status inspected/archived. This utility does not automatically
rotate the currently single-plan scheduler. Permission changes/revocation
require stopping affected schedules and reviewing the existing plans/receipts;
regenerating this inventory does not revoke already published plans. Keep all
permission evidence and generated plans private. No ASR runtime or model weights
are loaded by the planner. Disk hashing can take time; stderr reports progress.
