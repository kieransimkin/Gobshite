# Manuscript evidence and experiment ledger

Baseline inspected: [Gobshite 72070a05639c1dfce0904d8b5a003ae3ad702a02](https://github.com/kieransimkin/Gobshite/tree/72070a05639c1dfce0904d8b5a003ae3ad702a02), merge of PR #57. Entries are append-only with corrections/supersession links. Status is distinct from code availability.

| Evidence ID | Status | Record / scope | Limitations |
|---|---|---|---|
| E-TEXT-001 | Repository-reported measured run | [Training evidence](https://github.com/kieransimkin/Gobshite/blob/72070a05639c1dfce0904d8b5a003ae3ad702a02/docs/training-evidence.md): 49 seed pairs, source groups split 13/3, 120 steps, 97,315 parameters, byte CE held-out 5.7915 → 2.6745, zero completions | Original run logs/artifacts need independent inspection and manifest hashes before publication; not a successful model |
| E-TEXT-002 | Operator-reported measured run | Same training report, 26 Dec Dragon FLAN-T5 Small LoRA handoff; source 13c77bf, pinned base revision in report, two optimizer steps, reload reported, baseline and adapter zero structural passes | Original logs not re-read; failed qualification, no promotion |
| E-TEXT-003 | Proposed / implemented diagnostic tools | Same report: diagnostic replay, natural-v1 prompt experiment and independent 40-source benchmark | No new measured results claimed |
| E-SPEECH-001 | Source inspected / implementation reported | [Pipeline design](https://github.com/kieransimkin/Gobshite/blob/72070a05639c1dfce0904d8b5a003ae3ad702a02/docs/speech-synthesis-pipeline.md), PRs #32–#45 | Not proof of real-stream runtime or independent acoustic qualification |
| E-SPEECH-002 | Source inspected | PRs #46–#51: adaptive scheduler, source history, coverage index, source diversity and review priorities; [metrics implementation](https://github.com/kieransimkin/Gobshite/blob/72070a05639c1dfce0904d8b5a003ae3ad702a02/src/gobshite/synthesis_collection_metrics.py) | No approved-corpus size, improved yield, or diversity measurements established |
| E-SCHED-001 | Rendered publisher observations and implementation | PRs #52–#57; [collection plan](https://github.com/kieransimkin/Gobshite/blob/72070a05639c1dfce0904d8b5a003ae3ad702a02/docs/synthesis-collection-plan.md) | Live HTTP adapter qualification outstanding; PR #57 CI reported queued at inspection |
| E-SCHED-002 | Primary publisher evidence, 29 Dec | GTFM dated festive intervals; RadioReverb and ALL FM incomplete recurrence/interval evidence; references gtfm2026, radioreverb2026, allfm-mon2026, allfm-tue2026 | No audio captured; finite snapshot; unknown intervals remain unknown. New synthetic tests not executed in this session |
| E-SYNTH-001 | Proposed | SonicMoves corpus import, training and comparative synthesis evaluation; see manuscript §6.2 | No actual synthesis model run or quality results verified |
| E-SPEECH-003 | Implemented descriptive measurement / synthetic fixtures | `synthesis_collection_efficiency.py`, default collection coverage report; pooled screened/speech seconds, retained candidate count, currently matched approved duration and missing-history indicators | No real-run measurements in this change; window is capped per source, excludes unavailable sources, and is subject to review lag and attribution censoring. Ten isolated synthetic tests passed under Python 3.13.5, using exact new module/test blobs and copied existing history-validation and yield helpers; full integration tests/CI pending, local checkout blocked by DNS. Not lifetime exposure or a final approval rate. |
| E-SPEECH-004 | Implemented prospective instrumentation / synthetic regression fixtures | `synthesis_collection_observations.py`, durable run reservations, ordinary multi-source integration, predeclared adaptive/rotation arms, exact whole-run screening budget and offline comparison | No live study or measured improvement; screening proxy only. 16 isolated ledger/comparison tests passed under Python 3.13.5 (0.22 s), using exact committed module/test blobs and copied existing digest/SHA helpers and stop-reason constant; scheduler integration/full CI unverified, local checkout blocked by DNS. No randomisation, approved-yield follow-up, review-cost or causal claim. |

## Run record required for each experiment

- Unique ID, UTC start/end, status (planned, started, blocked, failed, completed, reproduced), research question and predeclared primary endpoint.
- Exact repository/model/provider/adapter revisions, dataset manifest hash, grouped split hashes, rights/qualification status, hardware, OS and dependency versions.
- Commands, configuration, random seeds, evaluation protocol, inclusion/exclusion counts, raw artifact/log hashes and storage references (no private raw data in Git).
- Metric definitions, denominator, counts, missingness, uncertainty, per-group summaries, runtime and failures. Separate synthetic fixtures, local execution, CI and live deployment evidence.
- Interpretations, caveats, follow-up, reviewer status, manuscript section and citation keys. Never invent absent measurements or silently omit negative results.

Proposed figure register (not measured data): architecture/trust boundaries; collection funnel with exclusion counts; regional duration and effective speaker count; matched-budget adaptive collection comparisons; grouped learning curves with noncompletion; synthesis naturalness/authenticity/word error results. Populate only from actual logged runs and label synthetic demonstrations. Keep source code and publication versions linked; ensure author and ethics statements reflect verified facts.

## Evidence identifiers

Use the stable ledger identifiers in manuscript text, e.g. `[E-TEXT-001]`, linking each reported or proposed result to its evidence status. The offline paper checker rejects unknown and duplicate identifiers. It does not inspect private run artifacts or independently reproduce the reported measurements.
