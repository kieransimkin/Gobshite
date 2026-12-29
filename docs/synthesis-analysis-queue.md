# Scheduled full acoustic analysis of discovery clips

Gobshite can optionally run full shared StemLab analysis after each bounded
native discovery run, inside the existing isolated daemon child and resource
lease. No new service, remote endpoint, model download, automatic approval
or synthesis training is introduced. SonicMoves owns synthesis training.

## Opt in

Keep the existing `GOBSHITE_SYNTHESIS_SCHEDULE` settings and explicitly
authorized `retention` object. Add the optional `analysis` object shown
below. Use actual local canonical paths, independently reviewed SHA-256
pins and installed runtime versions, not the illustrative placeholders.

```json
{
  "analysis": {
    "batch_limit": 2,
    "asr": {
      "model": "/private/models/asr",
      "expected_fingerprint": "<snapshot digest>"
    },
    "diarizer": {
      "segmentation": "/private/models/segmentation.onnx",
      "embedding": "/private/models/embedding.onnx",
      "segmentation_sha256": "<file digest>",
      "embedding_sha256": "<file digest>",
      "runtime_version": "<sherpa-onnx version>"
    },
    "quality": {
      "model_path": "/private/models/sig_bak_ovr.onnx",
      "model_sha256": "<file digest>",
      "runtime_version": "<onnxruntime version>"
    },
    "phones": {
      "path": "/private/models/phones",
      "expected_fingerprint": "<snapshot digest>",
      "transformers_version": "<transformers version>",
      "torch_version": "<torch version>"
    },
    "lexicon": "/private/lexicon.json",
    "lexicon_sha256": "<exact file digest>",
    "runtime_versions": {
      "danceflow-stemlab": "<installed release>",
      "faster-whisper": "<installed version>",
      "ctranslate2": "<installed version>",
      "swift-f0": "<installed version>",
      "torch": "<installed version>",
      "transformers": "<installed version>",
      "sherpa-onnx": "<installed version>",
      "onnxruntime": "<installed version>"
    }
  }
}
```

Provision a released StemLab with the speech, speech-events,
speech-diarization, speech-quality, speech-phones and evidence-pitch APIs.
Earlier releases without those APIs cannot run this feature. Use the shared
provider-specific snapshot helpers for ASR/phone pins and the existing
event-model fingerprint. Use only independently provisioned local checkpoints.
The schedule's existing CPU/CUDA choice applies to ASR, events and phones;
diarization and DNSMOS remain CPU. The batch uses one instance of each provider
where supported, although the existing ASR adapter still loads on each call.
Keep models/lexicon outside the workspace, scratch and discovery directory.
The child deadline covers capture **and** analysis; size the batch and timeout
for measured host throughput. A short clip may lack complete DNSMOS context;
missing phone hypotheses or poor ASR timing remain explicit unverified evidence.

## Lifecycle

After reception, the child processes the oldest-expiring unanalysed regions
(up to 1–5 per run), reuses the event provider, and stores source-bound
observations for ASR, phones, pitch, quality, speaker activity and waveform.
The receipt binds the exact discovery ID, original grant digest, original
expiry and canonical **entire schedule configuration** digest. Runtime
versions and lexicon bytes are checked before and after analysis; the
existing provider pins check model identity. This receipt does not establish
independent alignment, calibrated quality, actual speaker identity or a
qualified extraction policy. Only aggregate `analysed_clips` reaches daemon
status. The existing capture/retention paths work unchanged if analysis is
omitted. Configuration changes require the normal explicit stopped-worker
status recovery. A different analysis policy does not silently overwrite old
receipts. Process the old rows with their original policy or explicitly
discard them.

Discovery SQLite schema v1 migrates transactionally to v2 with a child
analysis table. No audio or discovery ID is rewritten. The existing logical
storage budget includes the analysis JSON as well as native PCM and discovery
metadata; each receipt is capped at 4 MiB. Leave budget headroom for analysis.
If the budget is exhausted the batch blocks instead of evicting valid data.
The scheduler uses its existing fail-closed reservation, timeout and
shutdown behavior; successful individual receipts remain committed if a
later item fails. Inspect the private registry before recovering a blocked
schedule. Expiry, explicit deletion or successful transfer cascades to the
analysis receipt in the same discovery transaction. Existing limitations on
physical erasure and stopped-service maintenance still apply.

## Local review

```python
from gobshite.synthesis_analysis_queue import inspect
from gobshite.synthesis_handoff import transfer

receipt = inspect(queue, clip_id, expected_policy=pinned_schedule_digest)
observation = receipt["observation"]
# Review this evidence and the native PCM independently. Use the actual
# held-out qualified extraction policy and separately consented corpus grant.
ids = transfer(queue, clip_id, corpus, observation, independent_review,
    pipeline_sha256=pinned_extraction_policy,
    qualification_report=heldout_report, qualification_sha256=pinned_qualification,
    group_sha256=reviewed_group, grant_id=explicit_synthesis_grant)
```

The schedule digest and independently qualified extraction policy digest are
different identities; the caller must freeze and document their relationship.
No automatic review or consent is implied. Tests use synthetic provider
responses and real SQLite transactions, not live model qualification.
Run `python -m pytest tests/test_synthesis_analysis_queue.py` with the
discovery, handoff, scheduler, stream and corpus tests.


## Research-only promotion of scheduled receipts

For the [separate research corpus](synthesis-research-corpus.md), use the
stored receipt directly rather than rerunning models. The existing scheduler
continues collecting and analysing under its source-specific grant; it never
creates research grants or approves clips.

```python
from gobshite.synthesis_handoff import transfer_research
from gobshite.synthesis_qualification import digest

receipt = inspect(queue, clip_id, expected_policy=pinned_schedule_digest)
# Record the exact receipt hash during independent review, not at promotion.
reviewed_receipt_sha256 = digest(receipt)
# Independently review this observation and native PCM, then obtain the
# separately adjudicated exact-source research grant (see research corpus docs).
ids = transfer_research(queue, clip_id, research_corpus, independent_review,
    expected_analysis_policy=pinned_schedule_digest,
    expected_analysis_sha256=reviewed_receipt_sha256,
    pipeline_sha256=pinned_extraction_policy,
    qualification_report=heldout_report, qualification_sha256=pinned_qualification,
    group_sha256=reviewed_group, grant_id=explicit_research_grant)
```

The handoff verifies the stored analysis, original expiry, live collection
grant, native PCM, receipt and schedule pins within the locked discovery
transaction. Qualified selection and independent review remain mandatory.
The resulting pending corpus record contains the scheduled receipt, policy
and observation digests in `scheduled_analysis`; it does not duplicate the
full uncropped analysis or adjacent transcripts. The research-only registry
and its manifest remain separate from ordinary training.

A successful stage removes the discovery row and its analysis receipt; an
empty or failed stage does not. Retrying after interruption between the two
database commits uses the same pins and evidence. No automatic source
activation, grant creation, approval or training is implemented. The new
entry point is host-local and intended to consume the existing scheduler's
output, not to run inside the daemon worker.

Run `python -m pytest tests/test_synthesis_research_handoff.py
tests/test_synthesis_handoff.py tests/test_synthesis_analysis_queue.py
tests/test_synthesis_research_corpus.py`. Synthetic tests cover success,
receipt/policy mismatches, revoked grants, ordinary registry rejection,
cascade deletion and retry. Live provider and host qualification remain separate.


## Regional research review worklist

The local worklist uses the same pinned collection plan and provisional
linguistic targets as adaptive scheduling. It reads existing analysed
metadata, not PCM, and never downloads models or reruns inference.

```python
from gobshite.synthesis_research_worklist import build, save_snapshot

report = build(private_collection_plan, daemon_state_directory,
               inventory_report["linguistic_targets"], limit=32)
pin = save_snapshot(private_review_directory / "review-001.json", report)
```

The shortlist cycles across regions, favouring unmet shortlist target quotas,
rarer observed features, source diversity and earlier expiry within each
region. It includes regions without linguistic hits. These are provisional
matches and coverage of the scanned sample only, not measured deficits in
the approved research corpus or verified regional speech characteristics.
The configured region is a collection target, not a speaker attribution.
The existing scan limit (32 receipts and 8 MiB metadata per source) applies;
shortlist and scan truncation are explicit. A source or plan pin change or
revocation blocks the build; refresh after resolving it. Only target IDs,
receipt and source-grant digests, duration, expiry and priority are retained.

The optional snapshot is a fresh bounded JSON file, never overwritten.
Use dedicated private review storage outside the daemon workspace,
model, configuration, grant, scratch and discovery trees. Keep the
returned digest separately, enforce deletion at the source retention
deadline or earlier revocation, and do not share these internal identifiers.
A snapshot is historical, not live authorization. It is not a grant,
does not record reviewer decisions, and cannot trigger transfer. Refresh
into a new file; review and transfer still use live receipt and research
grant checks as above.

Tests: `python -m pytest tests/test_synthesis_research_worklist.py
tests/test_synthesis_linguistic_coverage.py`. These use synthetic evidence
and an orchestration fixture, not live acoustic model qualification.


## Diversity-aware research review

The normal local review worklist now uses the collection plan's existing
research corpus binding automatically. The same current index and
qualification gate supply both linguistic and diversity baselines. An
explicitly supplied corpus still takes precedence for compatibility.
Missing, incomplete or unavailable plan-bound coverage falls back to
ordinary review; it is not interpreted as zero approved material.

Validated discovery records supply controlled source-kind and whole-clip
context leads. Delivery, conversation-context and recording-conditions
use the categories in the research diversity report. Operator and
publisher reports remain leads; even an existing human-reviewed context
claim does not approve a discovery clip. Model hypotheses and partial
intervals do not supply whole-clip labels. Conflicting reports are marked
conflicting and missing labels are unknown. No free-text annotations,
transcripts, speaker identifiers or additional audio are included.

Within the existing round-robin regional fairness and linguistic priority,
the worklist favours candidates with explicit leads for underrepresented
categories. The exploratory target is the greater of 30 approved seconds
and the mean approved duration per supported category in that dimension.
A selected lead provisionally reduces the next candidate's priority for
the same category; this does not increment actual approved coverage.
The score is a review heuristic, not a quota, a classification result or
permission to promote a candidate. Unknown categories are surfaced as
review fields rather than guessed. If the retained discovery metadata
does not contain explicit context leads, only source-kind diversity
can inform ranking. No extra inference or audio processing is performed.

Each shortlist entry includes controlled context hints when available,
the diversity priority and its reasons, and the three context fields
for the reviewer to confirm. Existing source checks, expiry and receipt
pins still apply.

Tests: `python -m pytest tests/test_synthesis_review_diversity.py
tests/test_synthesis_research_worklist.py tests/test_synthesis_linguistic_coverage.py`.


## Default contextual and acoustic evidence

Live native capture automatically snapshots the existing publisher-backed
station catalogue entry digest, source type and references into the capture
receipt when available. Context preserves the receipt-bound evidence alongside
the original station, programme, studio, received time and native clock.
A configured programme name is an operator report, not verified live broadcast
identity; programme verification remains review-required and broadcast time
unknown. No new network requests, ICY metadata or programme schedule scraping
are introduced. The catalogue describes the source, not necessarily the
specific show, speaker or clip.

The standard candidate worklist additionally derives compact acoustic
descriptors from existing validated retained-region observations:
duration-weighted clipped and zero frame fractions, speech/music/singing
event scores, high-confidence pitch median and central 10th–90th percentile
range in semitones, and aligned-word hypotheses per clip minute. Exact
contiguous waveform/event coverage is required; pitch uses bounded monotonic
frames and a confidence threshold of 0.85. Word rate requires an unflagged
ASR stream with in-core, non-edge, confidence >=0.8 words and single-cluster
diarization evidence for each word. Word rate includes silence in the clip
duration and is not a validated articulation rate.

Missing or inadequate evidence is represented as null, not zero. These
descriptors do not classify emotions, identity, accent, recording environment
or conversational context. They assist a human reviewer; they do not add
confirmed diversity counts or automatically approve clips. No new inference,
audio storage, raw transcripts or free-text metadata are added to the worklist.
The original observations remain in the existing private corpus handoff.

Tests: `python -m pytest tests/test_synthesis_ingestion_evidence.py
tests/test_synthesis_stream.py tests/test_synthesis_linguistic_coverage.py`.
