# M4: model comparison, SFT, DPO and export

This milestone implements training and comparison machinery, not a trained
Gobshite model. The local CPU tests exercise the objective with small tensors and
real optimizer updates; the separate tiny-model CI job is intended to exercise
randomly initialized Transformers and PEFT architectures without model downloads.
Real pretrained-model/CUDA training, live corpus generation and Windows/WSL
qualification are still outstanding. Do not infer quality from loss alone.

See [M7 training evidence](training-evidence.md) for the actual CPU seed experiment,
hardware probe and pretrained trial instructions.

## Model selection

`gobshite models` lists explicit candidates and limitations. The primary trial
remains Qwen3-4B-Instruct-2507 with NF4 QLoRA. Qwen3-1.7B and SmolLM3-3B require
non-thinking template/architecture qualification. Templates that do not yield a
prefix-compatible assistant completion are rejected rather than silently training
on system or user tokens. Qwen3.5-2B is intentionally blocked in the current
text-only loader: its multimodal architecture needs a separately qualified
runtime. See the [model card](https://huggingface.co/Qwen/Qwen3.5-2B).

FLAN-T5 small/base/large have their own encoder-decoder path. The encoder receives
one deterministic role-labelled prompt, including all requested controls; the
decoder receives only the rewritten target. No truncation of either side is
permitted in training. Use `--no-qlora` and omit `--quantize` for FLAN-T5. Base
FLAN-T5 is a promising small comparator, not a known comedy model. It may need
longer training and compact prompts, and its untrained outputs may fail the
rewrite checks. See [T5](https://huggingface.co/docs/transformers/v4.57.0/model_doc/t5)
and [sequence-to-sequence padding](https://huggingface.co/docs/transformers/v4.57.1/en/main_classes/data_collator).

## First real experiment

Run commands from an installed environment with the appropriate CUDA stack and
`.[train]`. Use an exact model repository commit SHA in place of `MODEL_SHA`.
Download permission is explicit. First run `qualify` on the hardware; its
existing smoke test supports the new architecture dispatch but has not itself
been qualified with pretrained T5. For T5, use `--no-qlora`.

```sh
gobshite qualify runs/qualification-qwen --model Qwen/Qwen3-4B-Instruct-2507 --revision MODEL_SHA --download
gobshite review-export runs/review.sqlite runs/corpus-v1
gobshite train runs/corpus-v1/train.jsonl runs/corpus-v1/eval.jsonl runs/qwen-sft --model Qwen/Qwen3-4B-Instruct-2507 --revision MODEL_SHA --qlora --download
```

Use the **same** review export for the SFT run and preference tuning. Collect
reviewed pairs in both train and eval groups before exporting. Empty preference
splits are valid review snapshots but not trainable. Manifest v2 adds SHA-256
hashes; old v1 exports are accepted with counts, source IDs, chosen-output and
rights checks but lack file-integrity hashes. The exported manifest is not a
signature or independent rights audit.

```sh
gobshite train-dpo runs/corpus-v1 runs/qwen-sft runs/qwen-dpo --epochs 1 --beta 0.1 --learning-rate 0.000005 --gradient-accumulation 8
```

To qualify in a small run, add `--max-steps 2 --gradient-accumulation 1`. DPO starts
from the completed SFT LoRA adapter, not an untrained base. It uses the cached exact
base-model commit recorded in the SFT run, with no network access and no automatic CPU
fallback. M7 allows explicit `--device cpu` for unquantized SFT parents, using FP32. Local base directories are not content-pinned and are currently excluded
from DPO and portable exports. DPO requires a reviewed winner and loser with
training rights, the same source and full style, and a winner in the corresponding
approved SFT split. It rejects changed SFT dataset hashes, overlapping source
splits, stale export hashes and duplicate/contradictory pairs.

The objective is the usual sigmoid DPO loss:
`-log sigmoid(beta * ((logp_policy(chosen) - logp_policy(rejected)) -
(logp_reference(chosen) - logp_reference(rejected))))`.
The reference is the initial SFT adapter, evaluated before any optimizer step;
only its scalar sequence log probabilities are retained, not a second copy of the
model. Target-token scores are summed, with causal shifting for decoder-only
models and unshifted target labels for T5. No prompt/padding loss is included.
The policy updates LoRA weights only. Batch size is one pair; gradient
accumulation handles the final partial batch. The two policy forwards still
retain gradients and may exceed 8GB for long sequences. Start with short examples
and an exact small-step qualification; do not silently truncate or claim 8GB fit.
Reference caching is in-memory for the current run, not a resumable checkpoint.

Completed runs record the adapter and input hashes, base revision, finite loss,
optimizer steps, configuration and peak CUDA memory. Preference accuracy refers to
positive relative reward margins on eval pairs; it is not a human humour score.
A directory without a completed `run.json` is not a qualified model.

## Independent comparison fixture

```sh
gobshite benchmark-plan runs/benchmark.jsonl
# For a faster first trial:
gobshite benchmark-plan runs/priority.jsonl --dialect brighton-town-boy --dialect east-end-cockney
gobshite benchmark-run runs/benchmark.jsonl runs/base-report.json --model Qwen/Qwen3-4B-Instruct-2507 --revision MODEL_SHA --quantize --training-export runs/corpus-v1
gobshite benchmark-run runs/benchmark.jsonl runs/sft-report.json --model Qwen/Qwen3-4B-Instruct-2507 --revision MODEL_SHA --quantize --training-export runs/corpus-v1 --adapter-run runs/qwen-sft
gobshite benchmark-run runs/benchmark.jsonl runs/dpo-report.json --model Qwen/Qwen3-4B-Instruct-2507 --revision MODEL_SHA --quantize --training-export runs/corpus-v1 --adapter-run runs/qwen-dpo
gobshite benchmark-compare runs/blind-v1 runs/base-report.json runs/sft-report.json runs/dpo-report.json
```

The bundled fixture has 180 cases built from eight new original texts: neutral
and crude for each of 79 dialects, all 19 era presets, plus three historical
fusion targets. The priority filter also includes the two fusion cases. The
fixture is evaluation-only, not a training source; it is a smoke benchmark, not
an exhaustive measure of linguistic competence. A benchmark run with a trained
adapter requires the actual training export and matching training hashes and
revision. Exact and lexical near-duplicate source overlap are rejected (M6). Semantic paraphrases and
paraphrases still require manual/similarity review. Use a larger independently
curated blind test for final decisions.

The comparison output separates `blinded.json` (source, style, alternatives,
structure checks) and `unblind.json` (model identities and case mapping). Compare
identical fixtures and generation settings. Report failures in the denominator;
unchanged outputs are counted separately. Run reports include completion rate,
structural pass counts, changed-pass counts, latency and peak CUDA allocation.
Compare by dialect, then have native/local speakers score humour, originality,
meaning/negation, register, era and dialect authenticity, without seeing the
model identities. Do not select an automatic winner from structural checks.

## Export

```sh
gobshite export-adapter runs/qwen-dpo runs/portable-dpo
gobshite rewrite --model Qwen/Qwen3-4B-Instruct-2507 --adapter runs/portable-dpo --quantize --style examples/brighton-town-boy.json --text "The plan is ineffective."
# Optional offline CPU merge; requires substantial free system RAM/disk:
gobshite export-adapter runs/qwen-dpo runs/merged-dpo --merge --dtype float32
```

Portable exports contain only the local LoRA safetensors/config, supported
tokenizer files and a hash manifest. The base revision is pinned in the adapter
config and local inference rejects a conflicting model/revision. The merge path
loads the original unquantized base on CPU and uses PEFT safe merge, not a
roundtrip through a quantized model. Actual pretrained merge/reload and output
parity need qualification. A merged model is stored as ordinary HF safetensors.
GGUF conversion, quantization parity, content-pinned local base manifests,
restartable DPO, dedicated Qwen3.5 loader and a full independent quality benchmark
remain future work. Nothing is uploaded, published or redistributed automatically.
See [PEFT checkpoint format](https://huggingface.co/docs/peft/developer_guides/checkpoint).


## Continuous daemon-managed retraining

The authenticated daemon now owns an opt-in training controller. It checks the
configured workspace-relative review journal every minute when idle. It freezes
a complete approved, deduplicated, source-cluster-disjoint corpus snapshot,
launches a fresh LoRA/QLoRA SFT fit from the pinned base model (all configured
epochs, not incremental updates to a deployed adapter), and retains separate
artifacts and job receipts. Pending source discoveries, raw audio, pending
Geezer pair proposals and unreviewed material never enter training automatically.
Reviewed pairs must first be admitted into the configured review journal via the
normal review workflow.

After merging and restarting the idle daemon, inspect its policy with uv:

```sh
uv run --no-sync gobshite training status
uv run --no-sync gobshite training configure --journal runs/review.sqlite \
  --model google/flan-t5-small --pin-cached --device cpu --no-qlora \
  --min-examples 50 --interval-seconds 21600 --enabled
uv run --no-sync gobshite training watch
```

The journal must already exist inside the daemon workspace, not necessarily the
checkout. `--pin-cached` resolves the cached model revision locally without
downloading; alternatively specify an exact 40-character `--revision`.
Install the required optional training dependencies and cache the model
explicitly if necessary. Enabling is refused without a pinned base and existing
journal. CPU FLAN-T5 Small is a conservative example, not a model recommendation
or quality qualification. Choose a qualified CUDA/QLoRA recipe if available.

Change settings while the daemon runs:

```sh
uv run --no-sync gobshite training configure --learning-rates 0.00005 0.0001 0.0002
uv run --no-sync gobshite training configure --rank 16 --epochs 3
uv run --no-sync gobshite training configure --no-enabled
```

Settings are persistent SQLite patches and wake the controller immediately.
Active jobs retain their frozen optimizer recipe. Live progress includes step,
epoch, logged learning rate, loss and evaluation loss when available. New
snapshots try the best learning rate from a previous compatible recipe first,
then the other configured rates, with at most five distinct rates per corpus
and recipe. Scores are compared only within the same cohort. The default
minimum interval is six hours between trial reservations; minimum disk space
is 4 GiB. The controller checks for idle queue, sufficient distinct approved
examples, independent splits and current dataset hashes before training. A
corpus change before subprocess launch blocks stale scheduled work. Existing
manual job operations are unaffected. Running training occupies the shared
worker until it finishes, so newly arriving interactive jobs may queue; there
is no preemption or parallel GPU training. Disabling prevents future automatic
submissions and blocks managed work not yet launched; it does not kill an active
trainer. Interrupted or failed trial identities are not automatically repeated.

The status endpoint `GET /v1/training` returns the current settings, latest
scheduler cycle, recent trial IDs, live metrics and best observed candidate per
cohort. `GET/POST /v1/training/settings` reads/patches policy. The doctor also
reports controller status. Trials remain private under
`continuous-training/<trial-id>/` in the workspace. Evaluation loss is not a
measure of humour, factual fidelity or dialect authenticity. Automatic qualification and review-gated promotion are described below. Model-load changes the running resident
model, not the boot configuration. This milestone does not implement full
base-weight training, DPO scheduling, streaming optimizer mutation or unattended production model promotion. No actual pretrained training has been executed
as part of this change.


## Benchmark-qualified promotion

The controller schedules the strongest completed SFT trial on the existing
fixed independent fixture and compares it with the pinned serving model.
The serving configuration must use the same model, revision, device and
quantization. Previously deployed managed adapters are compared using their own
verified training export; a manual adapter without managed provenance blocks
automatic qualification. New approved examples are allowed, but a removed
or edited prior approval blocks comparison with that prior adapter. Benchmark
sources must not overlap either training split.

For the default unadapted serving model, once the training policy has an exact
cached revision, explicitly pin it:

```sh
uv run --no-sync gobshite training pin-serving
uv run --no-sync gobshite training watch
```

Pinning queues a model-load job. It does not overwrite a different revision
or adapter. Wait for the job to succeed. The controller creates separate
reference/candidate reports and durable idempotent job identities. It requires
all candidate cases to complete, no regression in structural or changed-output
passes, and at least one changed passing output. It never claims these scores
establish humour, meaning or dialect quality.

Review both full reports at the workspace-relative paths printed by
`gobshite training status`. Review the independent outputs and current
rights before explicitly approving the qualification:

```sh
uv run --no-sync gobshite training approve QUALIFICATION_ID \
  --reviewer "YOUR NAME" --note "Document actual meaning, dialect, humour and rights review"
```

The controller automatically queues model-load for the current strongest
candidate after approval. It rechecks the live corpus, serving configuration,
adapter and report hashes at execution; obsolete or altered qualifications
cannot be promoted. An approved weaker trial may be superseded by a stronger
trial before loading and requires review of the new candidate. A failed
qualification or promotion is not silently retried. Promotion changes the
running resident model only: restart still uses the operator's boot settings.
There is no unattended promotion or automatic rollback of an already deployed
adapter if rights are later revoked; inspect the status and explicitly switch
models when required. Resource jobs still share the single worker. Full
pretrained training and live benchmark qualification have not been verified.


## Incremental adapter updates between fresh fits

After updating and restarting an idle daemon, enable incremental mode on an
already configured continuous training policy:

```sh
uv run --no-sync gobshite training configure --incremental-enabled \
  --incremental-min-new 5 --incremental-interval-seconds 900 \
  --incremental-replay-examples 64 --incremental-learning-rate 0.00002 \
  --incremental-epochs 1
uv run --no-sync gobshite training watch
```

The existing settings migration preserves all previous policy values. A
verified currently serving managed SFT adapter, compatible base revision,
rank and quantization are required. All previous approved records must
still be present. The new full source-disjoint train split must contain all
previous train examples, including those inherited by earlier incremental
updates. Otherwise incremental mode is skipped; fresh SFT remains available.
At least the configured number of new distinct train examples (not just new
discovery metadata or eval examples) must be present.

The trainer loads the verified parent LoRA as trainable, starts a new optimizer,
uses all newly eligible train examples plus deterministic dialect-balanced
replay, and records the selected example hash, counts and parent report hash.
The full train/eval export stays intact as a conservative record of inherited
training exposure. The serving adapter is never edited in place. Parent
artifacts and replay lineage are rechecked during qualification. Incremental
candidates are independently benchmarked and require the existing explicit
approval before loading. Full-corpus retraining takes priority when due; the
short update interval applies between full runs. No loss comparisons are made
across incremental and fresh-fit cohorts.

Disable incremental submissions live with `training configure
--no-incremental-enabled`; this does not interrupt an already running trainer.
Replay reduces, but cannot guarantee prevention of, catastrophic forgetting.
A changed split may make incremental updates unavailable until a fresh run
completes. This is adapter warm-start training, not a streaming optimizer or
full base-weight update. Actual GPU/CPU incremental fitting and promotion
require qualification on the deployment host.


## Continuous preference learning (DPO)

The daemon can now schedule DPO automatically after a managed SFT adapter is
serving. Enable the preference controller without restarting the daemon:

```sh
uv run --no-sync gobshite training configure --dpo-enabled \
  --dpo-min-train-pairs 8 --dpo-min-eval-pairs 2 \
  --dpo-interval-seconds 1800 --dpo-beta 0.1 \
  --dpo-learning-rate 0.000005 --dpo-epochs 1
uv run --no-sync gobshite training watch
```

The continuous training controller must already be enabled. DPO is separately
opt-in and the defaults migrate without changing existing policies. Preference
pairs must have been explicitly recorded using the review journal's normal
preference workflow, with rights established for both alternatives. Pending
pairs, implicit thumbs-up ratings, and unreviewed synthetic data are not
eligible. Counts are deduplicated, and there must be sufficient pairs in
both the train and holdout splits.

The controller starts from the currently serving verified SFT adapter; when
DPO is already serving, subsequent DPO trials restart from its original
SFT parent rather than repeatedly changing the frozen reference. The parent
must use the exact current joint SFT split. A change to the approved SFT
corpus requires a fresh compatible SFT run and promotion before DPO resumes.
Preference changes alone create a new DPO trial identity; tuning parameters,
parent report hash, active preference digest and the reviewed export hashes
are pinned. The existing job journal prevents duplicate submissions. DPO
trials have their own cadence and do not reset the full SFT retraining clock.

The status and watch commands expose the DPO phase (reference scoring,
training, evaluation), optimizer step, loss, learning rate, completed
preference accuracy, parent trial and pair counts. DPO loss is not compared
directly with SFT loss. Independent benchmark qualification and explicit
quality/rights approval still apply before promotion. A serving DPO adapter
is not automatically replaced by SFT on the same corpus. Stale or withdrawn
preference reviews prevent further qualification against that adapter; the
operator must explicitly replace it if already serving. Automatic rollback
is not implemented. Incremental SFT warm-start from a DPO adapter is not
supported; new approved SFT data can trigger fresh SFT instead.

Disable future DPO work and promotions using
`gobshite training configure --no-dpo-enabled`. Active optimization is not
interrupted. Changes to beta, learning rate and other tuning parameters apply
to subsequent trials. This is reviewed, scheduled preference optimization,
not unattended online reward learning. Actual model fitting and promotion
require deployment-host qualification.


## Continuous regional training intake

The collection pipeline now has a direct, opt-in bridge to the configured
review journal. After updating an idle daemon, enable it with:

```sh
uv run --no-sync gobshite training configure --intake-enabled
uv run --no-sync gobshite training intake --limit 20
uv run --no-sync gobshite-doctor
```

The existing collection watches and training policy are preserved. The intake
command includes a paginated view of discovered publication metadata,
regional plan counts, speech sample status, current neutral-pair proposals,
registry-reviewed pairs, journal status and the next required action.
Continue pagination using the returned publication cursor with `--after`.

Discovery itself is metadata only. Before a publication can become a training
sample, record specific source permission, reviewed speaker attribution and
certification, and an attributed regional manifest as described in
[regional intake](regional-intake.md). Supply locally permitted, hash-pinned WAV
ranges and a provisioned StemLab-compatible ASR model, or a permitted
transcript. The existing scheduler processes approved manifests and can
propose neutral counterparts after the transcript is approved. A human must
review the neutral text, its rights and all style controls in the registry.
The bridge scans up to 100 completed registry pair revisions per controller
cycle, importing them into the configured journal as **pending**, not approved.
It does not use unreviewed model proposals or research-exception-only material.
Repeated imports are idempotent; no duplicate candidate is created.

Review the exact original transcript and neutral counterpart in the journal
using the existing review workflow. The imported provenance retains speaker,
certification, grant, sample revision and source-family identity. Approve only
after the usual meaning, dialect/era, style/humour and rights checks; use the
rights basis in the registry export. Corrections to authentic speech must
be made in the registry before a new pair revision is imported. The bridge
does not automatically approve any data, grant permission, acquire platform
media or provision an ASR model.

Managed SFT, incremental, DPO and qualification snapshots independently
recheck live registry eligibility, exact sample revision, source and target,
style, and original provenance, including manually imported certified-geezer
rows. Revoked/expired grants, withdrawn certification, changed/deleted
samples and edited authentic outputs are excluded; dependent preferences
are removed from managed snapshots. This check remains enabled even if
automatic transfer is disabled. Journal history is retained; the ordinary
standalone journal export is not a live registry audit. Existing exported
artifacts or running/deployed weights are not erased or automatically
rolled back. Use the existing withdrawal/audit and artifact retention
procedures where required.

The training scheduler only begins fitting once the resulting eligible,
distinct reviewed corpus meets its configured threshold and split checks.
Neither metadata counts nor the number of neutral proposals count towards
training readiness. Live ASR and permitted media acquisition on Jayne remain
to be qualified.
