# Manuscript figure and graphics register

Maintained alongside the [manuscript](manuscript.md), [bibliography](references.md) and [experimental evidence](evidence.md). Initial figure set, 29 December 2026. Figure IDs are stable even if journal numbering changes. All current graphics are editable SVG, drawn for this project; no third-party illustration is reproduced. Captions in the manuscript identify the evidence class.

| ID | Manuscript location | Graphic / source | Evidence basis | Status and limits |
| --- | --- | --- | --- | --- |
| F-01 | §1 | [Architecture and trust boundaries](figures/fig-01-architecture.svg) | E-SPEECH-001, E-SYNTH-001 | Schematic of system ownership and permission boundaries; SonicMoves consumer validation remains outstanding. |
| F-02 | §4 | [Collection and review flow](figures/fig-02-collection-flow.svg) | E-SPEECH-001, E-SPEECH-004 | Schematic of implemented gates and failure paths; not a measured funnel. |
| F-03 | §4.1 | [Schedule-evidence model](figures/fig-03-schedule-evidence.svg) | E-SCHED-001, E-SCHED-002 | Schematic of publisher inputs, provisional matches and ambiguity; not broadcast identity or live adapter qualification. |
| F-04 | §5.2 | [Matched-budget study design](figures/fig-04-study-design.svg) | E-SPEECH-004 | Schematic of the implemented comparison protocol; not an experimental result, randomisation or causal estimate. |
| F-05 | §7 | [Text-training loss endpoints](figures/fig-05-text-loss.svg); [exact plotting values](figures/fig-05-text-loss.csv) | E-TEXT-001; [pinned training report](https://github.com/kieransimkin/Gobshite/blob/72070a05639c1dfce0904d8b5a003ae3ad702a02/docs/training-evidence.md) | Repository-reported measurements, original run artifacts not independently inspected. Two loss endpoints per split, not a learning curve. 0/10 held-out completions; no error bars because replicate uncertainty is unmeasured. |
| F-11 | §8, §5.3 | [Review follow-up and effort measurement](figures/fig-11-review-followup.svg) | E-SPEECH-005 | Schematic of receipt attribution, latency, active labour and unresolved decisions; timeline not to scale, no empirical outcomes. |
| F-12 | §4.2, §8 | [Provisional short-gap recovery](figures/fig-12-short-gap-recovery.svg) | E-SPEECH-007 | Synthetic timeline, 1.6 + 0.2 + 1.6 s; demonstrates gap recovery and music/singing veto, not measured yield. |
| F-13 | §4.3, §8 | [Advisory discovery-analysis ordering](figures/fig-13-discovery-priority.svg) | E-SPEECH-008 | Schematic of bounded reuse comparison, programme lead tie-break and expiry-first service; no measured outcomes. |
| F-14 | §4.3, §8 | [Advisory acoustic diversity](figures/fig-14-acoustic-diversity.svg) | E-SPEECH-009 | Schematic of fixed pilot bins and diminishing shortlist credit, not measured distributions or verified speaker traits. |
| F-15 | §3, §8 | [Regional target inventory](figures/fig-15-regional-targets.svg); [exact count table](figures/fig-15-regional-targets.csv) | E-SPEECH-010 | Static inventory audit across 12 regions. Stacked counts by evidence category, not observed speech or validated dialect features. |
| F-16 | §3, §8 | [Revised regional target inventory](figures/fig-16-sourced-targets.svg); [exact count table](figures/fig-16-sourced-targets.csv) | E-SPEECH-011 | Static v2 configuration audit; 126 target slots, five paired word-bound probe regions. F-15 preserves the earlier v1 snapshot. No observed corpus distribution. |
| F-17 | §3, §8 | [Paired pronunciation inventory v3](figures/fig-17-pronunciation-targets.svg); [exact count table](figures/fig-17-pronunciation-targets.csv) | E-SPEECH-012 | Static configuration audit, 128 target slots. All sourced lexical slots preserved, 16 new whole-word probes. Earlier inventory snapshots retained. Not empirical speech coverage. |
| F-18 | §8 | [Pronunciation qualification workflow](figures/fig-18-pronunciation-qualification.svg) | E-SPEECH-013 | Schematic of pinned vocabulary and annotated-receipt evaluation. No measured results. |

| F-19 | §8 | [Reference corpus adapter workflow](figures/fig-19-reference-corpus.svg) | E-SPEECH-014 | Schematic of private source inventory, independent annotation, bound inference and original GOAT-only lexical coverage. E-SPEECH-016 implements the annotation step as a local waveform workbench; actual synthetic UI screenshot and capture command are recorded in the evidence ledger, not a new scientific figure. No measured outcomes. |
| F-20 | §8 | [Passage benchmark crosswalk](figures/fig-20-passage-benchmark.svg) | E-SPEECH-015 | Static lexical crosswalk: original 1/5 exact words present, v2 5/5 contrast families have candidate words; not observed audio or acoustic accuracy. |
| F-21 | §8 | [Independent annotation agreement](figures/fig-21-review-agreement.svg) | E-SPEECH-017 | Schematic of pre-adjudication comparison and explicit third decision, not measured agreement. |
| F-22 | §8 | [Bounded local reference preparation](figures/fig-22-reference-preparation.svg) | E-SPEECH-018 | Schematic of candidate ordering, native decoding, duplicate and budget gates, selected and excluded outcomes; no measured yield. |
| F-23 | §8 | [Official OSF acquisition](figures/fig-23-osf-acquisition.svg) | E-SPEECH-019 | Schematic of fixed-project version/hash checks, candidate failure accounting and preparation handoff; no measured yield. |
| F-24 | §8 | [Optional orthographic navigation](figures/fig-24-orthographic-navigation.svg) | E-SPEECH-020 | Schematic of pinned ASR, conservative candidate gate, coarse zoom and manual review; no observed annotation savings. |
| F-25 | §8 | [Matched annotation-efficiency study](figures/fig-25-annotation-effort-study.svg) | E-SPEECH-021 | Schematic of frozen paired protocols, independent reference, matched time and boundary denominators. No measured speed or accuracy. |

## Planned data-driven graphics

Reserve stable IDs; add assets and numbered manuscript captions only when appropriate, using actual recorded and releasable evidence. No placeholder values presented as measurements.

| ID | Proposed graphic | Required evidence |
| --- | --- | --- |
| F-06 | Collection funnel and regional efficiency | Generator implemented (E-SPEECH-006): rolling exposure, speech fraction, retained candidate yield and matched approved yield. A measured end-to-end funnel still needs linked discovery/admission counts; do not mix units or treat unstaged clips as rejections. Await qualifying live inputs. |
| F-07 | Regional coverage and source concentration | Generator implemented (E-SPEECH-006): current approved minutes and effective alias/source counts, with small-group withholding. Unknown label strata require further evidence. Await qualifying live inputs. |
| F-08 | Adaptive versus rotation outcomes | Generator implemented (E-SPEECH-005, E-SPEECH-006): matched approved yield, reported completed-review efficiency and mean capture-to-decision latency. Await mature matched inputs; repeated independent blocks required for uncertainty. No empirical figure until data exists. |
| F-09 | Text-training learning and evaluation curves | Actual logged trajectories, grouped evaluation, completion/structural failures and run-level uncertainty; never infer intermediate checkpoints. |
| F-10 | Synthesis quality, accent and intelligibility | Qualified SonicMoves runs and blinded independent evaluations; report relevant subgroup coverage and uncertainty. |
| F-26 | Counterbalanced annotation effort, coverage and reference-label agreement | Generator implemented (E-SPEECH-023): `python -m gobshite.synthesis_saa_figures`; private SVG, exact CSV, manifest with canonical report/file and generator/helper hashes. Signed timing bars, percentage coverage/label bars, explicit denominator labels and unavailable/withheld outcomes. Requires reviewed real report before publication. No uncertainty estimates or empirical assets yet. |
| F-27 | Planned versus realised reference coverage | Generator implemented (E-SPEECH-034; originally reserved under E-SPEECH-029): private SVG and exact CSV of declared initial counts, summed proposed additions, realised increments and remaining target deficits by region and pronunciation family. Keep planned opportunities distinct from observed coverage; await qualifying ledger and release review. |
| F-28 | Cumulative acquisition and recovery efficiency | Generator implemented (E-SPEECH-034): exact numerator/denominator CSV and fixed 0–100% SVG bars for acquisition, initial preparation, recovery of initially unprepared recordings, final preparation and usable contrast yield. Private staging; await real ledger and release review. |
| F-29 | Ordered-event collection history | Generator implemented (E-SPEECH-034): cumulative planned opportunities, acquired, prepared and usable recording counts, with recovery counted only as preparation/coverage. Event order is not elapsed time; no causal inference. |

F-27–F-29 renderer qualification (E-SPEECH-040): isolated CairoSVG execution and synthetic serialization tests passed after correcting long-label wrapping, missing-state terminology, integer labels and invalid numeric inputs. Bundle tests used controlled upstream metrics, not a live campaign ledger. Retain release review and intended-size checks; no empirical asset has been published.

## Maintenance and publication checklist

- Prefer diagrams for architecture, trust boundaries, algorithms and experimental design when a diagram communicates relationships better than prose. Add charts for measured quantities, distributions, comparisons, trends and negative results when they improve understanding. Use tables where precise values are preferable.
- Each graphic requires a stable ID, descriptive caption, accessible text alternative, source file, manuscript location, evidence/citation references and status: schematic, illustrative/synthetic, repository-reported, reproduced/measured, or planned. Do not use colour as the only distinction. Label units, denominators, sample sizes, missing values and uncertainty where applicable.
- Use editable vector assets, retain the plotting inputs and generator or explicit plotting specification; keep the exact underlying data and source revision. For F-05, the CSV and SVG are the plotting inputs and editable specification: zero-based linear y-axis 0–6; two grouped bars per split, 50 SVG units per loss unit; bar labels retain four decimal places; the separate completion annotation comes from E-TEXT-001. Do not invent error bars, trajectories or replication counts.
- Revisit existing figures, captions and data in the same PR whenever their underlying methods or findings change. Preserve corrections and historical evidence. Include figure changes or the reason no graphic changes are needed in the PR's manuscript-impact note.
- Review graphics at intended publication size, with readable type, contrast, meaningful axes, and a consistent visual vocabulary. Before submission, export to the journal's required vector/raster format, check fonts, legibility, permissions and accessibility; confirm author and venue requirements. No original private records or identifiable contributors in publication graphics by default.


## Reproducible private figure staging (F-06–F-08)

The dependency-free generator is `src/gobshite/synthesis_research_figures.py`.
Use `python -m gobshite.synthesis_research_figures --help` for the interface.
It accepts the existing coverage JSON and/or the review-follow-up JSON, with
an explicit `--evidence-class synthetic` or `repository-reported`, and a new
absolute private output directory. Each panel is a separate SVG and CSV;
`manifest.json` records exact input and output SHA-256 digests, generator
digest, observation context, units and sample basis. Preserve original inputs
privately. SVG axes start at zero and each available row has an explicit
value label; blank CSV entries correspond to N/A or WITHHELD in the graphic.
Exact plotting CSVs include numerator, denominator and sample count where
applicable. The speech-event fraction is displayed in percent; exposure
duration is displayed in hours and approved duration in minutes.

Withholding thresholds: three exposed sources per rolling region; ten
approved clips and five distinct aliases and sources per diversity region;
ten completed matched decisions in each study arm, otherwise both arms
withheld. Missing feedback/effort and immature follow-up remain unavailable.
These are conservative staging rules, not an anonymisation or statistical
validity guarantee. Inputs and outputs are private until release review,
including the manifest and regional labels. Check intended publication size,
small groups, provenance, rights, repeated-block uncertainty and captions
before incorporating any actual generated asset. Do not copy synthetic
test fixtures or private staging bundles into the paper as research findings.


## F-30 — DECTE post-listening evidence trust boundary

- Caption: *Independent human listening precedes source-replayed comparison with automated acoustic evidence; a TuneMoves handoff remains blocked until rights and corpus admission are separately established.*
- Accessible text alternative: A host-pinned queue feeds an independent human listening stage. Only a committed immutable review receipt unlocks source replay and post-listening comparison of human words with StemLab hypotheses, native acoustic/event scores, anonymous diarization/overlap and uncalibrated perceptual estimates. The results guide human follow-up. Current DECTE evidence cannot be exported to TuneMoves; a separately authorised future handoff is shown as a dashed, unimplemented route.
- Source: Mermaid diagram embedded in docs/paper/manuscript.md; editable source is the Mermaid block. No private data or empirical values.
- Evidence: E-SPEECH-195.
- Status: Schematic; depicts implemented review/evidence boundaries and a proposed future handoff only.
