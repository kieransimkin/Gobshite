# Dataset and evaluation contract

JSONL input records for `prepare`:

```json
{"source_id":"SHA256 of whitespace-normalized casefolded source","source":"The printer has stopped working.","style":{"era":"contemporary","dialect":"scouse"},"output":"The printer's packed in, the little weapon.","review":"pending","provenance":{"origin":"human or teacher identity","rights":"unverified"}}
```

Use `gobshite generate` with input rows containing `source`, `style`, and `provenance` (origin and source training rights); it adds IDs and output. Record the teacher identity, revision, prompt/version, source license, teacher output terms, timestamp, reviewer and decision in provenance. The CLI only uses approved rows with rights `original`, `public-domain`, or `licensed-for-training`. These are operator assertions, not automatic legal verification. The seed corpus was written specifically for this repository. Do not add proprietary corpora without permission. Public accessibility is not a training license.

`prepare` validates every row, excludes pending/rejected examples, deduplicates identical prompt/completion pairs and splits by normalized source hash. Near-duplicate or translated sources still require similarity clustering before large-scale training. Exports conversational prompt/completion JSONL usable with TRL or the built-in completion-only trainer. Seed examples are approved for pipeline mechanics only; the evaluation split is not a real independent quality benchmark. Hold out a separate human-curated evaluation set before expanding the corpus.

Preference construction is available through `gobshite.dataset.preference_record`: same approved source, chosen and rejected rewrites. The exported row is pending, requires provenance for both outputs, and does not auto-train. Future DPO runner should maintain source-group separation across all splits and use matched preferences for style intensity, humour, authenticity and semantic fidelity.

Hard rejection: changed numbers, protected terms, URLs, requested line/paragraph/list layout; human review for missing essential claims, new allegations, changed negation/uncertainty, chronology, or wrong dialect/era. Structural checks can have false positives and negatives (e.g. dates in metaphors, punctuation after URLs). Do not use this as a factual verifier. Use NLI and entity alignment as advisory scoring, with reviewer adjudication. Evaluate exact line, rhyme scheme, syllables/stress for lyrics in later phases.
