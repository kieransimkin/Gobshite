# Gobshite development plan

## M0 — initial commit (implemented)
- Python package, CLI, 16+ historical presets and 40+ dialect targets, style JSON, 10 independent intensity controls and explicit fusion.
- Original seed corpus, labelled lexical suggestions, deterministic validation and source-grouped splits.
- Optional local instruct-model inference and FlowProviders hosted teacher path; bounded requests, explicit consent and pending dataset candidates.
- Completion-only PEFT LoRA/QLoRA runner, preference-record export helper, tests, OS matrix, build checks and repository hygiene.
- No trained weights or live-provider/GPU qualification yet.

## M1 — hardware and baseline qualification (Dragon CUDA mechanism demonstrated; quality failed)

Implemented: `qualify` with pinned revisions, isolated stages, report and logs;
training metadata including finite-loss/step evidence, dataset hashes and CUDA
peak allocation; resumable SQLite teacher batch planning, execution, status
and pending export. See [qualification](qualification.md) and [dataset](dataset.md).
Still pending: comparative model tests, Windows/WSL environment parity, system
RAM profiling, validated dependency lock and live provider qualification.
1. Run local Qwen3-4B-Instruct-2507 4-bit inference on Dragon (RTX 4060 Ti 8GB, 32GB RAM). Test Windows and WSL CUDA, monitor peak VRAM/RAM, context, time, and exact command/version. Qualify optional dependencies and lock the working GPU stack. Avoid silently falling back to CPU or another model.
2. Compare prompted baseline with Qwen3.5-2B BF16 LoRA candidate, SmolLM3-3B, Qwen3-1.7B, and a smaller FLAN-T5 text-to-text architecture (requires distinct seq2seq training/inference path). Verify model and quantization compatibility before adding presets.
3. Run two-step SFT smoke on original data; inspect completion masks, adapter load, exact model revision, output and memory. Test model export and offline inference before attempting longer runs.
4. Qualify FlowProviders 0.2 against a reviewed release and mocked/live approved routes. Record usage, per-call limits and cost policy; no automatic retries. Add resumable dataset generation with idempotent source/style/teacher IDs, checkpointed successes and cancellation.

## M2 — dialect and historical evidence (foundations implemented; corpus qualification pending)

Implemented: 79 editorial profiles, explicit East End Cockney and Brighton town-boy priority targets, versioned local lexicon packs, dated observation retrieval, heuristic lexical audit, rights-tagged source registry, balanced matrix planning and 45 pending contrast rows. See [regional language and evidence](regional-language.md). Large-scale licensed ingestion and native/historical review remain pending.
- Treat dialect/era/register as separate; add historical geographic names, timelines, dialect genealogies and aliases. Old/Middle English and Scots need appropriate language support; distinguish accessible period-inspired rendering from genuine historical translation.
- Ingest licensed original/public-domain/permissioned texts, citations and vocabulary into a versioned local lexical database. Record source edition, page/entry, geography, time ranges, registers, morphology, spellings, meanings, profanity and attestation uncertainty. Strict mode must require documented compatibility and report insufficient evidence rather than claiming accuracy.
- Cover all prominent UK regional families and subvarieties, with East End Cockney and Brighton town-boy as explicit high-priority targets alongside Scouse, MLE, Geordie, Yorkshire, Brummie/Black Country, Bristolian, Sussex, Scots, Welsh English and Northern Irish varieties. Use native-speaker review and historical linguistic expertise rather than stereotypes. Build period contrast pairs (Tudor, Restoration, Georgian, Victorian, wartime, post-war, modern decades). Never equate dialect with low intelligence.

## M3 — training corpus and review (workflow implemented; corpus growth pending)

Implemented: bounded offline multi-teacher ensemble planner using durable M1
journals, append-only local review journal and CLI, desktop Tk reviewer with
blinded candidate order, all dialect/era queues and dedicated Brighton/Cockney
shortcuts, edited approvals, rights evidence, reason codes, explicit preference
comparisons, stale-label invalidation and joint SFT/DPO source-group export.
Includes 12 original pending demonstration candidates, an actual application
screenshot and automated offline review/GUI tests. See [corpus review](review.md).
Live teacher corpus generation, rights verification, native-speaker review,
near-duplicate clustering, independent benchmarks and GPU training remain pending.

- Start with 500 carefully reviewed examples, then 3–5k for initial SFT, 15k for expansion, potentially 50–100k balanced pairs. These are targets, not measured thresholds.
- Use FlowProviders teacher ensembles and explicit teacher-output training permissions. Generate contrastive same-source examples across era/dialect/strengths, both serious and humorous. Include lists, headings, essays, code-adjacent text, technical prose, poetry, rap and song lyrics. Retain source order and content.
- Cover simile, absurdity, bathos, euphemism, creative swearing, rhyme, alliteration, malapropism, anthropomorphism, compound insults, literalism and understatement. Separate profanity, readability, dialect and silliness controls.
- Local reviewer UI with blinded randomized candidates, edit/approve/reject, paired preferences, reason codes, provenance and export. Target 20k preference pairs eventually. Avoid source leakage and teacher memorization.

## M4 — train and measure (implementation foundations; real model qualification pending)

Implemented: explicit candidate registry, FLAN-T5 encoder-decoder SFT/inference,
LoRA DPO using cached initial-SFT reference scores, joint review export hash
verification, 180-case evaluation-only benchmark with blinded comparisons,
portable pinned PEFT export and optional offline unquantized CPU merge. See
[model training](model-training.md). The objective and optimizer are locally
CPU-tested; the Dragon FLAN-T5 Small CUDA two-step fit/reload is reported successful,
but its generation qualification failed. Large corpus training, human quality
scores, Qwen3.5 multimodal support and GGUF remain pending.

- Compare prompting, shared SFT, and preference tuning (DPO) using same held-out groups and data budget. Add seq2seq model path for FLAN-T5; benchmark smaller causal models on quality/latency/memory. Use separate dialect adapters only for demonstrated weaknesses, and test fusion explicitly.
- Training defaults: NF4 4-bit QLoRA for Qwen3-4B, BF16 LoRA for compatible smaller models, rank 16, alpha 32, 1024 context, microbatch 1, accumulation 16, 1e-4, 2–3 epochs. Tune against real hardware. Record dataset hash, model revision, package lock, seed, peak memory and checkpoint metrics.
- Meaning and structure hard gates: entities, quantities, uncertainty, negation, order. Score passing candidates for meaning 25%, humour 25%, authenticity 15%, structure 15%, originality 10%, style controls 5%, readability 5%; calibrate with humans. Test zero intensity, controls monotonicity, unseen combinations, repetitions and anachronisms. Human review dominates on authenticity and humour.
- Export LoRA safetensors, optional merged weights, quantized GGUF via verified llama.cpp conversion. Verify adapter base revision and compare quality after quantization. Publish model card, evaluation report and limitations; do not distribute unlicensed data.

## M5 — product and integrations (local product foundations implemented)

Implemented: Tk creative workbench, all style controls, local model session and
verified PEFT/merged export selection, alternatives and explicit pending-review
queueing, local JSONL batch and native authenticated loopback API. Lyric mode
checks structure and section labels, reports approximate syllables and compares
annotated rhymes/stress. See [desktop guide](desktop.md). Screenshots and fixture
UI/API tests are implemented; no pretrained model output or live integration is
claimed. Remaining: Dragon qualification and real corpus training, robust native
British pronunciation resources, mid-generation cancellation, model conversion
and quantization, Potbot/DanceFlow integrations and release qualification.

- CLI batch processing, local API bound to localhost by default, and desktop GUI with selectable era, year, dialect, register, fusion, style sliders, source/output side-by-side, candidate review and model management. Screenshots required for every new UI feature; video preferred.
- Lyric mode: preserve stanza/line structure, rhyme scheme, approximate syllables and stress. Use phonetic lexicons and confidence indicators, with manual review. Add song/rap pipeline hooks without silently rewriting originals.
- Evaluate integration with Potbot and other DanceFlow tools. External services must route through FlowProviders; no vendor-specific hidden billing. Release scripts, signed artifacts where configured, CI smoke tests and clear migration documentation.

## M6 — corpus construction (starter corpus and offline planning implemented)

120 original multi-genre source fixtures, 144 pending contrast rewrites, 176
lexical suggestions across all 79 profiles, dated Grose/Hotten observations,
sharded default 4,880 request plan across all 19 eras, priority quotas, fusion
and isolated technique pairs, aggregate teacher call cap, actual review coverage
and lexical/explicit-family split grouping. See [corpus construction](corpus-construction.md).
Remaining: rights checks, native-speaker review, executing approved teacher calls,
balanced approved corpus at scale. No live model training claimed.

## M7 — actual model training and qualification (partial)

A 97,315-parameter randomly initialized byte model completed 120 CPU optimizer
steps and independent checkpoint reload. Held-out loss improved, but all ten
held-out generations failed to finish. Explicit FP32 CPU LoRA/DPO/qualification,
physical GPU memory inventory and a tiny local Hugging Face CPU CI test are now
implemented. See [measured evidence](training-evidence.md). Pretrained training
is blocked in the development environment by missing dependencies and weights;
the Dragon CUDA training mechanism is now demonstrated by the operator handoff,
while rewrite quality and production corpus training are outstanding.

- On Dragon, record available CUDA memory and qualify small candidates with M1.
- Use approved corpus exports only, compare SFT against prompted baselines, then
  DPO using sufficiently diverse approved preference groups.
- Record measured VRAM/latency, independent human ratings and the per-dialect
  coverage gaps. Expand corpus where quality falls short; do not equate plan
  size with actual corpus size.

## M8 — daemon, export, integrations and release

Persistent local REST daemon and Python client implemented, covering all headless
operations with durable jobs and resident-model lifecycle. See [daemon](daemon.md).
Remaining: API-backed desktop integration, active cancellation, larger streamed
uploads, CUDA and Windows deployment qualification, and real trained-model release.


- Quantisation qualification, reproducible release and licence/model-card review.
- Test native Windows workbench and local integrations with Potbot and TuneMoves.

## M9 — Certified Geezers

Research roster and private REST registry implemented. Review individual linguistic
evidence, establish source-specific permission, ingest permitted transcript segments
and review before export. See [Certified Geezers](certified-geezers.md). Outstanding:
actual volunteer enrolment, source-rights clearance, opt-in capture/transcription
clients, representative local speech corpus, continued-pretraining qualification
and automatic downstream withdrawal handling.

### M10 — Public-source Geezer ingestion

Implemented: partial official social-profile catalogue; opt-in YouTube feed and
connector manifest monitoring; persistent discovery, attributed transcript batch
intake, optional local ASR ranges and collocation review leads. Next: qualify live
permitted feeds and local ASR, expand profile coverage, implement approved
platform connector adapters, and validate real speech and paired corpora.

### M11 — StemLab and reverse-pair enrichment

Implemented: expanded research catalogue and full nomination coverage audit;
native Bluesky/X discovery, StemLab VAD/ASR/timing contract, local model pair
proposals and review queue. Outstanding: actual StemLab ASR qualification, live
authorised platform access, remaining account research and native platform
connectors, permitted media ingestion and manually verified speaker attribution,
semantic and dialect review, approved corpus generation and pretrained training.

### M12 — approved media and social adapters

Implemented bounded permission-scoped adapters for Facebook, Instagram, Threads
and TikTok; host-approved hash-pinned PCM WAV acquisition; private receipts;
ordered, reviewed speaker-turn batches with StemLab timing evidence. Expanded
profile research and explicit archival/ownership conflict notes. Pending: live
API access and ASR qualification, broader profile/archival research, licensed
media format conversion, optional anonymous diarisation plus human attribution,
and a substantial reviewed corpus.


## M13 — daemon continuous learning and promotion qualification

Implemented scheduling foundations: approved-corpus full SFT, incremental LoRA
with replay, reviewed preference DPO, frozen trial identities and live metrics,
independent benchmark comparison, and review-gated serving adapter promotion.
Do not treat implementation as measured training results on Jayne.

**Dragon handoff, 26 Dec 2026:** two CUDA LoRA optimizer steps on pinned
FLAN-T5 Small, finite loss, saved hash-verified adapter and CUDA reload.
Baseline and reload each completed 1/5 and passed 0/5 structural cases; exit 2.
Preserve that run as mechanism evidence, never promote it on loss or VRAM
alone. See [measured evidence and reproduction](training-evidence.md).

Next engineering gates, in order:

1. Run the implemented local diagnostic-replay matrix against the unchanged
   original adapter/base on Dragon; distinguish prompt-fit failures, missing EOS,
   runtime failures, empty decoding, prompt contamination and numeric changes.
2. Require the expanded 40-source independent holdout with matching settings
   and source-disjointness; all cases complete, >=90% structural passes,
   >=80% changed passes, no incumbent regression, explicit quality/rights review.
3. Compare alternative model/decoding configurations and expand the reviewed
   corpus before longer training. Track source coverage rather than loss alone.
4. Verify daemon training, qualification, promotion and recovery end-to-end
   on the actual deployment host. Implement persistent serving selection and
   rollback; no automatic model promotion from hardware-only evidence.
