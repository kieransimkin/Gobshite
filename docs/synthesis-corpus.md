# Context-rich speech corpus for SonicMoves

Gobshite owns collection, review and the model-independent corpus handoff;
StemLab owns reusable acoustic analysis; SonicMoves owns speech synthesis
training and inference. This host-local Python library implements a private
SQLite synthesis registry and an export contract. It does not start collection,
training or a remote API. Real held-out qualification is still required.

## Context is part of the recording

Every candidate stores original decoded PCM16, native rate/channels and exact
source/session/core/clip frames; source PCM, clip PCM, observation, review,
proposal, qualification and extraction policy hashes. The capture origin is
mandatory, even if some programme metadata is unknown. Keep the actual source
receipt and supporting rights evidence securely on the collection host.

The bounded `sample_native` collector now emits a `gobshite.synthesis-capture.v1`
receipt via the optional `on_capture` callback before any `on_block` callbacks,
and returns the same receipt in its summary. It includes catalogue source ID,
station/public stream reference, optional operator programme label, candidate
regional leads, local-studio evidence when known, receive times, decoded clock,
compressed/native audio hashes and a permission-document hash. Persist the
receipt privately if required for audit. `context_from_capture(receipt, block)`
checks session/clock and derives the common context for each block, with the
canonical `synthesis_qualification.digest(receipt)` as capture receipt identity.
Use that digest in the grant; append additional reviewed or classifier claims
before staging. No inferred programme or on-air time is invented. This is a
bounded sample adapter, not automatic enrichment from every legacy source.

Supply origin and open-ended, evidence-labelled claims at staging. For example:

```json
{
  "origin": {
    "source_id": "example-station",
    "source_kind": "radio",
    "publisher": "Example station",
    "reference": "https://example.invalid/programmes/example",
    "received_utc": "2026-12-28T04:00:00Z",
    "capture_receipt_sha256": "<actual SHA-256 of capture receipt>"
  },
  "claims": [
    {"field":"programme", "value":"Local morning interview", "status":"publisher-reported",
     "evidence":{"reference":"Publisher programme listing", "sha256":null}, "interval":null},
    {"field":"topic", "value":"Local transport", "status":"model-hypothesis",
     "evidence":{"reference":"Pinned content classifier receipt", "sha256":null}, "interval":null},
    {"field":"broadcast_utc", "value":null, "status":"unknown",
     "evidence":{"reference":"Not established", "sha256":null}, "interval":null}
  ]
}
```

Replace all example values with actual evidence. Capture time is local receipt
information, not proof of on-air time. `reference` can be a public URL without
credentials/query/fragment or a stable catalogue reference. Claims use
`publisher-reported`, `operator-reported`, `human-reviewed`, `model-hypothesis`
or `unknown` (null value). `interval` is either null (shared programme/source
context) or a half-open native-frame range within the block. Only timed claims
fully inside the clip are carried forward. Add as much relevant authorised
context as is available: programme/episode, public source URL, receiving
method, broadcast schedule, studio/region, language, source type, conversation
participants' pseudonymous roles, topic, scene/content description, speaking
register, delivery, emotion hypotheses, background sounds, regional idioms,
transcript corrections, pronunciation and acoustic observations. Preserve
conflicting observations as separate claims; do not silently collapse a model
hypothesis into a fact. Never include credentials, private stream URLs, voice
embeddings, unconsented identifying data or unnecessary neighbouring speech.
A privacy reviewer must check free-form claims and evidence references before
approval; schema validation cannot detect all sensitive content.

The registry automatically includes relevant existing detector observations:
ASR word hypotheses, phone alternatives and their intervals, pitch, speech/music,
anonymous speaker activity, DNSMOS and native waveform measurements, their
provider provenance and lexicon/request metadata. Only complete contained
ASR/phone words and in-range pitch frames are retained. Overlapping acoustic
measurement windows keep their original ranges (including external context);
never reinterpret them as measurements of the exact slice. Missing providers
remain null. Independently reviewed candidate word/phone evidence and quality
intervals are kept separately from raw detector output. Corrected transcripts
are final human-review text; old timings are not attached to changed text.

## Host-local registry lifecycle

Use a dedicated private local directory with restricted access and sufficient
disk space. `Corpus` uses schema version 1, SQLite transactions and exact PCM
hash deduplication. No entire broadcast archive is stored. `grant` requires
three separate operator-attested retention, synthesis and speaker-consent
proofs, an expiry, exact block and group digest, capture receipt and pseudonym.
Only their evidence hashes are exported; original permission documentation
stays private. A capture or ASR grant is not a synthesis grant. This is not an
independent legal or consent verification service. No anonymous model cluster
is automatically mapped to a consented person.

```python
from gobshite.synthesis_corpus import Corpus, CHECKS

corpus = Corpus(private_dir / 'speech-corpus.sqlite')  # absolute path
# Exact source/consent binding, not a generic station-wide grant.
grant = corpus.grant(
    source_pcm_sha256=block.pcm_sha256, group_sha256=source_group_digest,
    speaker=reviewed_speaker_pseudonym, capture_receipt_sha256=capture_digest,
    retention_evidence=retention_documentation,
    synthesis_evidence=synthesis_licence_documentation,
    speaker_consent_evidence=speaker_consent_documentation,
    expires_utc=expiry_iso8601,
)
ids = corpus.stage(block, observation, independent_review,
    pipeline_sha256=pinned_policy, qualification_report=heldout_report,
    qualification_sha256=pinned_qualification, group_sha256=source_group_digest,
    grant_id=grant, context=capture_context)
# Stage recomputes the actual qualified proposal and stages pending slices only.
for clip_id in corpus.pending():
    record, native_pcm = corpus.inspect_pending(clip_id)
    # Host reviewer listens and inspects original context, then supplies decisions.
    # Never auto-fill the checklist: each item is an explicit reviewed decision.
    corpus.review(clip_id, decision=review_decision, speaker=reviewed_speaker_pseudonym,
        dialect=reviewed_dialect, transcript=verbatim_reviewed_transcript,
        context=reviewed_additional_claims, checks=completed_human_checklist,
        evidence=human_review_documentation,
        review_effort_seconds=active_final_review_seconds)  # None if unknown
```

Approval requires every named `CHECKS` item, including whole-clip listening,
exact speaker attribution, transcript, audio quality, context, privacy, current
synthesis rights and split independence. A block with multiple proposed
speaker clusters is refused; use separately attributed single-speaker blocks.
An exact duplicate with unchanged provenance is idempotent; changed provenance
fails explicitly. Reviews are final in this initial API. Revoke a grant to
block future use; correction/replacement and deletion/retention-expiry purge
workflows are subsequent milestones. Revocation does not delete audio or
previous exports, so the operator must enforce deletion obligations and notify
consumers. Pending inspection requires live rights. No near-duplicate or
speaker/source identity detector is introduced. Reviewers must assign related
sources, programmes and speakers to independent groups and exclude held-out
material, including near-duplicates. The qualification gate checks exact
block and group hashes, not acoustic similarity.

## Versioned handoff

```python
result = corpus.export(fresh_export_dir, reviewed_approved_ids,
    qualification_report=heldout_report, qualification_sha256=pinned_qualification)
# Independently retain the returned manifest SHA-256. SonicMoves must recheck
# the live registry and the original qualification before each consumption.
corpus.revalidate(fresh_export_dir, expected_manifest_sha256=result['manifest_sha256'],
    qualification_report=heldout_report, qualification_sha256=pinned_qualification)
```

The `gobshite.sonicmoves-corpus.v1` manifest contains one entry per clip with
native lossless WAV, WAV and PCM hashes, full provenance, context claims,
relevant acoustic evidence, approval/rights records and a `train-candidate`
split label. The registry holds a transaction while verifying/exporting and
writes `manifest.json` last; a crash before the manifest leaves an incomplete
folder that must not be consumed. No overwrite. Export is limited to 500
explicit approved clip IDs and a bounded manifest size. No validation or test
split is generated: SonicMoves must use separately reviewed held-out sources.
The manifest is not a grant to train (`training_authorized` remains false).
Revalidation checks the pinned manifest, live qualification, review and grant,
exact native WAV PCM and format; revoked or expired permissions block old
exports. This requires access to the originating private registry and pinned
qualification. Revalidation is a point-in-time check, not a perpetual lease;
SonicMoves must implement the consumer-side policy and revocation handling.
Do not share private corpus artifacts publicly. No SonicMoves code is changed
by this patch.

## Tests and remaining work

`python -m pytest tests/test_synthesis_corpus.py tests/test_synthesis_qualification.py`
exercises synthetic source and context bindings, native WAV round-trip,
review approval, restart/idempotence, held-out exclusion, rights revocation,
context scope, and tampered export rejection. No real radio content or
acoustic model qualification is claimed. Continuous permissioned capture,
additional source-metadata enrichment and legacy capture adapters, collection scheduling, retention purge,
near-duplicate detection and a SonicMoves consumer remain to be implemented.

## Optional recording-reuse audit and screened export

See [recording reuse screening](synthesis-recording-reuse.md). The opt-in
screened handoff binds an exact export cohort to a private audit of all pinned
held-out recordings and a supplied comparison cohort. It delegates audio DSP
to StemLab. Suspected reuse blocks screened export, and inconclusive pairs
need independent human review. Existing unscreened exports remain compatible;
this does not establish independence or replace real qualification.

## Separate non-commercial research registry

See [purpose-restricted speech research corpus](synthesis-research-corpus.md)
for the opt-in version-2 registry and distinct research-only manifest. The
ordinary version-1 registry and handoff remain unchanged.


### Recording final-review effort

The ordinary `Corpus.review` method accepts `review_effort_seconds`, the
reviewer's reported active final-review time in seconds (positive, at most
86,400). It is preserved with the final immutable decision, labelled
`reviewer-reported-active-seconds`. Report only actual active review effort;
exclude waiting and interruptions. Existing review callers and legacy records
remain compatible and have unknown effort when the value is absent. The
recorded decision timestamp supports a separate receipt-to-decision latency.
Neither opening a clip nor the wall-clock interval before its approval is a
valid measure of active work. No automatic human activity timer or additional
reviewer identity is introduced. This metadata is part of the private review
record and private export; no training or disclosure permission changes.
