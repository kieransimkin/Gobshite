# Purpose-restricted regional speech research corpus

This is an opt-in, local-only pathway for non-commercial research, not a
general licence or a decision that any particular recording is eligible.
See the [source investigation worklist](synthesis-source-worklist.md) for the
research-use assessment. It keeps documented exceptions distinct from licensed
material and preserves the existing quality, attribution, privacy, consent,
qualification, and review gates. Actual synthesis training belongs to SonicMoves.

## Isolate the registry

```python
from gobshite.synthesis_corpus import Corpus, RESEARCH_PURPOSE

corpus = Corpus(private_dir / "research-synthesis.sqlite", research_only=True)
```

Use a fresh private SQLite file. This uses registry version 2; the ordinary
registry remains version 1 and rejects opening a research registry. No
in-place migration, conversion, mixed grant mode or automatic import is
implemented. Old Gobshite versions reject the new database version.
Keep the private reviewed source evidence separate from exports.

## Record a documented research basis

Use real, independently reviewed evidence specific to the source recording
and the actual operations proposed. These variable names are placeholders,
not permissions or default legal conclusions:

```python
basis = {
    "purpose": RESEARCH_PURPOSE,
    "jurisdiction": applicable_jurisdiction,
    "legal_provision": applicable_provision,
    "reviewer": reviewer_attestation,
    "review_until_utc": review_expiry,
    "source_pcm_sha256": block.pcm_sha256,
    "capture_receipt_sha256": capture_digest,
    "group_sha256": source_group_digest,
    "commercial_use": False,
    "public_redistribution": False,
    "evidence": {
        "lawful_access": reviewed_access_evidence,
        "source_and_acknowledgement": source_and_acknowledgement_record,
        "legal_assessment": reviewed_exception_assessment,
        "privacy": reviewed_privacy_basis,
        "retention": reviewed_retention_basis_and_limits,
        "synthesis": reviewed_noncommercial_synthesis_research_basis,
        "transfer_restrictions": reviewed_internal_transfer_restrictions,
    },
}
grant_id = corpus.grant_research(
    source_pcm_sha256=block.pcm_sha256,
    group_sha256=source_group_digest,
    speaker=reviewed_speaker_pseudonym,
    capture_receipt_sha256=capture_digest,
    research_basis=basis,
    speaker_consent_evidence=separately_reviewed_speaker_consent,
    expires_utc=grant_expiry,
)
```

Grant expiry must not exceed review expiry. The evidence strings and reviewer
attestation are hashed, not exported; use public, non-sensitive labels for
jurisdiction and legal provision. Keep the full input and referenced
documents privately, with the actual applicable retention/deletion policy.
Schema checks do not determine whether copyright exceptions, lawful access,
privacy or consent requirements are satisfied. Non-commercial intent by
itself is insufficient. The new grant cannot be created in the ordinary
registry, nor can ordinary grants be created in this registry.

Use the existing qualified staging, independent listening review,
optional recording-reuse screening, export and revalidation methods.
The resulting manifest is `gobshite.sonicmoves-research-corpus.v1`,
with an explicit non-commercial research purpose, commercial use and public
redistribution forbidden, and training_authorized=false. It contains only
reviewed clips and the digest-bound research basis, not the private proof
text. Both the exact manifest hash and the originating research registry
are required for live revalidation. The ordinary v1 corpus consumer must
reject this distinct format. A compatible SonicMoves research consumer must
check purpose, all restrictions, live revalidation, split independence and
research scope before any use; it must not export models or data for other
purposes. This patch does not implement that consumer.

Capture and scheduled discovery still use the existing source-specific
collection grants. No watcher is enabled, no corpus is created on a host,
no media is collected, and no training is started. This is the host-local
registry contract only; scheduler provisioning and a separately reviewed
SonicMoves importer remain future work. Revocation/expiry blocks
revalidation but does not automatically delete existing copies or models.

## Validation

```sh
python -m pytest tests/test_synthesis_research_corpus.py tests/test_synthesis_corpus.py
```

Synthetic tests cover registry separation, distinct manifest, private evidence
hashing, manifest restriction tampering, revocation, missing or weak evidence,
mismatched source/group/capture hashes and expired review. No real source,
legal adjudication, model or training qualification is claimed.


## Approved corpus coverage and review feedback

Use the same validated linguistic target inventory as the collection planner.
The host-local coverage scan counts current, independently approved research
clips under one exact qualification pin. It reuses the corpus export checks,
including PCM integrity, grant validity, review and held-out exclusion.

```python
from gobshite.synthesis_research_coverage import measure
from gobshite.synthesis_research_worklist import build

targets = inventory_report["linguistic_targets"]
coverage = measure(research_corpus, targets,
    qualification_report=heldout_report,
    qualification_sha256=pinned_qualification)

worklist = build(private_collection_plan, daemon_state_directory, targets,
    research_corpus=research_corpus,
    qualification_report=heldout_report,
    qualification_sha256=pinned_qualification)
```

Reviewed dialect identifiers map to the existing bundled regional profiles;
unknown and out-of-inventory regions are reported as unassigned. Approved
native duration and clip counts are separate from feature counts. Phrase
matches use the corrected human-reviewed transcript, not ASR hypotheses.
Phone and pitch matches use the existing bounded linguistic matcher on the
clip-scoped acoustic observations and remain provisional, even in approved
clips. No independent phonetic truth, identity, speaker balance or verified
accent accuracy is inferred from these counts.

Revoked/expired grants and other qualifications are reported separately.
Pending or rejected clips never count. Each scan reads at most 500 approved
rows and 128 MiB of PCM plus clip/review metadata. It checks approved PCM
integrity but does not copy or export audio, run inference, or expose
transcripts, speaker aliases or per-clip IDs in its report. Bounds may
truncate the result. The optional worklist feedback accepts only complete,
single-qualification reports and subtracts their counts from review target
quotas before adding provisional discovery matches. The default worklist
without a research corpus is unchanged. Live grants and the collection
plan are checked during the scan; these are point-in-time counts, not a
training authorization or a persistent lease.

This is the local review feedback step, not yet a daemon source-ranking
change. Larger/multi-qualification corpus coverage needs an incremental
validated inventory before scheduler integration.

Tests: `python -m pytest tests/test_synthesis_research_coverage.py
tests/test_synthesis_research_worklist.py`. Synthetic fixtures only; no
actual speech model or live capture qualification.


## Incremental coverage index for larger research corpora

For corpora beyond a single bounded scan, explicitly initialize the local
index. Back up the private registry first and stop any older Gobshite
processes before migration. Research registry version 2 is migrated
transactionally to version 3; ordinary registries are unchanged. Older
Gobshite releases cannot open version 3. The migration adds only derived
coverage tables and invalidation triggers, not another copy of the audio.

```python
from gobshite import synthesis_coverage_index as index

options = dict(qualification_report=heldout_report,
               qualification_sha256=pinned_qualification)
index.initialize(research_corpus, targets, **options)
# Run one bounded batch during each local maintenance opportunity.
progress = index.refresh(research_corpus, targets, limit=32, **options)
report = index.report(research_corpus, targets, **options)
```

Each refresh processes at most 128 uncached approved rows and 128 MiB of
input (default 32 rows). It reuses the existing export validation gate
for each live clip of the pinned qualification. Once indexed, a clip
does not need to be rehashed merely to calculate coverage. SQLite triggers
invalidate affected entries on clip/grant updates; foreign-key cascades
remove entries on deletion. Expired grants are excluded at report time
without needing to reopen audio. Revoked grants invalidate entries, which
the next refresh can classify as stale. No raw audio, transcripts or
speaker aliases are duplicated in the index. It is private derived state,
not independent evidence against a malicious database writer.

Reports explicitly indicate unindexed approved rows. Do not use a partial
report as a complete corpus baseline. The index is pinned to one
qualification, linguistic inventory and regional profile set; other
qualifications are reported separately. To change these pins, explicitly
call `index.reset(research_corpus, targets, **options)` and rebuild in
batches. Reset clears only derived coverage counts. Reports aggregate the
compact index and do not reopen audio; fresh export and training admission
still require the normal full validation.

Use `build(..., research_corpus=research_corpus, use_coverage_index=True,
**options)` to seed the existing review worklist from the complete index.
This does not yet change the daemon's automatic source selection. Multi-
qualification indexing and scheduler integration remain follow-up work.

Tests: `python -m pytest tests/test_synthesis_coverage_index.py
tests/test_synthesis_research_coverage.py tests/test_synthesis_research_corpus.py`.
