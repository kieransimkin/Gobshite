# Changelog

## Unreleased

- M2: 79 UK dialect/voice targets, with independent East End Cockney and Brighton town-boy presets and explicit regional review status.
- Add versioned local lexicon import, evidence-source registry, dated observations and heuristic lexical audit; do not confuse observation dates with first or last use.
- Add balanced regional teacher planning and 45 pending original contrast examples; do not silently truncate balanced plans.

- Add CUDA-only qualification runner with pinned revisions, separate baseline, two-step SFT and offline adapter reload stages.
- Record dataset hashes, training metrics, optimizer steps, elapsed time and peak CUDA memory.
- Add durable teacher batch journal with bounded calls, idempotent claims, pending export, consent and interruption handling.
- Add unit coverage and qualification/recovery documentation. Actual GPU and live teacher testing remain pending.

## 0.1.0 — initial commit

- Conditional dialect/era style controls, lexical retrieval, prompt builder and validators.
- Original illustrative 49-pair seed dataset and 46-entry lexicon.
- Local and FlowProviders backend interfaces, candidate generation, dataset splits, optional SFT runner and preference record helper.
- Cross-platform tests, CI matrix, bootstrap scripts and documented research/roadmap.
- No trained weights or live GPU/hosted qualification.
