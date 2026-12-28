# Multi-source regional speech collection

Gobshite can gather discovery clips from up to 32 independently authorized
source/programme schedules on the existing idle daemon worker. This expands
the existing single-source receiver without starting parallel model workers,
inventing permissions, or training synthesis models. SonicMoves owns training.

## Configuration

Prepare one private pinned synthesis schedule per authorized source/programme
window using [scheduled discovery](synthesis-schedule.md), with its own
explicit grant and dedicated discovery retention directory. The optional
[full analysis](synthesis-analysis-queue.md) settings remain per source.
Choose source regions according to the actual source provenance and intended
coverage, not presumed speaker dialect. Prefer varied local conversations
and interviews over music-heavy programmes or syndicated news. The existing
`radio-sources` catalogue provides research leads, not permission to record.

Set `GOBSHITE_SYNTHESIS_COLLECTION_PLAN` to a private canonical absolute JSON
path and unset `GOBSHITE_SYNTHESIS_SCHEDULE`. Example (replace all paths and
digests with actual reviewed values):

```json
{
  "schema": "gobshite.synthesis-collection-plan.v1",
  "interval_seconds": 60,
  "sources": [
    {
      "region": "north-east",
      "config": "/private/collection/north-east-interview.json",
      "config_sha256": "<canonical JSON digest>"
    },
    {
      "region": "scotland",
      "config": "/private/collection/scotland-conversation.json",
      "config_sha256": "<canonical JSON digest>"
    },
    {
      "region": "south-east",
      "config": "/private/collection/brighton-interview.json",
      "config_sha256": "<canonical JSON digest>"
    }
  ]
}
```

The interval is the minimum gap between finished source batches (60–3600 s);
each child retains its own cadence, receive duration, timeout, model pins,
grant validity window, byte/clip limits and expiry. Region names are explicit
lowercase ASCII target labels. They are scheduling hints, not accent labels or
approved dataset statistics. Existing native capture receipts retain source
identity, programme and contextual catalogue evidence. No invented speaker
attribution is added.

Each child config and permission digest must be unique. Keep all queue
directories separate from each other, scratch, the daemon workspace, and
every protected input (including other sources' model/config/grant paths).
Identical scratch roots and read-only model inputs may be shared, since one
child at a time uses a unique temporary directory. The inventory is pinned
before launch. Cross-source path conflicts or changed child configuration
block the plan; a missing, expired, revoked or not-yet-valid grant defers
only its own source. No new grant is generated automatically.

## Rotation, capacity and recovery

At each eligible idle boundary choose the least recently attempted region,
then the least recently attempted source in that region. This prevents a
region with many stations from dominating reception attempts. Skip sources
whose own cadence is not due, whose current grant is invalid, or whose
queue lacks room for another minimal eligible PCM region and has no full-
analysis backlog. This is a conservative capacity check, not a guarantee of
sufficient space for metadata; normal queue storage checks still apply.
If a full queue has an unanalysed backlog, the existing child still runs its
bounded receive/analysis cycle; separating analysis-only work is future work.
No source can evict valid recordings belonging to another source.

One attempted batch per controller tick; ordinary queued jobs and existing
radio ASR retain priority. Rotation and global cadence derive from persisted
per-source reservation timestamps, so restarting the daemon does not reset
fairness. Source failures block their own reservation until explicit local
recovery; other authorized sources remain eligible. A crashed child retains
the existing worker lease protection. The plan is reread during execution;
a changed or missing plan stops the parent-owned child.

The private daemon status contains a plan binding and one
`synthesis-source-<SHA256>.json` per source configuration path, with the
existing aggregate counters and no audio or transcript contents. A plan
change requires inspecting and archiving the plan binding while stopped.
Keep each source reservation; do not rename a source config to bypass a
blocked reservation. Switching from/to a single-source schedule requires
inspecting and archiving the previous mode's binding/status explicitly.
Expired or revoked queues still require the independent retention maintenance
described in [private discovery review](synthesis-pending.md). Gathered
regions remain provisional; balancing attempts does not prove coverage of
speakers, accents, phonemes or usable training hours.

## Validation

Run `python -m pytest tests/test_synthesis_collection_plan.py
tests/test_synthesis_schedule.py tests/test_synthesis_pending.py
tests/test_synthesis_daemon.py` on the host. The new tests exercise persisted
region rotation, global pacing, full queue backpressure, future/revoked
grants, isolated failures, path separation and changed config/mode guards.
They use synthetic source configs and mocked capture subprocess execution.
Real radio throughput, actual permissions, source availability, model
qualification and approved corpus coverage remain host-side tasks.
