# Dataset and evaluation contract

JSONL input records for `prepare`:

```json
{"source_id":"SHA256 of whitespace-normalized casefolded source","source":"The printer has stopped working.","style":{"era":"contemporary","dialect":"scouse"},"output":"The printer's packed in, the little weapon.","review":"pending","provenance":{"origin":"human or teacher identity","rights":"unverified"}}
```

Use `gobshite generate` with input rows containing `source`, `style`, and `provenance` (origin and source training rights); it adds IDs and output. Record the teacher identity, revision, prompt/version, source license, teacher output terms, timestamp, reviewer and decision in provenance. The CLI only uses approved rows with rights `original`, `public-domain`, or `licensed-for-training`. These are operator assertions, not automatic legal verification. The seed corpus was written specifically for this repository. Do not add proprietary corpora without permission. Public accessibility is not a training license.

`prepare` validates every row, excludes pending/rejected examples, deduplicates identical prompt/completion pairs and splits by exact source ID, explicit family and lexical near-duplicate clusters (M6). Translated and semantic paraphrases still require explicit family labels and manual checks. Exports conversational prompt/completion JSONL usable with TRL or the built-in completion-only trainer. Seed examples are approved for pipeline mechanics only; the evaluation split is not a real independent quality benchmark. Hold out a separate human-curated evaluation set before expanding the corpus.

Preference construction is available through `gobshite.dataset.preference_record`: same approved source, chosen and rejected rewrites. The exported row is pending, requires provenance for both outputs, and does not auto-train. The M4 DPO runner only consumes approved, jointly reviewed exports, not pending helper records; it checks source groups, both alternatives' training rights, the matching SFT hashes and manifest integrity. See [model training](model-training.md).

Hard rejection: changed numbers, protected terms, URLs, requested line/paragraph/list layout; human review for missing essential claims, new allegations, changed negation/uncertainty, chronology, or wrong dialect/era. Structural checks can have false positives and negatives (e.g. dates in metaphors, punctuation after URLs). Do not use this as a factual verifier. Use NLI and entity alignment as advisory scoring, with reviewer adjudication. Evaluate exact line, rhyme scheme, syllables/stress for lyrics in later phases.

## Durable teacher batches (recommended)

For more than a tiny experiment, use a SQLite request journal instead of the
original `generate` command, whose final atomic file write does not checkpoint
individual successes. For example (select a real authorised model ID):

```sh
gobshite batch-plan examples/sources.jsonl runs/teachers.sqlite --backend flowproviders --provider groq --model YOUR_APPROVED_MODEL_ID --candidates 3
gobshite batch-status runs/teachers.sqlite
gobshite batch-run runs/teachers.sqlite --allow-hosted --max-calls 2
gobshite batch-run runs/teachers.sqlite --allow-hosted --max-calls 4
gobshite batch-export runs/teachers.sqlite runs/teacher-candidates.jsonl
```

Planning does not instantiate a backend, resolve credentials or submit requests.
It validates source rights, freezes the exact prompt, style, source provenance,
model/provider/protocol, generation settings and candidate index, and derives
stable SHA-256 job IDs. Duplicate identical requests collapse to one job.
The journal contains source text and candidate output: protect it like the
original data. Use a local filesystem with working SQLite locking and durable
writes; do not place it on a network filesystem or synchronisation service.

Every runner requires its own explicit `--allow-hosted` for hosted submission;
this is disclosure and potential billing consent, not a free-credit guarantee.
A local run may instead need `--download` for uncached weights. Planning never
stores credentials or run-time authorisations. The call cap is per invocation,
not a total spend/price cap. Do not run overlapping workers unless the combined
call budget is approved. Numeric usage counters are stored where exposed by the
provider; absent counters remain unknown. No automatic failover or paid retries.

A transaction claims each job as `inflight` before submission; completed results
are committed independently. On exceptions the job is marked `failed` and that
invocation stops. Interruption can leave an `inflight` claim. Either may have
incurred billing even if a response is unavailable; neither is automatically
resubmitted. Subsequent invocations process only `planned` jobs. Inspect blocked
claims and reconcile with provider records before explicitly planning any
replacement requests in a new journal. Exit 2 indicates unresolved claims;
exit 1 indicates an error. `batch-status` shows counts, not a quality score.

Export is an atomic no-clobber snapshot of completed records (use a new filename
for later snapshots). Every candidate remains pending, even if the deterministic
validator passes; provider terms, fidelity, humour and authenticity require
review. Record generated output rights separately from source rights. The stored
prompt hash represents the actual frozen request; later `prepare` intentionally
builds the current training prompt from its style and source.

## Regional balance

Use `regional-plan` to generate a complete rights-checked source × dialect × era ×
neutral/playful/crude matrix, or select explicit subsets. Plan before calling
any teacher; no inference is performed. Use `batch-plan --limit 1000` for a
complete plan (smaller limits reject rather than silently truncate). The regional
seed file contains only pending examples; reviewer approval and local-speaker
judgements remain necessary. See [regional language](regional-language.md).

## Reviewed ensembles and joint training exports (M3)

Use [the local review workstation](review.md) for approval, corrections, rights
checks and paired preferences. `ensemble-plan` creates matched M1 batch journals
for multiple explicit teacher configurations with a total submission cap; it
makes no inference calls. `review-import` imports candidates as pending, retains
original outputs and deduplicates repeated snapshots. `review-export` writes a
single source-group assignment shared by SFT and DPO, retaining both outputs'
provenance for preference data. This is the preferred workflow for larger
reviewed datasets instead of manually editing review flags or using the original
pending `preference_record` helper directly.

## M6: corpus construction

See [corpus construction](corpus-construction.md) for the 120-source deck,
144 pending candidates, sharded 4,880-request default, aggregate teacher cap,
coverage report, and cluster-based joint split guard.
