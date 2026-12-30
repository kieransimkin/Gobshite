# M7 — first real training evidence and next hardware trial

## Measured offline seed experiment

This is a deliberately tiny randomly initialized byte-level Transformer, **not** a
pretrained Gobshite adapter or production model. It uses only the 49 existing
repository seed rows marked approved/original, split by source cluster (39 training
pairs from 13 groups and 10 evaluation pairs from 3 groups). These labels do not
certify native-speaker authenticity. No pending candidate was promoted, no hosted
teacher was called, and no model was downloaded.

Reproduce in a fresh output directory, with CPU PyTorch and safetensors installed:

```sh
python -m pip install -e ".[smoke]"
python -m gobshite.seed_experiment train runs/seed-cpu --steps 120 --threads 2 --seed 42
python -m gobshite.seed_experiment reload runs/seed-cpu
```

Measured in the development environment (Linux, Python 3.13.5, PyTorch
2.10.0+cpu, safetensors 0.7.0):

| Metric | Result |
| --- | ---: |
| Parameters | 97,315 |
| Optimizer steps | 120 |
| Initial / final training byte cross-entropy | 5.8127 / 2.2547 |
| Initial / final held-out byte cross-entropy | 5.7915 / 2.6745 |
| Training loop time | 9.4 seconds |
| Completed held-out greedy generations within 160 bytes | 0 / 10 |
| Held-out exact matches / structural passes | 0 / 10 each |
| Reload loss and output parity (separate process) | passed |

The loss improved but the actual generations were repetitive and did not reach
EOS within the output budget. This is a **failed rewrite-quality experiment**,
not evidence of dialect learning. Teacher-forced byte loss cannot be compared
directly to the token loss of a pretrained model. The limited seed size and
from-scratch initialization make the result unsurprising. Use a pretrained
model and a substantially larger, reviewed dataset for practical rewrites.

The run directory contains `train.jsonl`, `eval.jsonl`, `experiment.json` (all
held-out outputs, environment, hashes and learning curve), `weights.safetensors`
and `reload.json`. Store these as experiment artifacts, not in Git. They are not
compatible with the normal LoRA loader. Runtime versions and CPU kernels can
change numerical results; the observed parity is for the tested environment.

## Pretrained model trial on Dragon

`gobshite hardware-probe` records runtime dependencies and CUDA visibility and,
when `nvidia-smi` is available, physical GPU UUID, index and free/used/total MiB.
Physical indices need not match logical CUDA indices. It does not kill other GPU
jobs, reserve VRAM, select a device or claim that reported free memory guarantees
training will fit. Inspect the report before choosing a model.

Start with [FLAN-T5 Small](https://huggingface.co/google/flan-t5-small), pinned to
[revision 2fc50d597467b0bfb5c6ae8d235fca759acc0c34](https://huggingface.co/google/flan-t5-small/tree/2fc50d597467b0bfb5c6ae8d235fca759acc0c34).
The exact revision is deliberately not a moving `main` reference. It is an 80M
parameter candidate, not a verified Gobshite model. Verify model licence and
install the correct PyTorch build for the selected device before installing extras.

```sh
# CPU can be chosen even when another GPU job is active.
python -m pip install -e ".[cpu]"
gobshite hardware-probe
gobshite qualify runs/flan-small-cpu --model google/flan-t5-small --revision 2fc50d597467b0bfb5c6ae8d235fca759acc0c34 --device cpu --no-qlora --download

# Alternatively, use an installed compatible CUDA PyTorch build.
python -m pip install -e ".[train]"
gobshite qualify runs/flan-small-cuda --model google/flan-t5-small --revision 2fc50d597467b0bfb5c6ae8d235fca759acc0c34 --device cuda --no-qlora --download
```

`--download` explicitly permits downloads in the first stage; subsequent
training and reload are offline. CPU training uses FP32 LoRA (not 4-bit), and
`train`, `train-dpo` and `qualify` retain explicit CUDA defaults. DPO on CPU needs
an unquantized SFT parent. `benchmark-run --device cpu` can also be selected
explicitly. CPU CUDA peak metrics are null, not fabricated zeros. The qualifier
continues to training/reload after a baseline that loaded but failed generation;
final quality/structure checks still fail as appropriate. There is no silent
fallback. After a two-step trial, inspect actual logs, the adapter and outputs.
Repeat with FLAN-T5 Base, then Qwen 1.7B/4B if memory and quality justify them.

The real FLAN-T5 CPU qualification attempted in the development environment
returned exit 2 (`blocked`: missing Transformers, PEFT and Accelerate). CUDA
was unavailable, the model cache was empty and model/package downloads could
not be made. A dedicated CI test now exercises CPU Trainer/PEFT against a tiny
locally generated T5 and reloads the adapter, but it does not qualify actual
FLAN-T5 weights. That earlier blocked development-environment attempt is superseded for the CUDA training mechanism by the Dragon handoff below; it remains valid for that environment.

## Progression criteria

1. Obtain a real two-step pretrained SFT run plus reload, recording exact
   versions, model revision, memory and failures. Keep baseline output separate
   from the adapter's output; the small smoke corpus does not certify quality.
2. Run explicitly approved teacher batches through FlowProviders (see the
   corpus plan), review rights and candidate quality, and expand the approved
   corpus. Give every dialect/era adequate coverage, including extra matched
   Brighton and East End Cockney examples. Do not train on the pending corpus
   just to make the count look larger.
3. Train a pilot adapter on the reviewed source-disjoint export. Compare against
   the prompted base using the independent fixture and blind human fidelity,
   humour and authenticity ratings. Scale to a larger approved corpus and
   preference training only if quality evidence supports it.


## 26 December 2026 — Dragon guarded FLAN-T5 Small CUDA handoff

Evidence supplied by the operator/Dragon training handoff, not independently
re-run or read from the original machine in this change. Frozen Gobshite source:
`13c77bf`. Base: `google/flan-t5-small`, revision
`2fc50d597467b0bfb5c6ae8d235fca759acc0c34`. RTX 4060 Ti, CUDA, LoRA
without QLoRA.

| Check | Reported result |
| --- | --- |
| Tokenizer preflight | 39 training + 10 evaluation pairs passed |
| Optimizer steps | 2 |
| Training loss | 4.6293 |
| Evaluation loss | 3.8055 |
| Peak allocated training VRAM | approximately 249 MB |
| Adapter save, SHA-256 verification, CUDA reload | succeeded |
| Prompted baseline completion / structural passes | 1/5 / 0/5 |
| Reloaded adapter completion / structural passes | 1/5 / 0/5 |
| Each inference stage's failures | 3 RuntimeErrors, 1 ValueError, 1 malformed numerical rewrite |
| Overall qualification | exit 2; failed; no promotion |

Preserve the original adapter and all reports/logs in
`Z:\GitHub\Gobshite-runs\20261226-flan-small-cuda-fit-queued\qualification-flan-small-cuda`.
Do not overwrite, delete, modify, or publish those artifacts. Use a separate
new diagnostic output directory. This is evidence of a functioning pretrained
CUDA training and reload mechanism, not a qualified model, useful dialect
learning, or a memory guarantee for larger models/longer sequences.

### Generation investigation

Code review found that the original generation budget guard treated EOS in the
last allowed token slot as truncation. The guard now distinguishes that case
from a genuinely exhausted output budget, and both inference smoke and benchmark
reports retain safe per-case phase, encoder budget, output token count, EOS
observation and reason where available. Mandatory prompt overflow is explicitly
distinguished from other exceptions. Empty decoded text is a failure. The
validator rejects newly introduced prompt serialization/role markers and known
system instruction phrases; it never strips them to fabricate a passing rewrite.
Neither the original error types nor the malformed result alone establishes
which failure causes occurred. Inspect the original local baseline/reload
reports and logs before drawing conclusions.

Use the same pinned base and original adapter for a read-only diagnostic
comparison at 256 output tokens, then 512 and greedy decoding. Compare prompt
profile, input token budget, EOS and numerical/structure violations. Greedy
and sampled runs are separate settings, not interchangeable benchmark evidence.
The independent fixture now covers 40 distinct original source texts over
all dialect/era targets (multiple cases share texts), with numeric, negation,
uncertainty, names, links and structure checks. Overlap checks against the
original training/evaluation files must pass.

Example PowerShell commands, after merging and pulling the diagnostic changes
on Dragon with the existing CUDA environment active:

```powershell
$old = 'Z:\GitHub\Gobshite-runs\20261226-flan-small-cuda-fit-queued\qualification-flan-small-cuda'
$new = Join-Path (Split-Path $old) ('diagnostic-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $new -ErrorAction Stop | Out-Null
$rev = '2fc50d597467b0bfb5c6ae8d235fca759acc0c34'
python -m gobshite.qualify infer --output "$new/baseline-256.json" --model google/flan-t5-small --revision $rev --device cuda --max-tokens 256
python -m gobshite.qualify infer --output "$new/adapter-256.json" --model google/flan-t5-small --revision $rev --device cuda --max-tokens 256 --adapter "$old/training/adapter"
python -m gobshite.qualify infer --output "$new/adapter-greedy-512.json" --model google/flan-t5-small --revision $rev --device cuda --max-tokens 512 --greedy --adapter "$old/training/adapter"
python -m gobshite benchmark-plan "$new/heldout.jsonl"
python -m gobshite benchmark-run "$new/heldout.jsonl" "$new/base-benchmark.json" --model google/flan-t5-small --revision $rev --device cuda --max-tokens 512 --training-export $old
python -m gobshite benchmark-run "$new/heldout.jsonl" "$new/adapter-benchmark.json" --model google/flan-t5-small --revision $rev --device cuda --max-tokens 512 --training-export $old --adapter-run "$old/training"
```

These are proposed follow-up commands, not measured results. The daemon
promotion gate requires the current expanded fixture, all candidate cases to
complete, at least 90% structural passes, at least 80% changed structural
passes, no regression against a comparable incumbent and explicit human
quality/rights review. These are provisional engineering floors, not a
semantic or linguistic quality certificate. The five-case hardware smoke and
older eight-source benchmark cannot authorize promotion. Prioritize diagnosis
before larger-model trials, then compare FLAN-T5 Base and supported causal
candidates on the same independently held-out sources and measured hardware.


### One-command diagnostic replay

The read-only local `diagnostic-replay` command replaces the individual
follow-up commands with a reproducible matrix. It requires the original
qualification directory with `training/run.json`, the recorded adapter and
the original train/eval JSONL splits. It refuses output paths inside the
original run (or containing it), an existing output directory, missing or
changed adapter hashes, and changed dataset hashes. It performs no training,
downloads or promotion. Do not start other GPU workloads concurrently.

On Dragon, in the checkout's existing CUDA Python environment:

```powershell
git pull
$old = 'Z:\GitHub\Gobshite-runs\20261226-flan-small-cuda-fit-queued\qualification-flan-small-cuda'
$new = Join-Path (Split-Path $old) ('diagnostic-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
python -m gobshite diagnostic-replay "$old" "$new" --device cuda
```

Do not pre-create `$new`. Eight isolated smoke inference processes compare
base and adapter at 256/512 output tokens and sampled/greedy decoding. The
last two processes use the separate 40-source held-out fixture and a single
predeclared setting (default 512 tokens, sampling, seed 42). The holdout is
not used to select the best smoke configuration. Optional flags:
`--smoke-only` (no holdout, always non-promotable exit 2),
`--holdout-greedy`, `--holdout-tokens`, `--max-input-tokens`,
`--seed`, and `--stage-timeout` (seconds per child, default 3600).
The encoder budget defaults to the original training run's requested
max length. Select settings before running; repeated inspection of the
same held-out fixture is development evaluation, not a fresh blind test.

New artifacts in the diagnostic directory:

- `diagnostic.json`: original receipt hashes, each child's exit code,
  elapsed time, report hash, generation/validation failure counts, prompt
  profiles, per-configuration deltas and the independent structural gate.
- Individual case-level benchmark JSON reports and separate worker logs.
- `holdout-blinded.json` and `holdout-unblind.json` when both holdout reports
  are comparable. Keep the unblinding file away from the reviewer.
- A final unchanged-original-receipts check. Files are hashed before,
  between and after stages; no source artifacts are intentionally modified.

Exit 0 means the predeclared holdout passed the current engineering
thresholds and awaits independent human review. Exit 2 means diagnostics
only, failed/incomplete gate or an error. The report explicitly sets
`promotion_authorized: false` even for a structurally passing adapter.
This command does not register the original smoke trial with the daemon.
The daemon's normal reviewed qualification/promotion procedure remains
mandatory for a real serving candidate. There is no direct Dragon execution
evidence for this runner yet.


### Experimental natural-language encoder format

The default legacy encoder representation (including its compact JSON fallback)
is unchanged for all existing adapters, SFT, DPO, daemon serving and
qualification. The experimental `natural-v1` representation is only available
on an unadapted encoder-decoder model through explicit benchmark selection.
It keeps every style level, protected term, requested structural flag, original
source and dialect guidance. Optional vocabulary evidence is retained in
complete units when it fits. It never silently truncates the mandatory source
or instructions. Prompt marker leakage is a validation failure, not silently
repaired text.

Compare the two representations on the original five smoke cases plus twelve
new development-only cases (17 total). Neither profile is selected using
the production holdout. The comparison records prompt-fit failures, generated
outputs, structural validation, paired encoder token counts and median token
savings. Shorter prompts alone do not establish better rewrites.

On Dragon, after pulling the update, in the existing CUDA environment:

```powershell
$old = 'Z:\GitHub\Gobshite-runs\20261226-flan-small-cuda-fit-queued\qualification-flan-small-cuda'
$new = Join-Path (Split-Path $old) ('prompt-experiment-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
python -m gobshite prompt-experiment "$new" --training-export "$old" --model google/flan-t5-small --revision 2fc50d597467b0bfb5c6ae8d235fca759acc0c34 --device cuda
```

The experiment runs both formats with the same pinned base, seed, output
budget and greedy decoding by default; use `--sampled` for a separate sampled
comparison. It checks source disjointness against the supplied original
training export, creates a fresh output directory, and uses isolated offline
inference workers. `experiment.json` contains the paired comparison when both
reports complete. Individual JSON outputs and logs retain case-level evidence.
Exit 0 means the experiment completed, not that either model passed quality
qualification. The natural-format report carries a separate experimental
protocol and cannot authorize daemon promotion. No adapter is loaded, trained,
or modified. If the experiment is promising, the next step is a separately
versioned SFT trial with matching train/inference format and a fresh blind
holdout; do not mix the old adapter and experimental representation.

## 30 December 2026 — reviewed seed, stronger CPU base and negative paired test

The creator explicitly approved 55 original fictional rewrite training examples after
AI-assisted review: 35 prior outputs unchanged, 14 corrected originals (including
a two-line correction preserving failure/success), and 6 new original examples.
The [seed commitment](creator-reviewed-seed-2026-12-30.json) records exact source,
style and output hashes. This is not native-speaker or historical-expert
authentication. Historical experiments above used the previous 49-row seed;
their data, metrics and evidence remain unchanged. The live review export used
42 training / 13 evaluation rows, 18 / 4 source clusters, zero lexical-v1 overlap.
These 22 source groups are engineering training/evaluation material, not an
independent formal holdout.

A separate exact, offline CPU FP32 run of
[Qwen2.5-1.5B-Instruct revision 989aa7980e4cf806f80c7fef2b1adb7bc71aa306](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct/tree/989aa7980e4cf806f80c7fef2b1adb7bc71aa306)
completed the five exposed baseline cases (5/5 EOS, 4/5 structural). It failed
the protected numeric literal and changed the referent in the remaining case.
The structurally valid examples were largely generic near-synonyms. Earlier
cloud FLAN-T5 Small completed only 2/5 structural checks; two generations
exhausted 256 output tokens without EOS and one mandatory 521-token prompt did
not fit its 512-token encoder. Neither baseline qualified.

On the reviewed export, a separate two-step rank-8 all-linear CPU LoRA fit
(batch 1, accumulation 1, 2048 tokens, seed 42, learning rate 0.0001, no QLoRA)
completed with finite train loss 2.6571 and evaluation loss 1.7841. It saved a
36,981,072-byte safetensors adapter; a separate actual native reload passed.
The fit was an engineering test, not evidence of rewrite quality.

The next fresh, source-disjoint synthetic DEV16 compared baseline and adapter
on identical messages and token IDs, four scopes with two source groups each,
matched neutral/crude requests. Both produced 16/16 complete EOS responses;
64 matched intent/terminal events, zero unmatched or replay. A separate
model-assisted reviewer froze blinded meaning/style assessments before revealing
the per-group randomized identities. Minor pragmatic nuances were accepted,
but material meaning changes were not.

| Outcome | Base | Two-step adapter |
| --- | ---: | ---: |
| Strict structure/literals | 8/16 | 9/16 |
| Essential meaning preserved | 12/16 | 6/16 |
| Both strict and meaning | 7/16 | 3/16 |
| Convincing requested style | 0/16 | 0/16 |
| Exact source copies | 5/16 | 0/16 |
| Both members of source pair strict + meaning | 3/8 | 1/8 |
| Identical neutral/crude output | 4/8 | 2/8 |

**Negative result: neither model is qualified.** The adapter copied less but
introduced substantially more semantic failures. Numeric/protected object,
negation/action, referent and invented-event failures persist. No native
authenticity claim, formal holdout, promotion, deployment or automatic training
activation resulted. Automatic training was paused; intake remained enabled.
The [machine-readable development record](qualification-results-2026-12-30.json)
binds source IDs, model/data/receipt digests, paired counts and scope. Raw
execution artifacts are retained outside Git. The next experiment should use
more genuinely diverse, creator-reviewed register pairs, stronger exact model
profiles and source-bound literal guards with separate semantic review, then a
new unseen cohort; do not regrade or replay DEV16 to manufacture a pass.

### Acoustic qualification remains pending

The separate synthesis selection gate requires at least 180 independently
reviewed examples across six classes (30 each, at least 10 independent groups
each), precision >=95%, recall >=60%, per-negative-class acceptance <=5%,
150 ms boundary tolerance and WER <=10%. Common Voice British English metadata
showed 8,708 test rows and 7,142 present clips, from 108 present speaker groups;
no present filename or speaker overlap was observed with the inspected training
and development releases. This is metadata availability, not a reviewed
six-class acoustic evaluation cohort or authorization to use audio. No actual
acoustic detector/selection qualification was found or claimed. StemLab owns
reusable analysis; SonicMoves owns speech-synthesis model training.
