# Automatic local radio pipeline

With the existing multi-plan ASR queue configured, optionally enable automatic
plan staging and read-only review discovery. Set `GOBSHITE_RADIO_PIPELINE` to
an absolute local JSON configuration file, for example:

```json
{
  "schema": "gobshite.radio-pipeline.v1",
  "interval_seconds": 900,
  "plan_limit": 20,
  "review_limit": 4,
  "prior_plans": [],
  "review_index": null
}
```

Keep `GOBSHITE_RADIO_ASR_QUEUE` set to the existing queue inventory. Do not
also set `GOBSHITE_RADIO_ASR_SCHEDULE`. The coordinator consumes the same
capture root, permissions, pinned model fingerprint, held-out plans, spool
and receipts directory. The queue continues to recheck live permissions
before every ASR batch. Set `prior_plans` to absolute paths of existing external
plans that must be excluded, in addition to the append-only spool history.

At most one plan (1–100 clips) is generated per configured 15-minute to 24-hour
interval. A model fingerprint mismatch blocks staging. The coordinator runs
only at ordinary idle-worker boundaries, so a long queue can delay discovery;
there is no parallel model inference. Disk hashing may delay the next queued
job; progress goes to stderr. Plan and receipt errors remain local. Up to 1–8
plans are scanned per cycle in rotating digest order. Their individual counts
carry scan timestamps; old counts are not real-time eligibility claims.

Optionally set `review_index` to a private JSON index outside all writer/input
trees, e.g. `{"schema":"gobshite.radio-pipeline-review-index.v1","reviews":{}}`.
Map exact plan SHA-256 keys to absolute paths of the latest human review
manifests after manual creation or refresh. Plans without an entry are
registered automatically for read-only discovery, including new receipts.
This is not automatic manifest creation or approval; only the existing manual
review commands create successor manifests. Do not enable a redundant explicit
review queue over the same plan set unless you need it.

Inspect `.gobshite/radio-pipeline.json` for current planner results and last
scanned review counts. The file contains no transcript text. The existing
`radio-asr-queue.json` and per-plan status files remain authoritative for ASR.
An interrupted planning scan can be repeated safely from immutable spool
history at the next due time; the ASR crash/recovery policy is unchanged.
Config changes to the pipeline inventory require stopping the daemon, reviewing
and archiving only its status, and restarting. Disabling the pipeline setting
leaves the existing multi-plan queue usable. No automatic rights grants, speaker
approval, registry import or training admission occur.
