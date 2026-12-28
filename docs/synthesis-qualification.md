# Held-out synthesis candidate qualification

Gobshite prepares speech corpora. **SonicMoves owns the speech-synthesis model
training and inference runtime.** StemLab supplies reusable analysis only.
Gobshite's existing text and acoustic recognition training are unaffected.

## Independent evidence and evaluation

`gobshite.synthesis_qualification` is a local library for the review-assisted
candidate selector. It does not start any model training, collection job,
remote API, or synthesis worker. It adds a gate to the existing native-clock
selector, not a new acoustic model. The input observation is the exact
`observe()` receipt. A separate reviewer or qualified evidence pipeline must
provide `Turn` and `Quality` values, including independently checked word
bounds and calibrated quality/bandwidth. Raw ASR, DNSMOS, phonetic hypotheses
and spectral observations are not silently converted into those values.

`propose_reviewed(block, observation, review, pipeline_sha256=...)` consumes a
review object with these exact keys:

- `observation_sha256`: canonical JSON digest from `digest(observation)`.
- `pipeline_sha256`: independently frozen digest of the operator's extraction
  configuration (model/runtime pins, preprocessing, reviewer protocol and
  policy). This is an operator-attested identifier; the library does not
  independently derive the full model/runtime identity yet.
- `alignment_evidence`, `quality_evidence`: nonempty documented evidence of
  independent word alignment and calibrated quality assessment.
- `turns`: serialized `Turn` records with `words` (serialized `Word` records;
  phone tuples become lists in JSON).
- `quality`: serialized `Quality` records on the exact native sample clock.

The strict existing selector runs with its duration/coverage/boundary gates and
fixed 60-second budget. An overlapping detected speaker region or high raw
Music/Singing score (above 0.05, an exploratory policy threshold) vetoes a
proposal even if reviewed evidence disagrees. These extra vetoes occur after
ranking; rejected proposals are not automatically replaced. This conservative
choice can lower recall and is part of the policy to evaluate. No-activity
regions are not proof of silence. No automatic independent-alignment or
calibrated-quality provider is introduced by this patch.

`qualify_cases` runs the selector on an iterable of `(block, observation,
review, reference)` items. Freeze review inputs, the reference and the policy
before evaluation. The reference must be independently annotated and must not
be constructed from the candidate output. Reference schema:

- `source`: exact `source(block)` identity, including native PCM hash and clock.
- `label`: `usable`, `music`, `overlap`, `poor-quality`, `incomplete`, or
  `non-speech`. A usable block has one or more complete 3–20 s reference
  intervals; a negative block has none. Mixed blocks with usable passages belong
  in the usable class and must annotate all eligible utterances under the policy.
- `group_sha256`: hash of an independently assigned source/speaker/programme
  group. Assign related and near-duplicate recordings to the same group.
- `review_evidence`, `rights_evidence`: private documentation of independent
  annotation and evaluation permission.
- `reference_intervals`: nonoverlapping native-frame `{start, end, text}` rows
  contained in the block core; empty for negative cases.

Do not use tuning/training sources as held-out cases. The default gates require
30 cases and 10 independent groups per label (at least 180 cases in total),
precision >=95%, recall >=60% both overall and group-balanced, and <=5%
negative-block acceptance both overall and group-balanced for each negative
class. A one-to-one match requires both boundaries within 150 ms and WER <=10%
(case and punctuation normalized, no automatic word substitution). These are
initial engineering targets, not published thresholds or population guarantees.
Record false proposals, missed references, text errors and boundary errors.
The caller retains the actual private source and annotation records; the
qualification receipt stores only counts, digests, labels and metrics.

```python
from gobshite.synthesis_qualification import qualify_cases, digest, propose_qualified

report = qualify_cases(heldout_cases, pipeline_sha256=pinned_pipeline_digest,
                       independence_evidence=independent_split_documentation,
                       progress=private_progress_callback)
# Store the report privately, atomically, without replacing existing evidence.
# Inspect outcomes, review independence and pin the exact report digest.
qualified = propose_qualified(
    new_block, new_observation, independent_review,
    pipeline_sha256=pinned_pipeline_digest,
    qualification_report=report,
    qualification_sha256=digest(report),  # example; pin independently in production
    group_sha256=reviewed_new_source_group_digest,
)
```

The production gate recomputes metrics, requires a passing exact pinned receipt
and refuses exact held-out PCM or group digests. It is not a signature service,
rights verifier or acoustic independence detector. The local host must attest
independence, protect the receipts and pin identities independently; changing
models, thresholds or the review protocol requires new qualification. Source
hashing cannot alone detect near-duplicates. Keep the complete holdout split
out of collection and later training. A successful proposal remains pending;
no training material is approved by these functions.

## SonicMoves handoff

Use a versioned, model-independent corpus manifest and losslessly stored native
WAV/FLAC slices. Each exported approved example must include the clip hash,
source/session and native frame range, actual rate/channels, independently
reviewed verbatim transcript and optional aligned phones/prosody, reviewed
pseudonymous speaker/dialect, explicit synthesis/retention permission and
review provenance, qualification/policy identities, and speaker/source-group
split. Exclude held-out and near-duplicate sources. Revalidate active rights at
export and require SonicMoves to revalidate them before model training. No
original unbounded broadcast archive, voiceprint library or automatic identity
assignment. Do not assume that permission to record or transcribe implies
synthesis training rights. SonicMoves can derive its own model-specific sample
rate, text normalization, tokens and batches from the exported dataset without
changing the immutable originals. The host-local synthesis grant registry and context-rich versioned exporter
are documented in [synthesis corpus](synthesis-corpus.md). The SonicMoves
consumer, retention purge and live capture integration remain separate work.

## Tests and limitations

Run `python -m pytest tests/test_synthesis_qualification.py` plus the existing
synthesis tests. Synthetic fixtures test selector orchestration, exact
reference matching, transcript/boundary error counting, raw music and overlap
vetoes, source binding, group-balanced gates and holdout exclusion. They do
not constitute a real acoustic evaluation. Model release/provisioning, human
reviewed references, independent alignment and calibrated bandwidth/quality
remain prerequisites for real qualification and automatic collection.
