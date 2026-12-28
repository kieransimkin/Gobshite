# Scheduled native synthesis discovery

Gobshite's daemon can run periodic, bounded **discovery** on the ordinary
idle job worker. StemLab supplies the acoustic analysis; SonicMoves owns
speech-synthesis training. No schedule is enabled by default and no new
remote operation or command is exposed. This stage measures how much
speech-like material the authorized stream contains. By default it does not
retain audio. An explicit optional private discovery queue can retain
provisional regions; raw event scores never establish approved utterances.

## Trusted local configuration

Install the existing `synthesis-stream` and `radio` extras and provision the
pinned local StemLab speech-event snapshot and FFmpeg. Prepare a current
private stream grant as described in [continuous stream reception](synthesis-continuous-stream.md)
and the existing `radio_speech` configuration. Independently pin the canonical
JSON digests (`synthesis_qualification.digest`) of both records, and the model
fingerprint returned by `radio_speech.load_config` during reviewed setup.
Do not generate new trusted pins automatically from changed inputs.

Set `GOBSHITE_SYNTHESIS_SCHEDULE` to the absolute, canonical filename of a
private configuration with the following shape. The placeholders must be
replaced with actual values from the local host; no example source or model
is activated automatically.

```json
{
  "schema": "gobshite.synthesis-schedule.v1",
  "permission": "/private/speech/collection-grant.json",
  "permission_sha256": "<canonical grant digest>",
  "event_config": "/private/speech/speech-events.json",
  "event_config_sha256": "<canonical event configuration digest>",
  "event_model_fingerprint": "<reviewed model fingerprint>",
  "scratch_root": "/private/speech-scratch",
  "device": "cpu",
  "interval_seconds": 900,
  "max_seconds": 120,
  "timeout_seconds": 240,
  "max_connections": 2,
  "max_blocks": 10,
  "max_bytes": 16777216,
  "core_seconds": 20,
  "context_seconds": 2,
  "min_speech_score": 0.9,
  "max_music_score": 0.05
}
```

Use actual native Windows paths on Windows. The configuration, grant, event
configuration, model directory, and scratch must be outside the API-visible
daemon workspace. Scratch must be a separate private existing directory,
not a parent or child of any of those inputs. Use restricted host-local
permissions, sufficient disk space, and no symlink/junction aliases. The
schedule cadence is 15 minutes to one day, receive time 30–300 seconds,
subprocess deadline 60–900 seconds (at least receive duration plus 30 seconds),
1–3 connections, 1–30 complete blocks, up to 128 MiB compressed input,
3–25-second cores and 1–5 seconds context. The decoder's own native bounds
still apply. No URL, arbitrary executable or model path is accepted through
the daemon's remote API.

Start/restart the daemon normally with the explicitly set environment
variable. The grant fixes the station, direct stream, programme and allowed
UTC window. A future grant waits; an expired, missing, changed or revoked
grant blocks. The daemon validates before reserving and releasing its resident
model, and the child validates again before model loading/connection. Both
parent and child re-read the pinned schedule, event config and grant while
working. The existing pinned HTTPS receiver still checks grants at every read
and block delivery. The event model fingerprint is checked by the existing
resident StemLab provider before and after inference. These are local
operator attestations, not independent legal verification.

## Worker lifecycle and output

Ordinary queued jobs and the existing radio ASR schedule retain precedence.
At an idle boundary the schedule reserves `synthesis-schedule.json` in the
private `.gobshite` state directory before launching one isolated child.
The child holds the same `worker.lock` as other resource-intensive jobs and
reuses one event model during its bounded capture. The parent monitors the
child, emits elapsed-time progress, checks the grant and stops its owned
child on deadline, revocation or daemon shutdown. No implicit model download,
no arbitrary process termination, no additional remote service. The child
receives no daemon API token and its stdout/stderr are suppressed to avoid
private model output reaching job logs. Parent-owned temporary directories
are preflighted and cleaned after the child finishes or is killed. An abrupt
parent/host crash can leave private temporary WAVs; inspect and remove only
the owned `.synthesis-analysis-*` directory after confirming the worker is
stopped, subject to the retention grant. A surviving worker holds its lease.

The local status contains only cadence, timestamps, configuration digest,
state, fixed aggregate counts, and error types. The worker checks complete
speech/music/singing event coverage and counts the intersection of passing
windows with disjoint native cores; shared context is never double-counted.
The thresholds are exploratory raw event scores, not calibrated probabilities,
verified speech durations, utterance boundaries or an overlap detector. The
status reports screened blocks/seconds, speech-event blocks/seconds, received
bytes, epochs, connections, clock resets, interruptions and discarded tail
seconds. `retained_clips` is zero in the default counts-only mode, or the
number of new provisional rows written during an explicitly opted-in run.
`training_authorized` is always false.

Successful bounded runs wait until the next persisted due time. A failed or
uncertain running reservation does not automatically replay; an operator must
inspect, then archive the status while the daemon and child are stopped before
explicitly restarting. Config changes likewise require explicit recovery;
never alter a status to bypass a grant. Unsetting the environment variable and
restarting disables the schedule. This does not cancel or change legacy ASR
schedules. Shutdown during a discovery run stops the owned child instead of
waiting for the full receive interval.

## Optional bounded discovery retention

See [private discovery review queue](synthesis-pending.md) for the optional
`retention` object, local inspection, storage budgets and deletion. It preserves
only provisional passing native-core regions, not a permanent broadcast archive.
Independent alignment, qualified selection, synthesis rights, speaker consent
and corpus review remain separate. It does not yet capture vocal flourishes
or enrich semantic programme metadata.

## Tests

Run `python -m pytest tests/test_synthesis_schedule.py tests/test_synthesis_daemon.py`
with the existing stream and corpus tests. The targeted schedule tests use
synthetic event/receiver responses and simulated child lifecycle; the daemon
wiring test uses a fake schedule. No live network reception, actual model
inference or runtime throughput is established by those tests. The optional
PyAV codec test is separate. Full platform CI and an explicitly authorized
host run are prerequisites for operational deployment.

## Optional full analysis

After enabling the private discovery queue, the optional `analysis` object runs
a bounded full shared StemLab analysis batch on the same daemon child. See
[scheduled full analysis](synthesis-analysis-queue.md) for pinned model/runtime
configuration, receipt storage, expiry, and the local review handoff.

## Multiple regional sources

Use the alternative host-local `GOBSHITE_SYNTHESIS_COLLECTION_PLAN` to rotate
independently permissioned sources while preserving each queue and cadence.
See [multi-source regional collection](synthesis-collection-plan.md).
