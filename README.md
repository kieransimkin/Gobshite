# Gobshite

**Sound stupid. Stay faithful to the source.**

Gobshite is a controllable British comedy text-to-text style-transfer engine. It preserves the original text's meaning, structure and factual commitments while simplifying the language and generating ridiculous metaphors, filthy wordplay, inventive insults, rhymes and alliteration. Target anything from Shakespearean-inspired theatrical abuse to contemporary Scouse, East End Cockney, Brighton town-boy and other regional targets, or explicitly fuse periods and dialects.

**Status: 0.1.0, M7 initial CPU training evidence and explicit device qualification.** The package includes a runnable CLI, prompt construction, retrieval, heuristic validation, original seed pairs, dataset tooling, local Hugging Face model inference, a FlowProviders teacher integration and an optional completion-only LoRA/QLoRA training entrypoint. No trained Gobshite weights ship with this commit. The bundled examples are illustrative, not authenticated dialect transcriptions. Strict historical generation is not yet qualified.

## Certified Geezers

An opt-in dialect contributor register with 116 research nominations across all 79
regional targets. See [the full roster](docs/certified-geezers-roster.md) and
[certification, permissions, transcript ingestion and REST resources](docs/certified-geezers.md).
No person is certified or licensed by the bundled metadata.

## Academic research manuscript

Research-relevant contributions must maintain the manuscript, citations and experimental evidence in the same pull request. See the [contributor guidelines](CONTRIBUTING.md#manuscript-maintenance) and [agent rules](AGENTS.md#journal-research-record).

See the [living journal manuscript](docs/paper/manuscript.md), [bibliography and source ledger](docs/paper/references.md) and [experiment evidence register](docs/paper/evidence.md) and [figure and graphics register](docs/paper/figures.md). The draft distinguishes repository-reported measurements, implemented methods, publisher evidence and planned experiments; no journal submission or speech-synthesis quality result is claimed.

## Local radio acoustic analysis

See the [regional speech synthesis pipeline technical design](docs/speech-synthesis-pipeline.md) for the proposed cross-project roadmap, responsibilities, qualification gates and corpus handoff. Speech-synthesis model training belongs exclusively to [TuneMoves](https://github.com/kieransimkin/TuneMoves); existing corpus wire identifiers remain unchanged.

Radio sampling uses the shared StemLab speech/music/singing event classifier
through the optional `radio` extra, which also includes StemLab local speech/ASR
for permissioned radio transcription. Install `.[radio]` to use both (StemLab
1.18.2 or newer within the supported major version). Gobshite owns regional accent classification,
review, scheduling and retention policy. Existing radio configuration schemas
remain supported; the shared backend changes the qualification protocol, so
previous acoustic qualification receipts must be regenerated.
See [regional intake](docs/regional-intake.md) for setup and evidence requirements.

Use `radio-transcript-review-init` and `radio-transcript-review-import` for a
separate, human-corrected training-candidate plan. Both exclude supplied held-out
plans; registry import requires existing speaker certification and exact-source
training permission and leaves samples pending. ASR text and corrected text
remain distinct; no training is started by intake.

Use `radio-transcript-evaluate` to score a dedicated held-out ASR plan against
reviewed reference transcripts. It reports WER, group-balanced WER, timing
coverage and missing receipts without running inference or granting training rights.

## Persistent daemon / REST API

Gobshite exposes all headless functionality through its local authenticated REST
job service, with resident model reuse, durable queues and training subprocesses.
Run `gobshite daemon-start` for a detached user process or `gobshite serve` for a
foreground supervised service. Set `GOBSHITE_API_TOKEN` to a random secret first.
Use `gobshite daemon-status` and `gobshite daemon-stop` for lifecycle control.
See [daemon and REST API](docs/daemon.md) for the 48 operation schemas, API client,
workspace and model configuration, restart behaviour and OS deployment examples.
The standalone CLI and desktop remain supported; the daemon is loopback-only.

## X answer bot

An optional on-demand X worker uses the resident Gobshite REST model. Mention
its account with a message to rewrite it, or mention it alone in a reply to
rewrite the immediate parent. It selects a random dialect, era and comedy
profile, answers only the summoner, persists duplicate protection and honors
STOP/START. Preview is the default; live deployment requires an authorised
bot token, documented X approval and operator output qualification.
See [X answer service setup and operation](docs/xbot.md).

On Linux, `./scripts/install-linux-services.sh --enable` installs and starts the
REST user service. Configure the X account and then use `--enable-xbot` to
enable both. See [Linux startup and systemd deployment](docs/linux-services.md)
for boot-time lingering, private credentials, model selection and supervision.

## Quick start

Python 3.12+ is required. No GPU, account, API key or network access is needed for the installed core CLI or its tests. Install the project into a virtual environment:

```sh
python -m venv .venv
# Linux/macOS/WSL:
. .venv/bin/activate
# Windows PowerShell instead: .venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pytest
```

Alternatively, with `uv` already installed, `./scripts/bootstrap.sh` or `powershell -File scripts/bootstrap.ps1` sets up the development environment. The scripts do not alter global Git configuration or download and execute arbitrary installers.

Explore the controls without loading a model:

```sh
gobshite styles
gobshite lexicon --era shakespearean --register theatrical
gobshite prompt --text "The manager made poor decisions and is blaming the staff." --style examples/shakespearean.json
gobshite prompt --text "The manager made poor decisions and is blaming the staff." --style examples/scouse.json
gobshite prompt --text "The manager made poor decisions and is blaming the staff." --style examples/scouse-bard.json
```

The following are bundled illustrative seed outputs, **not results from a trained model**:

| Target | Rewrite |
|---|---|
| General British | The manager's made a right balls-up and is pinning it on the staff. |
| Scouse | The gaffer's made a proper show of himself, the divvy, and now he's blaming the staff. |
| Shakespearean-inspired | The manager hath made a pudding of his judgements, and now would lay the blame upon his servants. |
| Fusion | Hark, the gaffer's a proper divvy: he hath made a balls-up of his judgements and now blameth the staff. |

## Creative desktop and integrations

```sh
python -m pip install -e ".[local]"
gobshite desktop
```

The desktop offers all regional and historical controls, multiple alternatives,
local model/adapter management, lyric diagnostics and opt-in review collection.
See [the desktop guide](docs/desktop.md) for screenshots of the running fixture UI,
local-only JSONL batch mode, pronunciation annotations and the authenticated
loopback API. No trained model is included; actual pretrained inference on Dragon
remains to be qualified.

## Actual model inference

Install compatible PyTorch/CUDA for your hardware first (see [PyTorch](https://pytorch.org/get-started/locally/)). Then:

```sh
python -m pip install -e ".[local]"
gobshite rewrite --text "The manager made poor decisions and is blaming the staff." --style examples/scouse.json --model Qwen/Qwen3-4B-Instruct-2507 --quantize --download --candidates 3 --json
```

`--download` explicitly permits Hugging Face downloads; otherwise cached or local model paths are required. The default model is Qwen3-4B-Instruct-2507, without a Gobshite adapter until one is trained. On an 8GB RTX 4060 Ti, use `--quantize` for 4-bit CUDA inference; actual VRAM and driver support must be tested. Smaller instruct models may fit more readily. The CLI accepts `--adapter path/to/adapter`, `--file input.txt` or `--stdin`, and returns the first candidate passing deterministic validation unless `--json` is selected. No valid candidate returns exit status 2. `--json` exposes failures for inspection. Passing validation is not proof of meaning preservation or humour.

## Teacher models and dataset generation

All hosted inference goes through [FlowProviders](https://github.com/kieransimkin/FlowProviders), not direct vendor SDKs. This initial adapter targets its 0.2 universal API; install a compatible reviewed wheel or checkout if that release is not yet available. The `hosted` extra declares the expected version range.

```sh
python -m pip install -e ".[hosted]"
gobshite generate examples/sources.jsonl runs/teacher.jsonl --backend flowproviders --provider groq --model YOUR_APPROVED_MODEL_ID --allow-hosted --limit 2 --candidates 3
```

The model ID and provider must be explicitly selected. `--allow-hosted` authorizes sending input text to that provider and potentially billable calls; it is not a free-quota guarantee. Supply credentials through FlowProviders' supported environment/vault integrations. No fallback, automatic paid retry or account rotation. `--protocol` selects OpenAI-compatible, Anthropic or Gemini native shapes. Check provider-specific model controls before use. The integration is implemented against upstream source but has not made live API calls in this commit.

Generated candidates are pending, with training rights unverified. Review source and teacher terms, factual fidelity, regional accuracy, humour and structural validation before marking records approved and setting explicit training rights. No automatic approval. See [dataset schema](docs/dataset.md).

### Resumable teacher batches

For larger runs, prefer `batch-plan`, `batch-run`, `batch-status` and `batch-export`.
These commands freeze requests before submission and durably checkpoint each
result. No uncertain request is automatically retried. See [durable teacher
batches](docs/dataset.md#durable-teacher-batches-recommended) for commands,
consent and recovery details.

## First training experiment

The original seed corpus has 49 source/rewrite pairs grouped by 16 distinct source texts. It is a pipeline smoke dataset, **not enough to train a robust comedy model**. It contains illustrative project-authored examples; professional/native-speaker review is still needed.

```sh
gobshite seed > seed.jsonl
gobshite prepare seed.jsonl runs/seed-split
python -m pip install -e ".[train]"
gobshite train runs/seed-split/train.jsonl runs/seed-split/eval.jsonl runs/first-adapter --model Qwen/Qwen3-4B-Instruct-2507 --download --max-length 1024 --max-steps 2
```

PowerShell users can use `gobshite seed | Set-Content -Encoding utf8 seed.jsonl` (UTF-8 BOM accepted). The optional training entrypoint uses Transformers and PEFT directly: CUDA, NF4 QLoRA by default, rank 16, alpha 32, gradient accumulation 16, learning rate 1e-4 and completion-only labels. It fails on overlong examples rather than truncating them. Use `--no-qlora` for a BF16/FP16 LoRA experiment on a suitably small model. `--max-steps 2` is only a GPU smoke check; omit it for a full run on a sufficiently large corpus. Actual pretrained model and GPU training are not yet verified. CPU LoRA is available with `--device cpu --no-qlora` and the `cpu` extra. The `run.json` captures model/revision and training settings.

### Qualify Dragon before longer training

```sh
gobshite qualify runs/dragon-qwen4b --model Qwen/Qwen3-4B-Instruct-2507 --revision YOUR_MODEL_COMMIT_SHA --download
```

Supply a real, exact model revision. This runs a baseline, two-step SFT smoke
and offline adapter reload in separate processes and writes auditable reports.
It refuses to substitute CPU for CUDA and does not certify comedy quality.
See [qualification instructions](docs/qualification.md) for prerequisites and
report interpretation. No real GPU pass is claimed by the offline test suite.

### M7 measured CPU experiment

A 97,315-parameter, randomly initialized CPU byte Transformer was actually
trained for 120 steps on the 49 approved/original repository seed rows (39 train,
10 held out). Its held-out loss fell from 5.7915 to 2.6745, but it completed **zero
of ten** held-out generations. Saved weights reloaded with matching loss and
outputs. This is an engineering smoke experiment, not a usable rewrite model.

See [training evidence and the pinned FLAN-T5 Small trial](docs/training-evidence.md)
for reproduction, explicit CPU/GPU qualification commands and limitations.
`gobshite hardware-probe` records local CUDA and available GPU memory evidence.
Pretrained model qualification and reviewed corpus growth remain outstanding.

## Design

- Independent regional dialect, era/decade, optional specific year, register, authenticity and intensity controls; explicit cross-era/dialect fusion.
- Dialect is independent of stupidity. Phonetic spelling is optional and separate from idiom and grammar.
- Preservation of facts is non-negotiable. Deterministic checks enforce numbers, URLs, protected terms, line layout and Markdown-like markers. Semantics, humour, prosody and authenticity require more sophisticated evaluation and human review.
- Local lexical retrieval distinguishes illustrative, invented, referenced and dated observations. Strict mode requires exact regional and period evidence, and does not certify output.
- Shared conditional fine-tuning first; optional specialist adapters only after measuring weaknesses. See [development plan](docs/roadmap.md), [research register](docs/research.md), and [contributor guidelines](CONTRIBUTING.md) and [agent rules](AGENTS.md).

No trained weights or live provider results are included, and no license choice is imposed by the package. Set the project license before distributing it; verify source/teacher/model licences separately.

## Regional coverage (M2)

Gobshite now has 79 selectable editorial dialect/voice profiles across England,
Scotland, Wales and Northern Ireland, including priority **East End Cockney**
and **Brighton town-boy** voices. Profiles remain independent of era and comedy
intensity. Native-speaker review and GPU model qualification are pending.

```sh
gobshite dialects
gobshite prompt --style examples/brighton-town-boy.json --text "This update is a mess."
gobshite prompt --style examples/east-end-cockney.json --text "This update is a mess."
gobshite regional-plan examples/sources.jsonl runs/region-plan.jsonl
```

The expanded evidence pack records dates as observations, not earliest/latest
claims. `lexicon-import`, `lexicon-sources` and `lexicon-audit` support reviewed
local extension and heuristic evidence checks. `regional-seed` exports pending
original contrast pairs. See [regional language and evidence](docs/regional-language.md)
for source rights, usage, audit limitations and balanced batch planning.


## Corpus review and teacher ensembles (M3)

Try the offline reviewer immediately with the original pending demonstration set:

```sh
gobshite review-init runs/review.sqlite
gobshite review-import runs/review.sqlite examples/review-demo.jsonl
gobshite review-gui runs/review.sqlite
```

![Gobshite desktop reviewer: Brighton town-boy queue](docs/screenshots/reviewer.png)

The Tk workstation includes all dialect and era filters, priority East End
Cockney and Brighton town-boy queues, blinded side-by-side candidates, edits,
explicit human checks and rights evidence, rejection reasons and preference
labels. It never runs inference or trains a model. `ensemble-plan` creates
multiple bounded durable teacher journals offline; actual hosted submissions
still require explicit approval via FlowProviders. Export approved SFT and
reviewed DPO pairs together with `review-export`; both share one source split.
See [corpus review and ensemble guide](docs/review.md) for installation, rights,
commands and limitations. The screenshot and desktop smoke test were produced
on Linux/Xvfb; Windows and macOS desktop behaviour remains unqualified.

## Model training and comparison (M4)

`gobshite models` lists the supported architecture candidates. FLAN-T5 now uses
a separate encoder-decoder inference/SFT path (`--no-qlora` for training).
`train-dpo` starts from a completed, pinned SFT run and its exact joint review
export, caching reference scores before preference updates. `benchmark-plan`
provides 180 evaluation-only cases across all 79 dialects, the historical presets
and fusion targets; `benchmark-run` and `benchmark-compare` compare the same
fixture, structural fidelity and timing with blinded alternatives for review.
`export-adapter` packages local adapters or optionally merges an unquantized
base on CPU. See [M4 training and comparison guide](docs/model-training.md) for
commands, data gates, model caveats and validation status. No pretrained-model
GPU/DPO quality or merged-weight reload qualification has been completed.

## M6: build a real corpus

`gobshite corpus-sources` emits 120 original AI-assisted source fixtures and
`gobshite corpus-seed` emits 144 pending candidate rewrites. None is automatically
approved. `gobshite corpus-plan runs/corpus-plan` creates a 4,880-request
sharded plan covering all 79 regional profiles, 19 eras, priority Brighton and
East End Cockney, fusion and independent technique contrast pairs.
`corpus-teachers` freezes the existing FlowProviders/local teacher journals
with a global explicit call-count limit; `corpus-coverage` measures actual
imported and approved review groups. New exports cluster near-duplicates and
explicit source families before assigning a joint SFT/DPO split.
See [corpus construction](docs/corpus-construction.md). No large-scale teacher
execution, rights adjudication or trained weights yet.

## M10: Certified Geezer publication intake

Discover newly published material from verified official public profiles using
a persistent YouTube Atom feed watcher or approved platform connector manifests.
The starter catalogue includes 23 public profile references across 11 nominated
speakers, including Danny Dyer, Micky Flanagan and ArrDee. Watches are disabled
initially; publication discovery does not constitute training rights. Batch
import attributed, permitted transcripts or submit an optional local WAV-range
`geezer-transcribe` job; all results are pending review. A documented legal
exception may be recorded for restricted speech research exports without
misrepresenting it as a licence. See [intake and REST API guide](docs/geezer-intake.md).

## M11: StemLab and native social connectors

The official-profile research catalogue now includes 85 references across 31
nominees (58 exact links; 29 nominees with exact links). Audit all 116 nominees
through `/v1/geezers/intake/profile-coverage`. Native Bluesky and X discovery
join YouTube; other networks use approved connector manifests. All watches
remain opt-in; X API usage additionally requires host billing authorisation.

Install the optional `asr` extra to use StemLab for attributed audio-range
analysis, VAD, transcription and source-clock word evidence. Review confidence
and repetition flags against the supplied recording. `geezer-propose-pairs`
uses a cached local model to propose neutral equivalents and independent style
scores for eligible approved speech, without changing the original transcript
or automatically approving training pairs. See the
[intake guide](docs/geezer-intake.md). Live platform access, actual ASR and
pretrained neutralisation remain unqualified.

### M12: approved media and social discovery

Facebook Pages, Instagram Business Discovery, Threads profile discovery and
creator-authorised TikTok Display API adapters now complement the existing
YouTube, Bluesky and X watches. Use the approved-media inventory and
`geezer-acquire-media` / `geezer-transcribe-turns` daemon jobs for verified WAV
assets and reviewed speaker turns. StemLab remains the audio analysis backend.
See [approved media and connectors](docs/geezer-media.md) for configuration,
permissions, source provenance and current limitations.

### Regional publisher research and audio evidence

See [regional intake and the audio evidence library](docs/regional-intake.md)
for the 139-source research catalogue, recurring approved publisher discovery,
StemLab-assisted attributed transcription, and reference-only clips of regional
expressions and delivery. All watches start disabled; audio retention and text
training have independent permissions and review.

### Acoustic evidence (optional)

Install `.[acoustic]` to enable StemLab SwiftF0 reference-clip suggestions. See
[regional intake and acoustic analysis](docs/regional-intake.md#optional-acoustic-vocal-flourish-analysis-m14).
For private LAN access, see [Linux startup services](docs/linux-services.md#optional-trusted-lan-listener).
