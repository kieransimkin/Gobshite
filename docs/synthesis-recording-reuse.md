# Recording reuse screen before the SonicMoves handoff

The original source/group and exact PCM checks remain mandatory. A rebroadcast,
trimmed excerpt, gain change, stereo conversion or recompression can change a
PCM hash without changing the underlying recording. Gobshite's optional local
`gobshite.synthesis_duplicates.audit` compares audio content via the versioned
`stemlab.recording_fingerprint` API. It does not implement a separate audio
analysis engine, identify speakers, train models or persist spectral features.
The API requires a new official StemLab release with this capability.

The audit compares all pairs among the explicit target IDs, each target against
explicit existing corpus reference IDs, and each target against **every** block
of the independently held-out qualification cohort. Reference IDs must include
all relevant retained corpus clips; for a large registry, use smaller batches
and explicitly maintain cross-batch review. This is not a global index or an
unbounded scan. Limits are 32 targets, 200 corpus references and 2,500 pairwise
comparisons per call. Grant status, immutable native PCM/metadata and the pinned
qualification are checked at scan start and end. Long scans emit progress;
SQLite writer transactions are not held throughout FFT comparisons.

Keep an operator-reviewed evaluation inventory in a private directory with the
original native WAV blocks. Exact schema (example placeholders, not actual
evaluation data):

```json
{
  "schema": "gobshite.synthesis-reuse-heldout.v1",
  "qualification_sha256": "<independently pinned qualification digest>",
  "cases": [
    {"audio":"block.wav", "pcm_sha256":"<native PCM digest>",
     "group_sha256":"<source group digest>", "rate":24000, "channels":1}
  ]
}
```

Include every case from the qualification outcomes, not only usable examples.
Relative local paths must stay inside the inventory directory; no symlinks or
junctions in the relative path. WAVs must match exact native PCM hashes and
declared native format. The operator must retain separate evaluation rights and
independently verify the native format, as the qualification outcome binds PCM
bytes but not the complete WAV header. The inventory bytes are hashed.

```python
from gobshite.synthesis_duplicates import audit
from gobshite.synthesis_qualification import digest

screen = audit(corpus, selected_ids, comparison_ids, private_eval_inventory,
    qualification_report=heldout_report, qualification_sha256=pinned_qualification)
# Preserve this private report atomically; inspect and pin its digest separately.
# A suspected match blocks the screened export, pending actual resolution.
# If comparisons are inconclusive, independently review every such pair and
# supply documented evidence (omit this argument when there are no such pairs).
result = corpus.export(fresh_export_directory, selected_ids,
    qualification_report=heldout_report, qualification_sha256=pinned_qualification,
    reuse_audit=screen, reuse_audit_sha256=digest(screen),
    inconclusive_review_evidence=independent_review_documentation_or_none)
```

The report retains exact target/reference IDs and hashes, the inventory and
qualification identity, comparison counts, approximate matching offsets and
status for suspected or inconclusive comparisons. It stores no source audio,
transcript or voiceprints. No-match-detected does not prove independence;
short, quiet or insufficiently informative audio is inconclusive. The threshold
is experimental, not qualified on radio speech. Suspected matches need listening
and source reconciliation: remove duplicate selections, or resolve the held-out
conflict and requalify an independent split. Do not change the threshold based
on the held-out set. No automatic deletion, mutation, approval or reassignment.

Screened manifests retain the pinned audit digest, comparison counts, scope,
held-out inventory hash, and a hash of any required inconclusive-review evidence.
SonicMoves must supply the same report, independent pin and evidence to
`Corpus.revalidate`, in addition to the existing pinned manifest/qualification
and live rights checks. The report is a private operator-owned audit, not a
signature or an independence certification. Screened export is opt-in; existing
unscreened exports remain valid under the previous contract, not marked screened.
A registry-wide index, real speech qualification, automatic collection and
retention/deletion remain subsequent work.

Run `python -m pytest tests/test_synthesis_duplicates.py tests/test_synthesis_corpus.py`.
Tests cover inventory completeness, exact PCM verification, pinned export and
revalidation, revocation, suspected reuse and inconclusive decisions using
synthetic fixtures. See StemLab's recording-fingerprint tests for actual
numerical and local FFmpeg codec checks. No real broadcasts are used in tests.
