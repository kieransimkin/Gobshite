# Continuous local radio ASR queue

The optional multi-plan queue consumes content-addressed plans staged by
`radio-transcription-plan-build`. It shares the existing idle daemon job worker,
subprocess lease, pinned model, disk floor and execution limits. Existing
single-plan schedules still work. Do not enable both modes in one daemon.

Create a private local queue inventory (example paths and fingerprint must be
replaced with real values from the plan builder):

```json
{
  "schema": "gobshite.radio-asr-queue.v1",
  "root": "/absolute/captures",
  "spool": "/absolute/plans",
  "receipts": "/absolute/transcripts",
  "permissions": "/absolute/transcription-permissions.json",
  "heldout": ["/absolute/evaluation-plan.json"],
  "model_fingerprint": "<exact model fingerprint returned by plan builder>",
  "interval_seconds": 900,
  "batch_limit": 2,
  "timeout_seconds": 900,
  "min_free_bytes": 1073741824
}
```

All directories must already exist and be separate from daemon state and
protected inputs. Set `GOBSHITE_RADIO_ASR_QUEUE` to the absolute inventory
filename and start the ordinary daemon with `GOBSHITE_RADIO_ASR_SCHEDULE`
unset. The queue checks the spool at idle boundaries, at most once per minute,
and chooses one due batch at a time. Cadence is per plan. Keep generating plans
with the existing local plan builder, using the same permission inventory,
held-out plans and pinned model. New staged plans need no daemon restart.
No capture permission is inferred from recording success. This queue does not
itself periodically invoke the plan builder.

Before each batch the parent and child revalidate the current permission
inventory, source hashes, current held-out identities, and exact permission
text for every recording. The model bytes are checked by the existing ASR
worker before inference. Unrelated inventory additions do not invalidate old
plans. Removed or modified permission blocks the affected plan; this does not
retroactively delete existing receipts or interrupt an already running bounded
batch. Stop the daemon promptly if permission is withdrawn. This is an
operator-attested permission process, not independent verification of rights.

The spool retains `plan-<sha256>.json` plus generated immutable
`schedule-<sha256>.json` files. Never edit these files in place. Inspect
`.gobshite/radio-asr-queue.json` for per-plan counts and `.gobshite/radio-asr-<sha256>.json`
for authoritative individual reservations, heartbeat/resource telemetry,
completion and failures. A stale aggregate report may retain an active plan
until the next scan. Failed and interrupted plans are not automatically retried;
other eligible plans remain schedulable. For explicit recovery, stop the daemon,
verify no child holds the worker lease, resolve the error, and archive only the
relevant per-plan state file. Keep receipts and original plans intact. A model
or queue configuration change that differs from generated schedules fails closed;
use a separate reviewed spool or explicitly archive and reconcile old schedules
and their corresponding statuses while stopped. Do not discard history.

Existing review commands can consume the receipt directory with the corresponding
plan. The review discovery inventory still requires explicit plan entries. No
transcript becomes approved training material through this queue. Host-specific
ASR quality and resource qualification remain necessary.
