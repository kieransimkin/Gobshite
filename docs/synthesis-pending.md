# Private discovery review queue

Gobshite's scheduled synthesis discovery is counts-only by default. Opt into
retention only when the pinned stream grant explicitly permits **temporary
retention of candidate speech regions for listening review**, including the
chosen retention period. Collection/retention rights are not voice-synthesis
rights or speaker consent. Do not create a Corpus grant automatically.

Add the optional object below to the existing private schedule JSON (change
values to the actual local authorised limits):

```json
{
  "retention": {
    "directory": "/private/discovery-queue",
    "max_clips": 100,
    "max_bytes": 67108864,
    "ttl_seconds": 86400
  }
}
```

The directory must exist, be private and outside the API-visible daemon
workspace, model/config/grant and scratch trees. It must not alias them or
contain a different registry. The queue is a dedicated `discovery.sqlite`
file, bound to one exact collection grant digest. Changing the schedule
requires the ordinary explicit stopped-worker status recovery; a different
grant needs a separate directory. No new remote daemon operation is exposed.

The queue retains contiguous passing speech-event windows intersected with the
owned native core, 3–25 seconds at native sample rates of at least 24 kHz.
The high rate is only a preliminary requirement, not a bandwidth measurement.
A raw event region may contain overlap, clipped words, background noise or
other unusable material; it is not an aligned utterance. No cut points are
invented to make a region longer. Original PCM16 and channel count are kept.
The record includes the complete capture receipt, original source and clip
frames, PCM hash, event model/thresholds, contextual claims, relevant
acoustic observations and their provenance. Acoustic windows retain the
original measurement scope, and ASR/phone words (if present) are retained
only if fully inside the clip. The current daemon only invokes the event
provider; other observations remain absent. All contextual claims remain
labelled; no inferred identity or verified transcript is manufactured.

`max_clips` is 1–5000 simultaneously retained rows, `max_bytes` is 1 MiB–8 GiB
of logical retained PCM and UTF-8 metadata, and `ttl_seconds` is 60 seconds
through seven days. Expiry is the earlier of the TTL and the stream grant's
expiry. The logical byte budget excludes SQLite page overhead, rollback
journal and filesystem allocation; provision additional private free space.
No automatic eviction of an unexpired clip occurs when capacity is reached.
Exact repeated record IDs are idempotent and do not refresh expiry; different
capture provenance remains distinct for subsequent duplicate screening.
The status stores only aggregate counts, including newly retained rows.
No permanent broadcast archive, corpus approval, export or training occurs.
A failed run may leave already committed pending rows, which remain subject
to the original expiry and permissions. Uncertain schedules do not replay.

## Review and maintenance (local Python only)

```python
from gobshite.synthesis_pending import Pending
from gobshite.synthesis_stream import read_permission

queue = Pending(retention_config,  # the exact retention object above
    permission_provider=lambda: read_permission(private_grant_path),
    permission_sha256=original_pinned_grant_digest)
for clip_id in queue.pending(limit=100):
    record, native_pcm, expires_epoch = queue.inspect(clip_id)
    # Listen in a private host reviewer; do not log or publish raw metadata.
    # After a decision, queue.discard(clip_id) deletes that pending row.
```

Inspect returns exact PCM bytes, an immutable context-bearing record and the
expiry epoch. Access and writes recheck the live exact grant; an expired,
changed, missing or revoked grant blocks access. Expired rows are removed
before staging/inspection/listing and at scheduled idle checks while the
configuration and grant digest can still be validated. After revocation,
configuration removal, service shutdown or a missing grant, the operator must
run local maintenance using the original directory and original pinned digest:
`queue.purge_expired()` removes expired rows; `queue.discard_all()` explicitly
removes all pending rows bound to that grant, even when access is blocked.
Keep an independent deletion process for the period when the daemon is stopped.
Deletion uses SQLite secure-delete in rollback-journal mode, not a guarantee
of physical erasure (backups, crash remnants, filesystem snapshots and review
copies need their own retention policy). Only the dedicated discovery rows are
deleted; the separate Corpus registry and prior exports are unchanged.

There is deliberately no automatic promotion. A reviewer must establish an
appropriate, independently reviewed source/utterance with the original clip
provenance, reanalyse it if necessary, and use the existing qualified Corpus
staging workflow with an active exact-source synthesis grant and consent. The
queue's raw event regions and missing context outside the region cannot prove
independent word boundaries. Do not treat `pending-discovery` as an approved
candidate or pass it directly to SonicMoves. The local [discovery-to-corpus handoff](synthesis-handoff.md) now provides
full shared acoustic analysis and context-preserving transfer into the qualified
pending corpus. Future work includes a dedicated review UI, broader semantic
enrichment, daemon-driven full analysis and periodic near-duplicate screening.

## Tests

`python -m pytest tests/test_synthesis_pending.py tests/test_synthesis_schedule.py`
exercises native slices, context scope, capacity, idempotence, expiry,
revocation, grant/path separation and the opt-in scheduler flow. Synthetic
fixtures are not model accuracy or live stream qualification.
