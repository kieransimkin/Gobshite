# Evidence-preserving collection and controllable generation of regional British language: the Gobshite research programme

**Working journal manuscript, v0.1 — 29 December 2026.** Author list, affiliations, target journal and disclosure statements to be confirmed before submission. This is an evolving methods paper, not a submitted article. Citations use stable reference keys registered in [references.md](references.md); [evidence register](evidence.md) distinguishes measured results from source inspection and planned experiments.

## Abstract

Regional language generation requires more than reproducing recognisable lexical stereotypes. It must preserve propositional content, distinguish historical and geographical variation from stylistic invention, and represent the phonetic and prosodic diversity of speakers without confusing accent with identity or competence. We describe Gobshite, an evidence-preserving research framework for controlled British English text rewriting and the construction of regional speech corpora. The framework combines a versioned lexical evidence inventory, conditional generation, human-reviewed supervision, resource-bounded native audio acquisition, independent speech-analysis observations, adaptive source selection, and explicit provenance and admission gates. Speech analysis is delegated to StemLab and speech-synthesis training to SonicMoves. We present an initial negative text-generation result: a small byte-level Transformer trained on 39 source-group-disjoint seed pairs reduced held-out byte cross-entropy from 5.7915 to 2.6745 but completed none of ten held-out greedy generations. A separately reported pretrained-model LoRA smoke trial demonstrated adapter save/reload but failed output qualification. No speech-synthesis quality result is claimed. The proposed evaluation compares collection efficiency, linguistic coverage, contextual fidelity, accent preservation, and intelligibility under matched resource and speaker-disjoint evaluation budgets.

**Keywords:** British English; dialect; style transfer; speech corpora; adaptive sampling; text-to-speech; provenance; reproducibility.

## 1. Introduction

Language models can produce conspicuous regional expressions while erasing subtle differences between varieties, introducing false factual commitments, or confusing dialect with parody. Regional voice generation introduces additional challenges: recording quality, speaker attribution, conversational context, local pronunciation, and access restrictions. A corpus dominated by one presenter or studio can teach properties of that source rather than a generalisable regional variety.

The research separates (i) text style transfer, (ii) observation and collection of naturally occurring speech, and (iii) speech-synthesis modelling. Its goal is to evaluate whether evidence-aware conditioning and collection can improve controllability and regional coverage while preserving content. Humour is a separate controllable dimension rather than an intrinsic property of dialect. Historical stylisation is likewise distinguished from attested usage.

![Gobshite collects, screens, reviews and exports native audio, using StemLab for derived analysis and SonicMoves for speech-synthesis training and inference.](figures/fig-01-architecture.svg)

**Figure 1.** System architecture and ownership boundaries (schematic; F-01). Gobshite governs collection and corpus admission; StemLab provides reusable observations; SonicMoves owns synthesis training and inference, with consumer revalidation still to be verified [E-SPEECH-001] [E-SYNTH-001].

Research questions:

1. Can lexical and contextual retrieval improve regional and historical fidelity without degrading semantic or structural preservation?
2. Can adaptive collection increase independently approved speech duration and underrepresented linguistic coverage per unit of screening and review effort?
3. Does combining read and spontaneous speech improve accent and delivery preservation relative to a matched read-speech baseline?
4. Which recording and provenance filters improve data utility without disproportionately excluding less represented accents or recording environments?

These are research questions, not demonstrated conclusions.

## 2. Related work

VCTK and the Voice Bank corpus illustrate controlled multi-speaker collection and regional accent coverage [@vctk2019; @voicebank2013]. Common Voice demonstrates crowdsourced recording and validation at scale, primarily for recognition [@ardila2020]. LibriTTS adapts read audiobooks for synthesis [@zen2019]; its restored successor motivates an experimental distinction between native evidence and derived enhancement [@koizumi2023]. Emilia provides a contrasting in-the-wild speech preparation pipeline [@emilia2025]. These resources motivate combining controlled and spontaneous material; none establishes that Gobshite's particular selection policy improves synthesis.

Dataset documentation and population-specific claims follow the motivations of datasheets and data statements [@gebru2021; @bender2018]. Humicroedit separates humorous edits from human humour judgements [@hossain2019], but is not a regional dialect corpus. Parameter-efficient adaptation (LoRA, QLoRA) and preference optimisation offer text-training baselines [@hu2022; @dettmers2023; @rafailov2023]. We will compare these approaches with prompting and retrieval, not assume that adapter training is superior.

The audio pipeline uses event and acoustic observations, with AST, robust ASR, diarization and independent forced alignment as relevant methodological precedents [@gong2021; @radford2023; @bredin2023; @mcauliffe2017]. DNSMOS P.835 motivates separating speech and background estimates rather than interpreting one score as universal quality [@reddy2022]. VITS, neural codec language modelling and flow-matching TTS motivate candidate synthesis families [@kim2021; @wang2023; @chen2024]. They are research comparators, not implemented or qualified SonicMoves models in this manuscript.

## 3. Representation of regional language and supervision

The repository exposes 79 editorial regional/voice profiles; these are configuration categories, not an empirically established taxonomy. Controls include era, regional profile, register, intensity, authenticity and optional phonetic spelling. Lexical evidence records source, region, observed date, register and evidence category. Attested, illustrative and invented material remain distinct; an observation date is not a claim about earliest use. Human review must account for local variation, code-switching and the difference between recognition by outsiders and authentic usage by speakers.

The ordinary collection plan now derives a bounded default regional discovery inventory from the bundled editorial lexicon [E-SPEECH-010]. Contemporary lexical entries associated with geographic profiles are deduplicated by normalized surface form within each region. Attested entries precede referenced and illustrative entries; invented entries are excluded. A creative voice alone does not establish a geographic association, and entries explicitly shared across regions remain shared leads. Every region receives four common provisional acoustic probes (rising/falling pitch and two phone sequences), then up to six lexical slots in a round-robin allocation under the existing 128-target ceiling. Each target initially seeks two clips, not two independent speakers. Phone probes are common discovery hypotheses, not region-specific pronunciation diagnoses. Source digests and evidence categories remain bound to the inventory; no new dictionary content or audio is imported. Explicit plan targets remain authoritative and an existing declared study without linguistic targets retains that policy. A default review worklist consumes the effective plan inventory. Matching surface forms, including normalized apostrophe variants, do not verify sense, local usage, exclusivity or dialect. Figure 10 reports the static inventory audit for all twelve geographic regions: 65 lexical slots (5 attested, 10 referenced, 50 illustrative) and 48 shared acoustic slots. This is inventory coverage, not observed corpus coverage; repeated expressions across regions count as separate slots. The imbalance in source-backed lexical evidence motivates further regional research. This paragraph and Figure 10 describe the original v1 inventory, preserved as a historical configuration audit.

The revised v2 inventory adds 17 narrowly scoped referenced lexical leads from the published atlas and regional guides [@atlas2022; @newcastlephrases; @bcudictionary; @nottingham-mardy; @fond-glossary; @yds-words; @cornwall-lingo; @cambridge-cwtch]. Source categories distinguish scholarly survey, local metalinguistic guides and an indexed dictionary excerpt; the latter is not a full-text verification. Shared words remain leads, and the reference-only material is not a training corpus. Based on the atlas discussion of FOOT–STRUT variation, five northern/Midlands target regions receive both provisional word-bound phone probes for the word cut, one with ʊ and one with ʌ. The matcher requires a safe, high-confidence aligned ASR word, single-cluster activity over the word, and the corresponding native-bound greedy phone hypothesis. Both variants are sought equally. This is not a minimal-pair acoustic study, verified vowel realization or determination of a phonemic split. Unsupported model tokens or misrecognitions can reduce observed matches. Existing declared study policies are unchanged. The independent v2 static enumeration gives 126 target slots across 12 regions: 5 attested, 29 referenced, 34 illustrative lexical, 48 shared acoustic and 10 word-bound acoustic slots. All regions now have at least one source-backed lexical slot, compared with five under v1. Figure 11 compares the evidence classes for v2; no measured speech coverage is implied [E-SPEECH-011].

The v3 default inventory retains the four shared probes per region, existing CUT pairs and source-backed lexical slots, then allocates new complete word-bound pairs before illustrative lexical slots. The research topics are BATH–TRAP vowel variation, monophthongal versus diphthongal FACE and GOAT, and non-prevocalic /r/ [@montgomery2025; @turton-lennon2023]. The engineering probes use the words bath, day, go and hard, each with two explicit full greedy-phone sequences. The existing word confidence, native interval and single-cluster gates still apply; exact equality of the entire token sequence is required rather than a substring. A decoded hard sequence without an /r/ token is a positive hypothesis for that sequence, not proof of non-rhotic speech; weak or alternative realizations and segmentation/tokenization differences remain unclassified. The two hypotheses receive identical two-clip quotas within each selected region, with neither added if fewer than two slots remain. The selected cohorts are exploratory contrasts, not assertions about which pronunciation local people use. V3 contains 128 configured slots: 5 attested, 29 referenced, 20 illustrative, 48 shared acoustic, 10 existing CUT and 16 new whole-word probe slots. The previous 34 source-backed lexical slots remain, at the expense of 14 illustrative slots compared with v2. Explicit targets and declared study policies remain authoritative. Figure 12 records the static allocation; live token support, detection accuracy and collection yield require independent verification [E-SPEECH-012].

Text training records preserve source text, requested controls, candidate rewrite, review decision and provenance. Original examples and teacher-generated alternatives are separately labelled. Hosted teachers go through FlowProviders with explicit provider and model selection; uncertain requests are not silently replayed. Candidate reviews assess factual entailment, negation, named entities, numbers, structure, humour and regional/temporal authenticity. Deterministic checks can detect some failures but are not semantic or authenticity certificates. Grouped splits prevent variants of a source text from appearing across training and evaluation. Preference pairs must compare candidates conditioned on the same input and requested style.

## 4. Speech collection and annotation

![Collection proceeds through eligibility, a durable run reservation, native screening, provisional retention, review and approval; each stage has an explicit stop or deferral path.](figures/fig-02-collection-flow.svg)

**Figure 2.** Collection and review pipeline (schematic; F-02). Failure paths preserve uncertainty or prevent admission rather than supplying fictitious exposure or approval. Box dimensions do not represent observed sample counts [E-SPEECH-001] [E-SPEECH-004].

### 4.1 Source discovery and temporal provenance

Publisher-backed radio, local interviews, oral-history and corpus catalogues supply research leads. Location and station affiliation suggest where to seek material, not a speaker's regional identity. Recording access, retention, model use and redistribution are tracked separately. A research exception is not blanket authorisation for reuse. Source eligibility is checked independently of the technical desirability of a recording.

Bounded native stream acquisition retains the decoded sample rate and channel layout. A fresh clock epoch is created after discontinuity or format change. Context windows support screening; core ownership prevents adjacent windows from counting the same audio twice. Capture receipts bind a native PCM digest, source reference, received timestamp and collection policy. Decoder-relative time and receiver wall time are not on-air time.

Publisher schedule inputs can include explicitly dated feeds, weekly templates, anchored recurring rules and dated replacements [E-SCHED-001]. Schedule evidence is a contextual lead only. Stale, conflicting or near-boundary matches are not resolved by guessing. Format labels from publishers and hypotheses from models remain separate from clip-level human confirmation. The GTFM festive schedule is a finite example of dated exceptions; the unresolved RadioReverb numbered weeks and ALL FM alternate/monthly programmes illustrate why recurrence anchors and explicit endpoints matter [@gtfm2026; @radioreverb2026; @allfm-mon2026; @allfm-tue2026] [E-SCHED-002].

![Dated feeds, weekly templates, anchored rules and dated exceptions are matched against the receiver clock, producing provisional programme leads or unknown and ambiguous outcomes.](figures/fig-03-schedule-evidence.svg)

**Figure 3.** Publisher schedule evidence (schematic; F-03). Source-bound validity and conflict checks govern receipt-time matching. A match cannot establish actual programme content, speaker identity or permissions [E-SCHED-001] [E-SCHED-002].

### 4.2 Acoustic screening and retained regions

StemLab provides reusable acoustic observations; Gobshite applies collection and review policies. The implementation includes speech/music/singing screening, native waveform diagnostics, pitch observations, ASR and anonymous speaker activity, perceptual quality estimates and pronunciation hypotheses. A retained discovery region is provisional, generally 3–25 seconds at a native rate of at least 24 kHz in the scheduled workflow. The existing qualified selector has additional admission criteria. Numerical thresholds are engineering pilot settings, not externally validated universal limits.

Analysis copies may be resampled; native evidence is retained independently. Anonymous diarization clusters are not verified identities. A transcript hypothesis and its timestamps are not a human-corrected transcription or independently validated alignment. Word and phone alignment require independent reference annotation and error measurement. Reusable quality and fingerprint observations must be locally calibrated. A future speech-separation experiment must compare separated clips with native originals and measure alteration of regional cues; separated audio is not automatically admitted.

The default discovery-region policy additionally recovers short fragments separated by brief low-music gaps [E-SPEECH-007]. Let each maximal contiguous passing core segment have duration s_i. A candidate may join adjacent segments only when every intervening event row passes the existing music/singing gate, each gap is at most 400 ms, the sum of gaps is at most 10% of the candidate duration, passing speech totals at least 3 s, and total duration does not exceed 25 s. A bounded interval dynamic programme chooses disjoint candidates lexicographically by maximum passing frames, minimum bridged frames, then minimum candidate count. This preserves independent clean segments when joining would add a gap without recovering speech. All original event scores and native sample bytes are preserved; no gap is relabelled as silence or verified speech. Figure 7 illustrates the policy with synthetic durations. The thresholds are provisional engineering choices to be evaluated against independently reviewed utterances.

### 4.3 Review, deduplication and corpus handoff

Private bounded discovery queues preserve native clip context and expire provisional material. Admission requires current scoped evidence, reviewed transcript and speaker attribution, independently qualified observations, and a separate corpus decision. Within a single permission-bound discovery queue, identical native PCM in the same sample rate and channel layout is retained once while the original record remains live [E-SPEECH-007]. Repeated capture receipts do not extend the first record's expiry or merge permission evidence. Equal bytes in different native formats remain distinct. An oversized candidate is skipped rather than preventing a smaller subsequent candidate from fitting within the existing byte budget. Exact PCM equality is not near-duplicate or speaker identification, and recording-reuse screening remains a separate experimental signal; neither establishes split independence. Revocation or expiry removes eligibility. The ordinary and documented-research-exception registries remain distinct.

The default multi-slot full-analysis worker uses advisory recording-reuse and programme-diversity triage [E-SPEECH-008]. Within the same live permission-bound queue, it considers at most 12 earliest-expiring unanalysed candidates and eight previously analysed reference clips, reading at most 48 MiB of native PCM for triage. The existing version-checked StemLab recording fingerprint protocol supplies in-memory reuse comparisons; there is no additional DSP model or persistent fingerprint store. The earliest-expiring candidate always occupies the first slot, and a single-slot batch remains expiry-first. Remaining slots are filled greedily: no match detected against the bounded reference/selected set precedes inconclusive comparisons, which precede suspected reuse. Pair outcomes are cached only within the batch. At equal reuse priority, an explicit publisher programme lead not represented among the references or selected candidates precedes unknown programme context and repeated leads; repeated titles are ordered by frequency and ties preserve expiry order. Programme labels are source-context leads rather than verified broadcast identity, and matching titles never establish recording reuse. Unavailable or failed fingerprint observations are inconclusive. No clip is deleted on this basis; ordinary expiry and independent review remain unchanged. This prioritises analysis capacity, not capture permissions, recording independence or final corpus admission. A real-world test must measure false reuse signals, incremental reviewed diversity, elapsed analysis time, and any loss of review opportunity due to deferral.

The regional review shortlist additionally explores provisional acoustic diversity [E-SPEECH-009]. Existing confidence-filtered pitch observations provide a central range in semitones, with exploratory boundaries at 4 and 8 semitones and at least 24 high-confidence frames. Existing unflagged and single-cluster-aligned word hypotheses provide words per clip minute (including non-word time), with boundaries at 100 and 180 and at least five aligned words. These are engineering bins, not population norms or inferred speaking style. Complete diarization partitions supply an anonymous turn-pattern descriptor only when there is no overlap or unknown activity, at least 60% of the clip has single-cluster activity and every consolidated run contains at least 0.5 s of detected activity; consecutive occurrences of the same local cluster may be consolidated across at most 1 s of no detected activity. No-activity detection is not verified silence. One local cluster and alternating local clusters are distinct provisional patterns, not a determination of verified speakers, conversation or spontaneity.

For region r and supported bin b, the current shortlist counts previously selected candidates n(r,b). The acoustic exploration score is one third of the sum of 1/(1+n(r,b)) across the supported axes. Unknown evidence contributes no credit; credit is not an approved-corpus count. Regional rounds, unmet linguistic targets, target rarity and reviewed-context deficits retain precedence. The acoustic score is an additional default tie-break before the existing source-count and expiry ordering. Selection does not modify the recording or its qualification. Explicit controlled conversation-format leads from weekly, dated and recurring publisher matches now reach the ordinary receipt-bound context, with publisher provenance and verification still required. Ambiguous, stale, boundary or conflicting matches provide no format claim. Figure 9 depicts the priority rule. Future evaluation must compare the reviewed distribution of independently measured prosodic and conversational properties, including selection bias and missingness; no empirical diversity gain is asserted.

Approved exports are model-independent native WAV plus versioned manifest, with source clock, original observations, reviewed annotations and scoped proof references. SonicMoves alone performs speech-synthesis import/revalidation, model-specific preprocessing, training, checkpoints and inference. Its consumer implementation and revocation lifecycle require further verification [E-SPEECH-001] [E-SYNTH-001]. This separation permits independent audit of the collection procedure and subsequent model experiments.

## 5. Adaptive collection and corpus composition

The scheduler prioritises first exploration, overdue eligible sources, regional deficits and linguistic shortfalls before exploitation. A provisional source yield is

Y = 0.4 S/T + 0.6 min(1, 3N/T),

where T is screened core seconds, S is seconds satisfying speech-event policy, and N is retained candidate count. This is a bounded heuristic, not measured speech quality or a probability of corpus approval. Default regional pending targets are 300 seconds and overdue service is 3,600 seconds, subject to permission, cadence and capacity. History-based estimates use recency weighting and UTC time bins. Approved-source outcomes contribute positive evidence only; delayed or absent review is not a rejection.

Linguistic targets comprise reviewed lexical phrases and provisional phonetic/pitch hypotheses. Pending matches can reduce the need for additional discovery but never count as approved material. A derived private coverage index maintains qualified approved counts; incomplete index feedback cannot justify exploitation.

For reviewed speaker aliases or source IDs, let p_i denote the fraction of approved duration attributed to category i. We report the largest share, distinct count and effective count D = 1 / sum(p_i^2). D is an inverse-concentration statistic, not evidence of a unique global speaker inventory. Unknown and conflicting delivery, conversation and recording labels remain separate. The source-concentration adjustment multiplies comparable exploitation scores by 1 - 0.2 p_i after a minimum of five approved clips and 30 seconds in a region. The review shortlist gives provisional credit for underrepresented explicit context leads; selecting a lead never increments approved counts.

These heuristics need ablation against simpler sampling and review policies [E-SPEECH-002]. Review latency and variable access windows can confound source yield; estimates must be accompanied by exposure and missingness.

### 5.1 Exposure-normalised descriptive measurements

The collection controller emits a rolling, region-stratified efficiency snapshot [E-SPEECH-003]. Its denominator is the sum T of screened core seconds in the retained successful-run histories of currently eligible-for-observation (live, pin-checked) sources, including earlier successful runs preserved in a blocked source's status. Uncertain latest runs do not enter the numerator or denominator. Histories are bounded to at most 64 samples per source and 30 days by run completion; this is neither lifetime collection exposure nor necessarily a complete 30-day cohort. Invalid or overlapping source histories are excluded and counted separately.

Let S be the corresponding event-screened speech seconds, N the number of retained candidate clips, and A the currently approved, corpus-indexed clip seconds attributable to the same source and unique successful run by the receipt and policy/grant pins. The descriptive measures are S/T, 3600N/T retained clips per screened hour, and 3600A/T currently matched approved seconds per screened hour. Ratios use pooled regional counts and exposure, not unweighted averages of source-specific ratios. The attribution procedure caps credited duration at run exposure; it is not a proof of distinct nonoverlapping approved audio. Approvals outside the retained history or without a unique receipt match cannot contribute to A.

Incomplete/unavailable corpus feedback yields unknown approval measurements, not zero. With complete feedback for the configured corpus and regional target scope, zero observed matches is a valid observation but is not a final rejection rate; delayed review, expiry, revocation and selection censoring affect A. Zero exposure produces undefined ratios. The report includes run counts, observed time bounds, sources without valid exposure and sources at the sample cap. It does not measure elapsed compute or review time, and it excludes sources whose current grants/configurations fail the live checks. It is a descriptive snapshot, not yet a controlled comparison of collection policies. Matched-budget experiments must prospectively freeze exposure and independent evaluation rules and record review effort and observation lag.

### 5.2 Prospective collection observations and matched exposure

A persistent local collection observation ledger [E-SPEECH-004] records ordinary multi-source collection runs independently of the rolling forecast history. Before capture, the scheduler durably reserves a record binding the plan, source slot, child configuration, UTC start time and regional target. A successful status commit can finalize that reservation with screened seconds, speech-event seconds, retained clip count and stop reason. Blocked attempts have unknown exposure; an interrupted or uncommitted outcome remains uncertain. Final observations are immutable through the ledger API, with canonical record digests checked on read. The ledger stores no audio, transcripts, speaker identifiers or grant contents; source/configuration fingerprints and timing remain private. It is bounded to 32,768 records, with deliberate offline archival rather than silent pruning. A failed reservation prevents capture.

For the planned comparative screening study, each arm declares the same study identifier and screened-audio budget B before collection. The adaptive arm uses the existing adaptive ranking; the rotation arm orders eligible sources by least recently served region, then source. A comparison digest binds every other plan field, including source configurations and study budget. Both arms retain ordinary permission, capacity and cadence gates. Collection halts at an exact whole-run budget boundary, or on uncertain exposure or overshoot; a comparison does not prorate clips, discard failed runs, or extrapolate to a target budget. Source status without corresponding study observations blocks further study collection.

At the first exact budget boundary, the primary descriptive screening endpoint is retained clips per screened hour (3600N/B). The reported contrast is adaptive minus rotation; regional exposure and candidate counts and speech-event fraction are secondary descriptors. Zero-screening completed runs remain in the prefix, while blocked, uncertain or cancelled exposure prevents completion. This compares discovery proxies, not approved audio utility or review cost. Matching plan digests and exposure alone does not randomise time-of-day effects, balance queue state, ensure equal speaker populations, or establish a causal effect. Before a confirmatory experiment, freeze software/model revisions, initial states, a balanced run-order protocol and a review follow-up horizon; measure attributable approved duration and reviewer time and report uncertainty across independent source/time blocks. No live study results are reported here.

![Adaptive and rotation arms share a predeclared screening budget and other plan settings, then compare retained clips per screened hour only at an exact whole-run boundary.](figures/fig-04-study-design.svg)

**Figure 4.** Predeclared matched-exposure design (schematic; F-04). Incomplete or overshot exposure prevents a valid comparison. The endpoint is a descriptive screening proxy, not an approved-yield estimate or causal effect [E-SPEECH-004].

### 5.3 Corpus outcome attribution and review effort

The follow-up instrumentation [E-SPEECH-005] links a staged corpus clip to a uniquely matching capture-run interval using the original receipt time and the scheduled-analysis configuration and collection-permission fingerprints. New run records bind both fingerprints; legacy run records without the permission fingerprint are not treated as qualified matches. Matching considers the entire supplied ledger, not only the selected arm prefix. Ambiguous, unmatched, outside-prefix and legacy-unbound records are reported separately. The unit of adjudication is a corpus clip, not necessarily the original retained discovery window: this is not a one-to-one funnel or an eventual acceptance rate.

Each final human corpus decision can record an explicit operator-reported active-review duration L in seconds, atomically with the existing immutable decision. Missing or legacy durations remain unknown. Capture-to-decision latency is separately calculated as the reviewed UTC time minus the capture receipt time; it includes waiting and processing and is not human labour. Active-review durations are private measurement metadata, not included in the SonicMoves export. These self-reports require calibration against independently measured labour before confirmatory efficiency claims.

For each matched run, include decisions by a common follow-up horizon H after run finish. A study may bind H in both plan arms before collection; an undeclared horizon is explicitly labelled retrospective. Pending and later decisions are unresolved at cutoff, not rejections. An approved decision is counted separately from currently qualified approved duration A: the pinned qualification, review, native bytes and current grant are revalidated at report time for attributed approved entries with non-expired, non-revoked grants. Expired or revoked approvals contribute historical decision and recorded labour counts, but not usable duration. Current approval credit is capped at screened exposure per run; this is not an assertion of unique nonoverlapping audio. The supplied private corpus and qualification define the observation scope, and completeness of admission and review is not established.

The descriptive measures are 3600A/T observed currently qualified approved seconds per screened hour and 3600A/L approved seconds per reported completed-review hour, where L is the sum of reported active-review seconds. The latter uses all recorded completed matched decisions within cutoff, including rejections and approvals no longer eligible; it is undefined when any such decision lacks a duration or no positive duration exists. Effort spent on unresolved, discarded, or never-staged material is not measured. Both arms must reach their exact screening budgets and complete the follow-up horizon with explicit permission bindings before the contrast is calculated. Regional summaries use the collection target region, not a verified speaker's dialect. See Figure 6 for the separation of time and evidence axes. No live matched-budget outcome, reviewer-labour improvement or causal claim is made.

### 5.4 Reproducible graphic staging

An offline figure generator [E-SPEECH-006] converts the ordinary rolling collection report and the private matched-budget review follow-up report into deterministic vector charts, exact plotting CSVs and a digest manifest. The generator checks aggregate counts and recomputes or checks reported rates against their denominators. It keeps the rolling exposure, current indexed corpus composition and matched-budget follow-up as separate estimands rather than combining incompatible populations. Missing data remain unavailable and observed zero remains zero. An explicit evidence-class declaration distinguishes synthetic fixtures from repository-reported observations; it is not an independent verification of the input report.

For preliminary private staging, regional exposure charts with fewer than three exposed sources, corpus-composition charts with fewer than ten clips or five distinct aliases or sources, and both comparison arms if either has fewer than ten completed matched decisions, are withheld. These engineering disclosure heuristics are not a formal privacy guarantee or statistical sufficiency criterion. Incomplete corpus feedback, incomplete follow-up and unmeasured review effort suppress relevant estimates. No run identifiers, speaker identities, source names, transcripts or grant details are propagated into the graphics or plotting tables. Output hashes, report observation context, units, sample-count basis and input digests are retained in a private manifest. The SVGs explicitly mark the evidence class and private staging status; release requires independent review, appropriate aggregation and confirmation of rights and confidentiality. No uncertainty intervals are invented when independent replicated measurements are unavailable.

Planned figures F-06–F-08 remain unpopulated in this manuscript because no qualifying live report has been inspected for this change. The plotting code provides the route to reproducible empirical figures once the data are available; it does not itself establish any collection improvement.

## 6. Model-training approaches

### 6.1 Text generation

Implemented paths include conditional prompting, lexical retrieval, approved teacher examples, completion-only supervised fine-tuning and parameter-efficient adapters. Candidate causal and encoder-decoder architectures are evaluated with matching inference and training prompt formats. Preference optimisation is a subsequent stage, contingent on a sufficiently reviewed comparison set. CPU and CUDA qualification record actual model revision, environment, adapter hashes and reload outcomes. Engineering validation is not model promotion.

Proposed comparisons [E-TEXT-003]: prompted base; base plus retrieval; SFT with and without evidence conditioning; SFT plus reviewed preferences. Shared regional conditioning is compared with specialist adapters only after measuring weaknesses. All comparisons preserve grouped splits, decoding settings and human-review criteria.

### 6.2 Speech synthesis (proposed SonicMoves study)

Begin with approved regional multi-speaker cohorts, independently labelled and group-disjoint train/dev/test partitions. Compare a controlled read-speech baseline with duration-matched spontaneous and mixed corpora; hold architecture, compute budget, seed sets and speaker split rules fixed. Candidate families are VITS-style, codec-token and flow-matching systems. Choose actual implementations only after model, licence, hardware and corpus qualification. Region-level conditioning should be distinguished from consented individual-speaker adaptation; this project does not require cloning identifiable contributors. Preserve prosodic variation without conflating speaker alias or source provenance with region.

Do not train on provisional records. Any model-specific normalization, segmentation, sample-rate conversion or enhancement must be a reproducible derivative; the native version and transformation provenance remain available for audit. Record training steps, seeds, software versions, model revision, data manifest hash, hardware, compute, validation losses and failed runs. No synthesis model is trained or evaluated in this draft.

## 7. Initial results and evidence status

The repository's training report documents a small CPU engineering experiment with 49 original seed pairs (39 training pairs from 13 source groups; 10 held-out pairs from three). A randomly initialized 97,315-parameter byte Transformer ran 120 steps, seed 42, under Linux/Python 3.13.5/PyTorch 2.10.0+cpu. Training loop time was 9.4 s.

| Measure | Initial | Final |
|---|---:|---:|
| Training byte cross-entropy | 5.8127 | 2.2547 |
| Held-out byte cross-entropy | 5.7915 | 2.6745 |

| Generation/reload outcome | Reported result |
|---|---:|
| Held-out generations completed within 160 bytes | 0/10 |
| Exact matches | 0/10 |
| Structural passes | 0/10 |
| Separate-process loss/output parity | Passed |

Source: [training evidence at baseline 72070a0](https://github.com/kieransimkin/Gobshite/blob/72070a05639c1dfce0904d8b5a003ae3ad702a02/docs/training-evidence.md). These are repository-reported measurements, not a fresh execution of the experiment [E-TEXT-001]. Loss improvement did not yield successful generation; teacher-forced loss is not equivalent to quality. Exact matching is also not generally an appropriate sole metric for open-ended humour.

![Grouped bars: training byte cross-entropy 5.8127 to 2.2547 and held-out 5.7915 to 2.6745; zero of ten held-out generations completed.](figures/fig-05-text-loss.svg)

**Figure 5.** Reported initial and final byte cross-entropy for the 120-step CPU byte Transformer (F-05). The 39 training and ten held-out pairs derive from source-group-disjoint splits. Only endpoint measurements are available; no learning trajectory or replicate uncertainty is inferred. Despite lower loss, held-out generation completed in 0/10 cases. Values are repository-reported, not independently replicated [E-TEXT-001].

The 26 December 2026 operator-reported Dragon FLAN-T5 Small CUDA trial completed two LoRA steps and adapter save/reload. Baseline and adapter each completed one of five cases and each had zero structural passes. Overall qualification failed (exit 2). Original run artifacts have not been independently inspected for this draft; treat the reported numerical losses and memory as preliminary rather than a verified replication. Neither experiment supports a claim of learned dialect competence [E-TEXT-002].

No approved speech duration, speaker census, held-out acoustic accuracy, live publisher-adapter success rate, or SonicMoves synthesis result is established by the current manuscript. The existence of code, synthetic fixtures and source catalogues is not measured research performance.

## 8. Evaluation protocol (planned)

![Schematic of capture receipt matching, decision latency, a run-specific review cutoff and separate active-review effort and eligibility evidence.](figures/fig-11-review-followup.svg)

**Figure 6.** Review follow-up and effort measurement (schematic; stable ID F-11). A uniquely bound receipt identifies the capture run; capture-to-decision latency and explicitly reported active labour are different variables. Current qualification determines credited approved duration, and unresolved decisions are not treated as rejections. Timeline is illustrative, not measured [E-SPEECH-005].

![Synthetic passing speech fragments of 1.6 seconds each, joined across a 0.2-second low-music gap, contrasted with a music/singing failure that prevents bridging.](figures/fig-12-short-gap-recovery.svg)

**Figure 7.** Provisional short-gap recovery and music/singing veto (schematic; stable ID F-12). A synthetic 3.4 s native span includes 3.2 s of passing speech. Bridging is not verification of speech or silence; raw scores remain unchanged. No measured collection improvement is implied [E-SPEECH-007].

- Collection: compare fixed rotation, regional-deficit and full adaptive policies under equal capture/screening/reviewer budgets; report approved seconds per screening hour and per review hour, linguistic target attainment, source concentration, effective speaker-alias count, exclusion reasons and metadata missingness. Stratify by region and recording condition.
- Acoustic analysis: use independently annotated, source- and speaker-disjoint reference samples; measure speech boundary error, missed/false speech, diarization error, overlap rejection, WER and group-balanced WER, phone/timing errors and agreement with quality raters. Report confidence intervals and calibration, not only aggregate means.
- Text: blinded comparisons on predeclared source-disjoint cases; evaluate factual fidelity, structural invariants, regional authenticity, humour and register separately. Report noncompletion and validator failure explicitly. Use multiple reviewers and report agreement and uncertainty.
- Speech: region-aware blinded listeners rate naturalness, intelligibility, accent authenticity and delivery separately; report ASR-assisted intelligibility only as a secondary measure and assess subgroup bias. Use consented reference speakers, matched texts and source-disjoint tests. Compare data ablations before architecture scaling.
- Statistics: specify primary endpoint and sampling plan before testing; use paired comparisons where appropriate, confidence intervals clustered by independent speaker/source group, and report negative results and missingness. Determine sample sizes and correction for multiple comparisons before confirmatory studies. Repeated development inspection is not an untouched test.

![Schematic of earliest-expiring candidate reservation, bounded StemLab comparisons, programme diversity tie-breaking, and retained deferred material.](figures/fig-13-discovery-priority.svg)

**Figure 8.** Advisory discovery-analysis ordering (schematic; stable ID F-13). The oldest candidate is always served; remaining slots prefer fewer reuse signals and underrepresented programme leads. Deferred clips remain available until ordinary expiry. This is not a measured reuse rate or a qualification result [E-SPEECH-008].

![Schematic of provisional pitch-range, aligned word-rate and anonymous turn-pattern bins, with diminishing regional shortlist credit after linguistic and context priorities.](figures/fig-14-acoustic-diversity.svg)

**Figure 9.** Advisory acoustic-diversity selection (schematic; stable ID F-14). Three fixed pilot axes feed diminishing per-region shortlist credit, subordinate to explicit linguistic and reviewed-context priorities. Missing observations receive no credit. The boundaries illustrate the implemented policy, not empirical norms or measured outcomes [E-SPEECH-009].

![Stacked bars for twelve geographic regions showing attested, referenced, illustrative and shared acoustic target counts.](figures/fig-15-regional-targets.svg)

**Figure 10.** Default regional discovery inventory by evidence basis (static inventory audit; stable ID F-15). Counts are target slots calculated independently from the bundled lexical and profile data, not live recordings or independently verified dialect features. Shared lexical forms can occur in multiple regions [E-SPEECH-010].

![Stacked bars showing the revised twelve-region target inventory by lexical evidence class and shared or word-bound acoustic probes.](figures/fig-16-sourced-targets.svg)

**Figure 11.** Revised regional discovery inventory v2 (static inventory audit; stable ID F-16). Counts are configured target slots, not recordings or verified local pronunciation. Paired word-bound probes derive from the FOOT–STRUT research question; both variants are searched [E-SPEECH-011].

![Static stacked bar chart of the twelve-region v3 inventory, showing source-backed and illustrative lexical slots, shared acoustic probes, CUT pairs and new whole-word contrast pairs.](figures/fig-17-pronunciation-targets.svg)

**Figure 12.** Default regional discovery inventory v3 (static inventory audit; stable ID F-17). All 34 source-backed lexical slots are preserved; new whole-word contrast pairs receive 16 slots. Counts are configured targets, not measured phonetic realizations or recordings [E-SPEECH-012].

### Pronunciation-probe qualification (implemented protocol, results pending)

StemLab's inspected phone CTC implementation derives the ordered labels and CTC blank from a pinned local checkpoint [@stemlab-phones2026]. A hypothesised IPA sequence may therefore be unsupported as written even when its identical Unicode surface can be segmented into supported labels. The ordinary full-analysis provider now logs exact and segmentation-equivalent pair capability counts for the loaded vocabulary. The separate offline qualification command verifies the four-file checkpoint digest before and after reading its vocabulary, records the ordered vocabulary digest, and enumerates up to eight candidate tokenisations per hypothesis. Equivalence is restricted to Unicode canonical normalisation and token boundaries; no substitution between distinct phones, deletion of stress or length, or inferred /r/ realization is permitted. A complete pair is considered supported only when both alternatives are representable.

The private reference manifest specifies independently annotated native word bounds, A/B/other/ambiguous reference class, source-group and annotation digests, and the original acoustic observation digest. Evaluation matches a unique ASR interval overlapping at least half of each interval, checks the target word, confidence and single-cluster activity, and binds the phone receipt to the same source and checkpoint. Exact whole-word and segmentation-equivalent methods are compared separately; CUT is evaluated here as a full-word hypothesis, not the existing vowel-substring matcher. Reference confusion counts distinguish unsupported pairs, missing safe words, missing phone evidence, both hypotheses and neither hypothesis. Recall includes abstentions on A/B references; positive prediction precision excludes ambiguous references but includes other-class errors. Group counts are descriptive, not independent confidence intervals. No identity or geographic attribution is inferred.

Candidate reference resources are the Speech Accent Archive's common read passage with available phonetic transcriptions [@saa-download2026; @saa-howto2026], the access-controlled Tyneside DECTE interviews [@decte-files2018], and, for later prosodic evaluation rather than segmental ground truth, Oxford's IViE corpus [@ivie-search2008]. Inspect actual target-word coverage, rights and annotation resolution before constructing a held-out, source/speaker-disjoint evaluation. Include weak /r/, intermediate vowels, other realizations and ambiguous annotations; blind reference annotation to detector outputs and retain disagreements. Use the same cases for both methods, report per-family denominators and clustered uncertainty on independently sampled groups, and assess unsupported/abstention rates as well as positive detections. Neither a token audit nor an operator-declared annotation digest independently verifies reference quality or establishes detector qualification. No live checkpoint, recordings or annotated reference cases were available for this change; no matcher promotion or measured result is claimed [E-SPEECH-013].

![Schematic of pinned checkpoint vocabulary, independent annotation and model observation binding, two evaluation methods and explicit abstention outcomes.](figures/fig-18-pronunciation-qualification.svg)

**Figure 13.** Pronunciation-probe qualification (schematic; F-18). Compare exact and segmentation-equivalent whole-word hypotheses against independent annotations. Unsupported and unresolved cases remain distinct from positive classifications. No measured accuracy is implied [E-SPEECH-013].

### Speech Accent Archive reference adapter

The first reference-corpus adapter uses local operator-selected Speech Accent Archive files, following the archive's common elicitation paragraph and separate downloadable audio/transcription resources [@saa-download2026; @saa-howto2026]. Reinspection on 2026-12-29 established that the common passage includes the exact word go, but does not contain the other four configured benchmark words cut, bath, day and hard. Consequently the adapter initially covers only the GOAT/go benchmark. Other lexical-set examples in the paragraph are not silently substituted for those words. The archive's plain-text or displayed phonetic transcription is not an independent native sample clock; a missing transcription remains explicit and no alignment is inferred from whitespace or ASR.

Preparation verifies the original local FLAC/MP3 byte digest, the operator-supplied decoded PCM16 WAV and optional transcription digest. Original-to-WAV conversion is operator-reported, not independently verified. The adapter retains the decoded sample rate, identifies rates outside the qualification contract as unsupported, and creates blank annotation tasks before inference. The annotator independently supplies native word bounds and a reference class or explicit exclusion for each selected recording, with reference and protocol digests. Reference labels are full-sequence hypotheses A (/ɡoː/) or B (/ɡəʊ/), other (a different realization), or ambiguous (uncertain); an annotator must not force an intermediate vowel into either class. No demographic fields are scraped or used to infer labels. The selected and annotated counts and exclusion reasons remain visible in the private summary.

The local runner rechecks the source files and binds the original decoded native sample clock to a word-context crop with up to two seconds of surrounding audio on each side. It loads the existing pinned ASR, diarization and phone providers and uses the ordinary ASR-driven word requests; the independent annotation is not passed as a phone or ASR label. Because annotation time selects the crop, this evaluates detection with approximate target context, not end-to-end word finding across a full recording. It validates observation bindings, assembles the existing reference-cases schema and invokes the aggregate evaluator. The operator's group and annotation digests do not establish independently verified held-out separation. No live corpus files or local checkpoint were available for execution in this change, and no claim of reference coverage beyond the lexical passage, model performance or training suitability is made [E-SPEECH-014].

![Schematic of original archive audio and transcription verification, independent word annotation, pinned local inference, receipt binding and GOAT qualification.](figures/fig-19-reference-corpus.svg)

**Figure 14.** Speech Accent Archive reference preparation and evaluation (schematic; F-19). Independent reference labels remain separate from model inputs; annotation bounds select contextual audio. Only GOAT/go is in the common passage among the five exact benchmark words. No empirical accuracy is plotted [E-SPEECH-014].

### Passage-specific pronunciation benchmark v2

The GOAT-only adapter described above is retained as the historical v1 contract. The common elicitation passage on the archive's official sample pages [@saa-elicitation2026] also contains brother, ask, snake and store. These are suitable exploratory words for STRUT, BATH, FACE and non-prevocalic /r/, respectively; go remains the GOAT word. This expands lexical design coverage from one to five contrast families without changing the original exact-word probe definitions. It does not establish that the alternatives occur in the recordings, that the reference annotation is available, or that the model supports the labels.

The default v2 preparation makes five independent annotation tasks per selected recording (at most 160 tasks across 32 recordings). Each task is keyed by recording ID and immutable word-family identifier. Every task must have a reference decision or explicit exclusion, with non-overlapping independently annotated native intervals per recording. The two full-word hypotheses for each task are brother /bɹʊðə/ versus /bɹʌðə/, ask /ask/ versus /ɑːsk/, snake /sneːk/ versus /sneɪk/, go /ɡoː/ versus /ɡəʊ/, and store /stɔːɹ/ versus /stɔː/. These deliberately narrow engineering hypotheses are not exhaustive phonetic alternatives. For instance, an alternative short vowel /æ/, a rhotic brother, a different vowel in store or weak /r/ may be other or ambiguous; a missing decoded token is not proof of a missing sound. The context-conditioned model inputs and original-file checks are unchanged. Multiple observations from a recording retain the same source-group digest. Per-word task denominators and exclusion reasons are preserved; observations from the same speaker are not independent replications.

The v2 reference-cases schema selects a distinct fixed benchmark profile for the audit and evaluator. Four new identifiers prevent mixing these words with the original CUT, BATH, DAY and HARD outcomes. GOAT/go retains its sequence definitions, but the report explicitly identifies the benchmark version. Existing v1 preparation, annotation and evaluation inputs remain readable. The ordinary collection detector and its vocabulary audit are unchanged. Figure 15 is a static lexical crosswalk, not a measured evaluation. No real archive audio or model checkpoint has been evaluated [E-SPEECH-015].

![Crosswalk of five original exact-word targets to five passage-specific words, with the GOAT word unchanged.](figures/fig-20-passage-benchmark.svg)

**Figure 15.** Passage-specific pronunciation benchmark design (static lexical audit; F-20). The five families have candidate words in the archive's common passage. Four use separate new word-specific definitions; the GOAT/go probe is unchanged. No observed pronunciation coverage or accuracy is implied [E-SPEECH-015].

### Independent annotation workbench

The same frozen reference inventory now has a dependency-free local browser workbench [E-SPEECH-016]. The generated HTML contains only task metadata, expected decoded WAV digests, fixed positive pronunciation hypotheses and the annotation protocol digest. No audio, transcriptions, source-group identity or model outputs are embedded. A reviewer selects the matching local file; SHA-256 and the PCM format/frame count must agree with the prepared inventory before playback. The waveform uses peak extrema from the original interleaved PCM frames. Selection uses half-open integer native-sample bounds, with drag selection, zoom, exact numeric adjustment and playback of a WAV constructed from precisely those frames. Browser output resampling does not alter the stored clock. The workbench supports explicit A/B/other/ambiguous decisions and task-specific exclusions, rejects overlapping selected words, and retains progress in an explicitly exported private review file. No decision is saved automatically from model inference.

Finalisation rechecks original audio, decoded WAV and available transcription bytes, requires one explicit decision per scheduled task, and reuses the existing annotation manifest validator. Each annotation digest is derived from the canonical decision record and frozen inventory, evidence class and protocol bindings; the exported review file must be retained privately as the evidence source. This provides reproducible record integrity, not a reviewer signature, independent annotation certification or evidence of elapsed labour. The legacy GOAT-only and five-word passage schemas remain supported. The existing workflow in Figure 14 remains applicable: independent annotation precedes model inference.

A local Chromium smoke test on synthetic PCM exercised the exact committed HTML resource, wrong-file rejection, selected playback duration (0.4 s), overlap rejection, task advancement, draft export and resume. The restricted test browser disallowed local-file and loopback navigation, so the test used an isolated page fixture with a Python SHA-256 bridge. This verifies the interface logic, not production local-file WebCrypto or cross-browser behaviour. The actual screenshot is supplied with the development response, with reproducible capture script and hashes in E-SPEECH-016; it is not a scientific figure or a real speech example. Python integration tests and live annotation performance remain unverified.

### Paired annotation agreement and adjudication

The same frozen private reference inventory now supports two complete independently reported workbench reviews [E-SPEECH-017]. Each review is checked against the same preparation, protocol, evidence class and native WAV identities. Distinct reviewer and independence-evidence digests bind the report, but do not authenticate identities or establish independent human judgement. Reviewers must make their initial decisions without seeing one another's answers or detector outputs. Agreement is computed before adjudication, both overall and by contrast family.

The status confusion table includes every scheduled task, while the A/B/other/ambiguous confusion table includes only tasks annotated by both reviewers. Each table reports the observed agreement and unweighted Cohen kappa [@cohen1960], using (p_o − p_e)/(1 − p_e), where p_e is the product-marginal expected agreement. Empty tables and the degenerate case p_e = 1 return unavailable kappa, not zero. Among jointly annotated tasks, mean absolute start and end differences are expressed in milliseconds at each recording's native rate, and median interval intersection-over-union describes boundary overlap. Report paired annotation and source-group denominators, exact decisions, same exclusions and disagreements in status, exclusion reason, reference label and boundaries. A task may have multiple disagreement reasons. Exclusions do not become negative pronunciation labels; repeated words from the same source group do not constitute independent samples. These descriptive metrics have no confidence intervals or acceptance threshold.

Only identical decisions (including exact sample intervals or identical exclusion reasons) carry forward automatically. Every disagreement requires an explicit third review of exactly the disputed tasks. No tolerance-based averaging, majority inference or relabelling is performed. The resolved annotation manifest passes the existing full-inventory and overlap validation and binds each annotation digest to the original decision hashes, the agreement-report digest, final decision and third-review evidence where applicable. Retain both initial reviews and the adjudication draft privately. This is record integrity, not a reviewer signature, proof of accuracy or training authorization. No actual paired reviews or empirical agreement measurements were available. Figure 16 depicts the workflow.

![Schematic of two independent reviews, pre-adjudication metrics, exact agreement and explicit third review of disputes.](figures/fig-21-review-agreement.svg)

**Figure 16.** Independent annotation agreement and adjudication (schematic; F-21). The original decisions remain bound to the resolved reference manifest; agreement measures do not establish acoustic ground truth [E-SPEECH-017].

### Bounded local reference preparation

The local reference adapter now automates preparation of already acquired recordings [E-SPEECH-018]. An explicit ordered manifest of at most 128 candidates supplies the original local FLAC/MP3 paths, optional transcript paths, rights acknowledgement and operator-assigned group digests. No speaker identities or regional labels are inferred. The order is fixed before decoding; the first eligible recording per declared group is selected. The private bundle retains the ordered candidate manifest and all candidate outcomes, including items not examined after the batch fills or because their group is already represented. The grouping does not independently establish speaker independence, and the resulting convenience sample is not a representative population sample.

The bounded FFmpeg/FFprobe subprocess pipeline checks codec, rate and channel count, decodes PCM16 without requesting rate or channel conversion, and rejects recordings outside 24–96 kHz, mono/stereo and 3–90 seconds. Decoding is capped at 91 seconds as a rejection sentinel, not an instruction to crop long recordings into acceptable ones. Each invocation has a 30-second timeout; local protocol restrictions and explicit demuxers avoid remote playlist inputs. Source audio and available transcriptions are copied into a new private bundle and checked against their observed byte hashes. The retained conversion record binds original/decoded digests, native clock, decoder policy and executable hashes/version lines; this is provenance rather than an independent audit of decoder equivalence or its dynamically linked dependencies. Lossy MP3 decoding cannot recover information absent from the source. The existing native rate gate remains unchanged.

Exact source-byte and decoded PCM duplicates are screened against selected material, and at most 32 recordings and 512 MiB of selected audio/transcript bytes are retained per batch. These limits do not include transient candidate files or small evidence manifests. Rejected candidates remain explicit in the report; a batch with no eligible recordings produces an exclusion report, not a fabricated prepared manifest. Eligible files go through the existing prepare validator, producing the normal v2 manifest for annotation. No audio is downloaded, no alignment or reference label is inferred, and no corpus admission or model training occurs.

An isolated command-level smoke test with local FFmpeg 7.1.5 and synthetic audio exercised the decoder arguments on five cases: 24 kHz mono FLAC, 48 kHz stereo FLAC and 24 kHz MP3 decoded at their native formats, 16 kHz audio was rejected by the rate check, and a 92-second FLAC reached the 91-second sentinel and was rejected by the duration check. The two eligible FLAC files retained identical PCM hashes. This tests the decoder commands and corresponding format/duration checks, not the full batch integration or real speech. Figure 17 is a schematic, not observed yield.

![Schematic of ordered local candidates, native decoding, duplicate and budget checks, prepared archive and explicit exclusions.](figures/fig-22-reference-preparation.svg)

**Figure 17.** Bounded local reference preparation (schematic; F-22). Candidate outcomes and conversion provenance remain available in the private bundle. No observed reference coverage or yield is implied [E-SPEECH-018].

### Pinned reference acquisition from the publisher-linked archive

The official distribution page now links two OSF projects: MP3 and available transcription files in yh23d, and lossless FLAC in e2j5y [@saa-download2026; @saa-refresh2026]. The acquisition adapter accepts a frozen, explicitly authorised selection of at most 128 recording candidates with operator-assigned source-group digests, individual storage file IDs, formats, versions, expected byte counts and SHA-256 hashes. Candidate ordering is preserved, and the absence of a transcription must be explicit. The live file listings were not accessible during development; no individual IDs or checksums are inferred or invented.

Individual file downloads use the documented WaterButler GET interface with version and direct parameters [@osf-waterbutler2026]. The client constructs URLs only for the two publisher-linked projects and fixed formats, refuses redirects and credentials, bounds declared input to 512 MiB, enforces per-file limits and timeouts, and checks the actual byte count and SHA-256 before acceptance. Both original audio and any selected transcription must pass verification. Failed candidates remain in the private acquisition report rather than silently changing the denominator; incomplete files are discarded. A second check of stored bytes precedes handoff to the existing local preparation pipeline. That pipeline retains its native PCM, group and duplicate gates and 32-recording limit. The acquisition directory retains downloaded files separately from the preparation bundle, so total storage may exceed either individual 512 MiB limit. No automatic demographic selection, alignment, pronunciation labelling, training or permission expansion is introduced.

Version/hash binding establishes integrity relative to the operator's selected evidence, not independent licensing, publisher origin verification or speaker identity. This is a convenience-sample acquisition path, not a representative corpus sampling method. Actual endpoint compatibility, file availability and the selected files' metadata still need live qualification. Figure 18 documents the implemented handoff and failure paths [E-SPEECH-019].

![Schematic of frozen official OSF selection, verified direct download, rejected candidates and ordinary local preparation.](figures/fig-23-osf-acquisition.svg)

**Figure 18.** Pinned official-distribution acquisition (schematic; F-23). A failed transfer remains an explicit candidate outcome; verified downloads feed the existing native-format preparation gates. No observed archive yield is implied [E-SPEECH-019].

### Optional orthographic navigation assistance

To reduce manual search within reference recordings without displaying pronunciation predictions, the optional navigation builder uses the existing pinned local ASR adapter on verified native PCM [E-SPEECH-020]. It divides each recording into disjoint 20-second ownership intervals, with up to two seconds of overlapping context on each side. The candidate must match the target's normalised orthography, have valid native word timing wholly within the owned core, avoid edge contact, have confidence at least 0.8 and last no more than three seconds. Multiple matches, unsafe occurrences or incomplete ASR suppress the hint; unsupported rates remain unsupported. The suggested viewport rounds outwards to whole seconds with an additional second of context on each side, clipped to the original recording. It is not a predicted word boundary or alignment annotation.

The offline workbench receives only availability and coarse viewport data, alongside the existing task metadata. The optional Find word area button zooms without setting start/end fields or pronunciation labels. Reviewers still listen and select exact sample intervals and their own classification. The hint manifest binds the frozen inventory, protocol, evidence class, model and configuration digests. Assisted review exports retain its digest; resume refuses mismatched assistance, and annotation decision hashes bind assistance when present. Agreement and adjudication reject mixing assisted and unaided drafts or different hint inventories. Assistance is opt-in because timing is no longer fully model-blind, and shared navigation could artificially increase boundary agreement. Use separately predeclared protocols and retain original review and hint evidence; do not pool timing results across protocols. No source transcription or model phonetic prediction is revealed, and there is no automatic reference alignment or training.

A synthetic browser smoke exercised the committed interface's coarse navigation, no automatic selection or label, preserved prior selection, disabled unavailable hint, exact playback, overlap veto and assisted export/resume. The environment required an isolated fixture SHA-256 bridge; native file WebCrypto and real local ASR remain unverified. No speech data, measured time savings, timing accuracy or agreement improvement is asserted. Figure 19 shows the design.

![Schematic of optional orthographic navigation, unavailable hint fallback and human selection.](figures/fig-24-orthographic-navigation.svg)

**Figure 19.** Optional coarse orthographic navigation (schematic; F-24). Assisted timing is not fully model-blind. No empirical accuracy or labour result is implied [E-SPEECH-020].

### Matched annotation-efficiency study

The optional single-session workbench stopwatch measures explicitly started foreground task time [E-SPEECH-021]. It accumulates monotonic browser elapsed milliseconds, pauses on task switching, saving, window blur or document hiding, and requires an explicit restart. It records starts and coarse-hint uses; unstarted tasks have null time, not zero. This does not measure verified human effort, uninterrupted listening, background work, file preparation or hint-generation cost. Timed sessions disable resume to avoid silently losing elapsed intervals; ordinary annotation remains resumable. Complete timed study receipts preserve the original review and task-level timings separately from the annotation manifest.

A frozen study plan binds the prepared inventory, distinct assisted/unaided and reference protocol digests, hint manifest, two distinct reviewer digests, independent reference annotation manifest and declared design/independence evidence. The study compares the same scheduled tasks without pooling their original agreement protocols. Its primary descriptive contrast is unaided minus assisted elapsed seconds, averaged within declared source groups and then across groups, using only tasks timed in both arms. Positive values favour assisted navigation. Report group and task denominators, missing times, complete totals only when all tasks were timed, median paired differences, hint availability and actual hint use. Include exclusions in the timing and status denominators.

For reference agreement, count status matches across all scheduled tasks and label matches across all reference-annotated tasks, treating absent annotations as non-matches rather than silently dropping them. Compare mean absolute native start/end errors in milliseconds and mean interval IoU on the identical subset jointly annotated by both arms and the frozen reference. This avoids comparing unlike boundary subsets, but conditions on successful annotation and must be interpreted alongside missingness and status/label counts. Reference quality, reviewer independence and the validity of the stopwatch remain operator-reported. A single matched batch confounds reviewer and intervention; use repeated independent batches with predeclared counterbalanced reviewer allocation before causal or generalisation claims. The protocol does not assert a speed improvement or noninferiority threshold.

A local Chromium synthetic fixture exercised the exact committed workbench: stopwatch start, pause and restart, save-triggered pause, hint count, complete-only study export, disabled resume, and null times on unstarted tasks. The isolated test used the existing Python SHA-256 fixture bridge rather than production file-origin WebCrypto. No real reference annotation, ASR run, time savings or empirical boundary accuracy was measured. Figure 20 describes the comparison design.

![Schematic of paired assisted and unaided reviewers, common frozen reference, matched denominators and descriptive outcomes.](figures/fig-25-annotation-effort-study.svg)

**Figure 20.** Matched annotation-efficiency study (schematic; F-25). Positive unaided-minus-assisted elapsed time favours assisted navigation; the comparison remains descriptive and does not establish causal benefit [E-SPEECH-021].

### Counterbalanced annotation-efficiency extension

Use two disjoint recording batches, with the same two declared reviewers exchanging assisted and unaided roles. Freeze both batch plans and an allocation evidence digest before the sessions. The common benchmark, protocols, evidence class and navigation model/settings must match; declared group, original file and decoded PCM digests must not overlap across batches. The comparison reruns both pinned matched studies rather than trusting summary numbers. Each batch retains all its timing, missingness, reference and boundary metrics. For each contrast family, average the two within-batch group-weighted contrasts with equal batch weights, only when all scheduled tasks in both batches have paired timing. Report incomplete-batch descriptive contrasts separately without imputation. This balances the additive reviewer effect under restrictive assumptions; it does not identify causal effects in the presence of reviewer-by-treatment interaction, batch differences, learning, order or carryover, and cannot verify independence or stopwatch honesty. No real measurements were obtained [E-SPEECH-022].

| Declared allocation | Assisted | Unaided |
| --- | --- | --- |
| First independent batch | Reviewer A | Reviewer B |
| Second independent batch | Reviewer B | Reviewer A |

### Location-led street interview acquisition

Street-interview publishers with geographically descriptive titles provide
an additional source-discovery route. Two public YouTube channel pages
(Billy Moore and Charles Veitch) were inspected and their stable channel IDs
registered as research-only metadata leads [@street-moore2026; @street-veitch2026].
The acquisition adapter invokes a provisioned yt-dlp executable for an exact,
operator-permitted public video, with a pinned channel, duration and encoded
byte bound, then decodes a native-rate PCM16 WAV through FFmpeg without
resampling [@yt-dlp2026]. Private source and decoded-audio hashes preserve
the acquisition chain. A separate bounded adapter proposes location context
from a title prefix and from first-person or elicited short-answer utterances
in anonymous source-clock speaker turns. It separates birthplace, upbringing,
origin and current residence; these are hypotheses for listening review, not
accent labels or identities. The source selection is vulnerable to editorial,
geographical, participant-selection and speaking-context biases; particularly
distressed, coerced or incidental participants should be excluded. No live
download, actual speaker annotation, population representativeness or corpus
yield was measured; the new local-only commands are not a scheduled collection
adapter [E-SPEECH-046].

### Native-clock street-interview analysis bridge

The local YouTube bridge invokes the existing pinned StemLab ASR and
diarization adapters on native PCM windows with disjoint 20 s cores and
up to 2 s of context per side. A final shorter core is retained. Acquisition
bytes, decoded PCM and shared analysis input are hash-bound. High-confidence
(>=0.8) in-core ASR words with continuous single-cluster activity are grouped
at speaker changes and pauses over 750 ms. Unsafe words and flagged ASR
interrupt chains; incomplete runs are not presented as complete answers.
The origin extractor receives only these bounded local chains. No cluster
identity is propagated across windows. Cross-boundary questions/answers
may therefore be missed; the approach prioritises avoiding false attribution
over recall. Native observations, turn inventories and origin lead reports
remain private, pinned and subject to listening review. Ten isolated
synthetic core tests passed in 0.11 s using copied source-binding and turn
grouping functions with synthetic block/evidence objects; real model
inference, the full local bundle workflow and scheduled deployment were
not executed. No empirical origin-detection accuracy or corpus yield is
asserted [E-SPEECH-047].

### Bounded scheduled interview collection

The approved YouTube video plans and analysis configurations can now be
scheduled on the existing serialized idle daemon worker, rather than a
competing collection process. Each operation reserves a conservative storage
budget and leaves a durable per-video reservation before acquisition or a
single native analysis core. Committed progress binds the video, plan,
configuration, acquisition receipt and successive block manifests and
assets. Restart resumes only verified committed progress; uncertain
operations remain blocked for investigation. A logical-byte cap and
free-space check defer work rather than remove retained evidence. An
isolated filesystem qualification of the copied progress and storage
validation functions passed nine synthetic tests in 0.22 s. The test
used controlled manifests and substitute upstream JSON/hash helpers; it
did not execute the full daemon or measure collection throughput. No
actual downloads, speech inference, annotation or corpus yield were
measured [E-SPEECH-048].

### Coverage-directed interview discovery

Verified creator-interview channel feeds retain a bounded publication
title snapshot. A conservative title prefix provides a filming-location
search bucket, not a speaker-origin or dialect label. A read-only worklist
deduplicates video identifiers, excludes already inventoried or retained
videos, and optionally ranks positive relative approved-duration shortfalls
using a pinned complete single-qualification coverage snapshot with a
declared observation time. Absent or stale coverage is treated as unknown;
unrecognised titles remain available. This is a deterministic discovery
heuristic, not a statistically optimised sampling strategy. Five isolated
synthetic ranking and validation tests passed; actual feed-to-worker
execution, human review and improvement in regional coverage are not
established [E-SPEECH-049].

### Automatic approved-corpus discovery feedback

The interview metadata worklist reuses the existing controller's atomic
aggregate coverage report rather than introducing another index scan.
The report is bound to the active collection-plan digest, qualification and
regional target/profile provenance. Incomplete, mixed-qualification or stale
feedback does not establish zero coverage. A default equal regional approved
duration target of one hour is a configurable-by-explicit-override discovery
heuristic, distinct from pending collection capacity; it is not a validated
sampling target. Reordering occurs when a new usable aggregate report is
published. An isolated synthetic filesystem and ranking suite passed 17
tests in 0.22 s, including simulated additions and revoked/expired-count
reductions, and rejection of stale or contradictory provenance. This does
not measure actual corpus index refresh, classifier accuracy, speaker
representativeness or collection efficiency [E-SPEECH-050].

### Broader interview sourcing and conversational origin evidence

Four additional publisher leads broaden geographic discovery towards
Brighton, South Wales, Norfolk and Northern Ireland
[@street-easyenglish2026; @street-centralclub2026; @street-norwich2026; @street-belfastlive2026].
They include street interviews, community discussions, football
conversations and local-news vox pops, with distinct editorial selection
biases. A publisher's location does not establish any participant's origin.
Select ordinary voluntary adult conversation and avoid incidental,
distressed or sensitive disclosures. The conservative origin grammar
now recognises colloquial open questions, initial discourse markers,
explicit birthplace/upbringing combinations, and up to three complete
coordinated clauses separating origin from current residence. Each
claim remains bound to its anonymous turn and full utterance interval;
only the elicited short-answer clause inherits the question interval.
Negation, indirect speech, unknown or ambiguous locations, unsupported
clause combinations and mismatched answer roles abstain in the tested
examples. Twenty-five isolated synthetic grammar tests passed in 0.13 s.
No live interview acquisition, model inference, population-level
precision or recall, or corpus-yield improvement was measured [E-SPEECH-051].

### Origin-guided native-frame candidate selection

A candidate proposer attaches self-reported location context to whole
3–20 s speech turns only within the same anonymous speaker cluster and
uninterrupted analysis chain. Unique ASR word-frame boundaries, confident
words and continuous single-cluster activity across the complete interval
are required; millisecond boundaries alone are insufficient for native
PCM extraction. The same continuous-activity guard is applied to origin
utterances before claims are produced. Origin/upbringing, birthplace
and residence form descending contextual priority tiers; multiple
strongest locations are retained as ambiguity rather than resolved into
an accent. The deterministic ranking prefers unambiguous evidence and,
within a tier, ordinary speech over the location disclosure itself.
Each proposal binds native PCM and source block hashes and the supporting
turn and claim reports. Eleven isolated synthetic candidate tests passed
in 0.23 s, using the exact copied candidate module, existing copied
cluster helper and substitute source-block and upstream evidence objects.
The new bridge integration tests remain unexecuted in a full checkout.
No actual speaker identity, empirical accent accuracy, acoustic quality
or corpus admission is established [E-SPEECH-052].

### Candidate-local acoustic diagnostics and accent hypotheses

Origin-guided ranges are reconstructed and hash-checked on the native
sample clock, then passed to the existing clip-local native waveform
diagnostics. Provisioned pinned StemLab quality models can additionally
produce P.835 estimates or an explicit insufficient-context result.
The existing acoustic speech-event and accent scorer can score a single
exact supported dialect hypothesis drawn from unambiguous stronger
self-report context, using a separate 16 kHz mono analysis copy.
Residence-only, conflicting and unsupported hypotheses abstain.
This use of origin context to select the tested label is not independent
accent verification; no calibrated threshold or acoustic admission
decision is claimed. The resulting observations bind the candidate,
PCM and model provenance and remain review-only. Twelve isolated
synthetic contract tests passed in 0.95 s, including real FFmpeg
conversion of native stereo PCM and substituted model scores.
No actual model inference, complete integrated execution, quality
calibration or corpus yield was measured [E-SPEECH-053].

### Source-bound interview review and pending corpus handoff

A local candidate handoff reconstructs exact native PCM from committed
acquisition and analysis evidence, retaining the source title, channel,
receipt and clip-local acoustic/selection bindings. Self-reported origin
leads from another turn remain evidence-labelled contextual hypotheses,
not clip-local annotations or verified regional labels. The operator can
prepare a listening copy and run the existing pinned full analysis
providers, using the daemon resource leases for the manual analysis.
The existing research corpus stage requires separately reviewed alignment
and quality evidence, an active recording-specific grant, and a passing
independent extraction qualification; held-out exclusion is checked for
the original video PCM, analysis block, candidate PCM and source group.
Staging preserves pending status and does not approve or export a clip.
Twelve isolated synthetic tests passed in 0.18 s, checking context,
private destination boundaries and qualification/review/permission
delegation with substituted upstream source readers and corpus writer.
The full model pipeline and integrated synthetic corpus workflow were
not executed. No actual participant data, corpus admission or model
quality is established [E-SPEECH-054].

### Scheduled interview review preparation and source clocks

The private review preparation queue shares the existing serialized
collection worker and operates on at most one committed candidate per
review opportunity. Stable source/candidate identities prevent uncertain
or policy-changed work from silently replacing prepared evidence. Native
listening copies and full model observations remain pending independent
review and subject to the collection storage budget. An explicitly
provisioned pinned full-analysis configuration is required; model
checkpoints are not fetched automatically. The bounded local worklist
prioritises its verified subset rather than asserting global optimality.
New acquisition receipts retain selected FFprobe stream/container timing
fields. Clip positions are exact rational native frame/rate values on
the full decoded recording clock; review trimming produces a distinct
final retained position. Original video playback alignment is not
established by these values. Synthetic Opus/WebM and AAC/M4A fixtures
reported encoded starts of -7 ms and 0 ms respectively with FFprobe
7.1.5, illustrating why encoded and decoded clock observations must not
be conflated. The whole-second seek reference is approximate, and the
original playback offset remains unknown. Twenty-eight isolated
source-clock and queue-binding tests passed in 1.11 s. Full scheduling,
inference and corpus integration were not executed [E-SPEECH-055].

### Local decoded audio presentation-clock audit

A separate local audit reconstructs the retained audio presentation
clock without changing immutable acquisition records. FFmpeg decodes
the retained source with copyts, packed signed 16-bit PCM and a filter
time base of one native sample. The output PCM SHA-256 must equal the
acquisition PCM digest; each decoded filter frame is additionally
matched against the corresponding retained WAV range by sample count
and Adler-32. Contiguous frames with a constant presentation offset
form a piecewise map, and range projections preserve discontinuities
rather than assuming a single start-time offset. Synthetic 48 kHz
three-second Opus/WebM and AAC/M4A fixtures yielded one segment each
(144,000 and 144,384 samples respectively), both starting at decoded
PTS zero. The prior encoded Opus start was negative, illustrating that
container start is not necessarily decoded start. A synthetic PCM/MKV
fixture with a nominal 250 ms inserted gap yielded three segments,
including a first discontinuity of 12,016 samples (250.333 ms).
Sixteen isolated tests passed in 6.38 s using real FFmpeg 7.1.5 and the
exact new audit module with substitute digest/file helpers. The map
describes the local decoder's presentation clock after timestamp
rescaling, not independently verified original-video playback time.
No actual YouTube stream pairing, player alignment or corpus yield
was measured, and the full repository CLI/daemon integration remains
unexecuted [E-SPEECH-056].

### Automatic presentation-clock lineage

The acquisition pipeline now attempts the local presentation audit
automatically, using the same FFmpeg launcher fingerprint and retained
PCM hashes. A separate digest binds the map to the receipt before its
audit field is appended. Reopened bundles validate this binding.
Unavailable audits retain an explicit non-estimate; cancellation and
permission errors are not converted to a successful acquisition.
The clip context records compact native-sample-clock presentation runs,
preserving discontinuities and the original proposal range. The final
reviewed range intersects those runs without rounding millisecond
coordinates, and the existing corpus context export preserves both
positions. Excessive run counts retain an explicit range-limit status.
The original video player clock remains unverified. Thirty isolated
tests passed in 12.93 s using exact copied clock modules, substitute
digest/file helpers and actual local FFmpeg on synthetic fixtures,
including Opus, AAC and PCM with a presentation discontinuity. Full
acquisition/scheduling and corpus export integration were not executed;
no real YouTube alignment or collection yield was established
[E-SPEECH-057].

### Durable review dispositions

A private SQLite journal binds terminal review dispositions to exact
prepared evidence. An immutable staging intent precedes the independent
corpus transaction; retries with identical inputs can recover without
silently changing the decision. A successful empty stage leaves the
review open. A paged local worklist omits terminal dispositions.
The design preserves original audio and does not equate pending
staging with final human approval. Twelve isolated synthetic SQLite
tests passed in 0.25 s, with a substituted corpus operation; full
queue and corpus integration and human review throughput remain
unmeasured. The operator-facing Next.js control panel is planned,
not implemented [E-SPEECH-058].

### Local browser-based review interface

The initial Next.js control panel separates browser presentation from
the host-local Python collection and validation pipeline. An authenticated
read-only server adapter resolves stable candidate IDs against the
current trusted inventory, rechecks disposition, native PCM, evidence
and permission, and exposes narrow source timing, waveform envelope,
ASR hypotheses, regional context and quality information. Listening
copies are bounded and delivered privately; the original waveform is
unchanged. The interface distinguishes model hypotheses from independent
review. Its initial browser screen does not submit review decisions or
approve recordings.
Sixteen isolated Node-side contract tests passed, covering authentication,
origin, request and audio range checks. Frontend execution, screenshot
qualification, actual integrated corpus access and annotation efficiency
remain unmeasured [E-SPEECH-059].

A subsequent server-only increment accepts an authenticated explicit dismissal
bound to the prepared status and observation digest, with a fixed reason
vocabulary. It delegates to the existing immutable local journal; identical
retries recover the same receipt, conflicts fail and the worklist excludes
terminal dispositions. No recording is reopened or removed by dismissal, and
no corpus grant, pending admission or approval is implied. Independent staging inputs are not yet implemented. Twenty-three isolated Node contract cases passed after correcting a syntax
error in the test harness. Tests cover the reason vocabulary, identifiers,
request shape and authentication; the added durable journal integration
regression has not been executed in the full checkout [E-SPEECH-060].

The next browser increment presents the fixed dismissal vocabulary and an
explicit confirmation. It retains the attempted reason after an uncertain
response and removes a candidate from the displayed queue only after a matching
terminal receipt, while retaining the original source. Refreshing a paged queue
is not proof of a recorded decision. A synthetic Chromium component harness
using the exact copied component and an older locally installed React runtime
passed six interaction groups and eleven receipt cases; two screenshots were
captured. The parent application state was substituted, and the full Next.js
and daemon integration remains unverified. No participant annotation effort or
corpus yield was measured [E-SPEECH-061].

The native trim preview exposes integer, candidate-relative half-open sample
frame intervals and displays their corresponding source coordinates. The
browser validates the authenticated PCM16 listening copy against the candidate
metadata and constructs a separate WAV by copying the selected interleaved
frames without resampling. The original evidence and transcript are unchanged;
the interval remains an unsaved preview rather than qualified alignment or
corpus admission. Nine isolated Node tests passed at 44.1, 48 and 96 kHz,
including malformed headers and invalid bounds. Six isolated Chromium
component interaction groups passed; a synthetic 48 kHz stereo selection of
48,002 frames retained exactly the expected source bytes. Pointer interaction
in the full application and integrated backend remain unverified. No actual
reviewer efficiency, speech quality or corpus yield was measured
[E-SPEECH-062].

A separate tab-local transcript draft permits explicit text-only copying of
the ASR hypothesis or manual word entry. Timing is independently entered as
integer native frames or explicitly transferred from the waveform selection;
model timestamps are not propagated into corrected words. Validation requires
bounded nonempty tokens, ordered nonoverlapping half-open intervals and
safe integer source-frame offsets. A reviewer may attest to listening and
checking the words and boundaries only after audio is loaded and the draft
validates; edits invalidate confirmation. This is a transient declaration,
not proof of independent review or persisted corpus evidence. Ten isolated
Node tests and seven synthetic Chromium component interaction groups passed.
The parent waveform and audio state were substituted; the full browser and
backend integration remain unverified. No actual annotation accuracy,
efficiency, or corpus yield was measured [E-SPEECH-063].

A subsequent backend increment stores the latest transcript draft in an
additive private SQLite journal table, with candidate, prepared observation
and native clock bindings, a revision number and canonical digest.
Optimistic revision checks reject stale edits; repeated identical content
returns the existing receipt. Current eligibility is checked on load and
save, with terminal dispositions and unresolved staging intents blocking
access under the journal transaction. Incomplete annotations can be stored,
but a declared human confirmation requires valid ordered word intervals.
This declaration is neither independently verified nor corpus admission.
The browser still uses tab-local drafts until wired to these operations.
Sixteen isolated SQLite and five isolated Node request-contract tests
passed; full prepared-candidate integration remains unverified. No
participant data or annotation-efficiency measurements were collected
[E-SPEECH-064].

A subsequent browser increment integrates the private draft operations.
The latest acknowledged revision is loaded with the candidate; explicit
saves can preserve incomplete annotations. The editor detects unsaved
differences in word text, native intervals and confirmation, warns before
discarding them, and retains local edits after an unconfirmed save. A
matching receipt must identify the candidate, prepared status, observation,
native clock and submitted content, with an advancing revision; divergent
versions are not merged automatically. An explicit restore may discard
unsaved work after confirmation. Browser unload protection is best-effort,
not a durability guarantee. Seven isolated Node tests and seven synthetic
Chromium component interaction groups passed; parent callbacks were
substituted, and full application integration remains unverified. No
participant annotation data or efficiency results were measured
[E-SPEECH-065].

The acoustic assessment backend adds a distinct private draft for human
listening observations on ordered nonoverlapping native-frame intervals.
Reviewers may describe background noise, speaker overlap, music, audible
clipping and clarity categorically, including explicit uncertainty.
Unassessed fields remain null in incomplete drafts. A confirmation
declaration requires all fields of each declared interval to be assessed,
but does not imply full-recording coverage, verified independence or
qualified quality evidence. The draft uses the same source binding and
revision safeguards as the transcript draft, with a separate journal table.
Subjective observations cannot substitute for calibrated speech-quality or
bandwidth measurements, or override existing detector vetoes. Eighteen
isolated SQLite tests and four Node request-contract tests passed; the
prepared-candidate adapter regression remains unexecuted locally. Browser
acoustic controls and qualified corpus submission are future increments.
No actual listening assessments, participant data or annotation outcomes
were measured [E-SPEECH-066].

The browser acoustic editor exposes categorical listening observations on
explicit waveform intervals or the whole candidate. Existing intervals can
be reselected for native PCM preview. Selected duration coverage is reported
separately from complete assessment counts, and no fields are preclassified.
New confirmation requires loaded audio and complete fields, including
explicit uncertainty where applicable; changes invalidate the declaration.
Separate revision-aware persistence and restoration preserve the other
annotation draft. Seven isolated Node receipt/interval tests and seven
Chromium component interaction groups passed using synthetic parent callbacks;
the full application integration remains unverified. No participant
observations, acoustic measurement accuracy, or corpus outcomes were
measured [E-SPEECH-067].

The phonetic review backend separates projected original pronunciation
hypotheses from independent human phone annotations. Native word windows
and individual pronunciation alternatives are exposed without private model
provenance; no correspondence between original hypothesis indices and
corrected words is assumed. The human draft is bound to the exact saved
confirmed transcript revision, prepared candidate and observation. It
supports ordered nonoverlapping native phone intervals inside each reviewed
word, or explicit uncertainty. Confirming the draft accounts for every word
but does not qualify gaps, uncertainty or pronunciation accuracy. Subsequent
transcript revisions invalidate access to earlier annotations without
deleting their historical records. Twenty-one isolated Python tests and
four Node request-contract tests passed; the integrated adapter and browser
remain unverified locally. No actual pronunciation accuracy, participant
observations or corpus admission were measured [E-SPEECH-068].

The phonetic editor now distinguishes original model pronunciation windows
from corrected transcript word indices. Reviewers select native waveform
ranges, enter or edit phone symbols manually, adjust boundaries and declare
uncertainty without copying model labels. Saved phonetic work binds to
the exact current confirmed transcript revision; successful transcript
revision changes invalidate the editor state, with explicit safeguards
for unsaved annotations. Receipt checks require matching submitted
content and an advancing revision. Eight isolated Node tests and six
Chromium component interaction groups passed; the full-panel test with
an intercepted backend remains unexecuted locally. No real phonetic
accuracy, participant observations or qualification outcomes were measured
[E-SPEECH-069].

A read-only review preflight combines the three latest saved annotations in
one private SQLite snapshot. It reports confirmation declarations, the
intersection of fully assessed acoustic intervals with the first-to-last
reviewed word span, the subset without declared defects or uncertainty, and
uncertain phonetic words and uncovered frames within annotated words.
Revision binding prevents reuse of stale phonetic drafts. These are
conservative draft diagnostics, not changes to the selection policy or
evidence of independently qualified acoustic or phonetic accuracy. A clear
draft report still explicitly identifies unperformed qualification, rights,
speaker and staging checks; submission and training remain unauthorized.
Ten isolated SQLite tests and two Node request tests passed; full adapter
integration remains unexecuted. No actual participant observations or
qualification outcomes were measured [E-SPEECH-070].

The corresponding browser checklist presents saved revision summaries,
word-span assessment coverage and declared uncertainty, and the unchecked
independent requirements. It validates response identity, count bounds,
blocker consistency and the non-authorizing flags. Unsaved changes and
revision mismatches are explicit, and a failed refresh removes the displayed
snapshot. Six isolated Node tests and five synthetic Chromium component
interaction groups passed; full-panel fixtures were expanded but not run
locally. This is a diagnostic interface, not qualification, approval, or
submission evidence [E-SPEECH-071].

A private host-side annotation bundle binds the current saved transcript,
acoustic and phonetic records to the prepared observation and native
clock. An explicit bundle-bound staging decision compares independently
supplied word text, source-frame boundaries and phone sequences against
that bundle while holding the disposition journal write lock, before
reserving the immutable request. This prevents intervening draft changes
from altering the submitted annotation revision. No calibrated scores,
speaker turns, consent or qualification are inferred from the drafts.
The existing independently qualified pending-corpus route remains
responsible for admission checks. The private bundle retains phone
boundaries, but those boundaries are not yet part of the corpus export
contract. Twelve new isolated SQLite tests and ten existing readiness
tests passed; the integrated staging fixture was not run locally.
No actual corpus admission or training was performed [E-SPEECH-072].

The browser bridge subsequently gains a host-provisioned staging manifest
with exact decision digests. Browser requests contain only candidate,
prepared observation and decision identifiers; private review, qualification,
corpus and grant inputs remain host-side. Read-only status distinguishes
missing provision, changed evidence, unresolved reservations and matching
terminal receipts. A provisioned status does not certify independent
qualification or rights, which are rechecked by the existing staging path.
Five isolated tests passed against the staging module and disposition journal
with substituted bundle evidence. The complete adapter and actual corpus
submission remain unverified locally; no participant data or qualified
admissions were generated [E-SPEECH-073].

The browser submission controls require a provisioned decision, a clear
saved-draft diagnostic and explicit operator confirmation before an
initial attempt. A digest-only tab-local recovery reference preserves the
exact requested decision across reloads and reconnects in the same tab.
The controls distinguish uncertain outcomes from verified pending-stage
receipts and allow identical retries without reopening editable drafts.
Storage loss or tab closure may require host-side reconciliation. No
approval, export or training is inferred from a receipt. Five isolated
Node tests and five isolated Chromium component interaction groups passed;
full-panel recovery fixtures remain unexecuted locally. No actual corpus
admission or participant data were generated [E-SPEECH-074].

Pending corpus inspection is exposed through a host-selected research
registry using read-only bounded SQLite queries. Exact clip record and
native PCM identity, pending state and active grant bindings are checked
before returning a restricted evidence projection or native WAV. The
projection retains reviewed word clocks and phone sequences, quality
intervals and selected capture provenance without exposing private proof
references or arbitrary context values. Inspection does not authorize
final review, export or training. Nine isolated SQLite tests passed with
synthetic grant validation; the integrated corpus and request fixtures
remain unexecuted locally. No participant data or corpus outcomes were
measured [E-SPEECH-075].

The pending corpus inspector exposes that restricted projection as a
separate authenticated workspace, with explicit audio retrieval and
client-side native WAV and PCM digest checks. Word seeking translates
absolute source frames to clip-relative time. Reviewed phone sequences
and original quality-interval clocks are preserved without implying new
alignments or measurements. Selection changes and workspace exit release
private audio. Five isolated Node tests and six synthetic Chromium
interaction checks passed; the full application fixture remains
unexecuted locally. No real participant data, approval or export was
performed [E-SPEECH-076].

A final-review endpoint shares the existing host review record validator
and records explicit human approval or rejection in an existing private
research registry transaction. Approval requires the complete checklist,
exact PCM/source/clock and active grant binding, and the reviewed speaker
must match the grant. Rejection remains possible without an active grant
and without disclosing audio. Exact-repeat decisions return a redacted
receipt with request and review digests; conflicting decisions cannot
overwrite a terminal record. The receipt records historical review state,
not current export or training eligibility. Twenty-three isolated SQLite
tests (fourteen new) and two Node request tests passed; full integration
remains unexecuted locally. No real participants or actual corpus approvals
were involved [E-SPEECH-077].

The final-review interface separates the staged transcript from the
reviewer's final text and requires explicit speaker, dialect and evidence
references and eight independent checklist declarations. Editing these
fields invalidates declarations. A digest-only tab-local recovery reference
binds the exact final decision; terminal receipts are verified against the
original request, while pending retries require the same inputs. No private
review text is persisted in browser recovery storage. Five isolated Node
tests (including a Python/JavaScript Unicode digest parity fixture) and six
synthetic Chromium component interactions passed. Full-panel integration
remains unexecuted locally. The interface does not establish that a human
actually listened or independently verified the supplied evidence, and no
actual final corpus decisions, exports or participant data were produced
[E-SPEECH-078].

A bounded read-only corpus overview projects the existing incremental
coverage index alongside exact historical review-state counts. It separates
cached regional duration and diversity from exclusions, unindexed rows and
scan truncation, and distinguishes uninitialized or stale policy from
measured coverage. The same diversity accumulator summarizes reviewed
speaker aliases, source concentration and context categories without
revealing identities; reviewed phrase hits and provisional acoustic target
hits remain distinct. No raw PCM or review/grant bodies are queried, and
no live export validation or verified phonetic coverage is implied.
Thirteen isolated SQLite tests and two Node request tests passed. The
synthetic full-index parity fixture remains unexecuted locally; no actual
corpus yield or participant measurements were produced [E-SPEECH-079].

The associated visual dashboard distinguishes historical decisions from
bounded cached regional coverage and explicitly identifies unindexed,
unscanned and excluded rows. Regional duration and diversity, source-kind
and reviewed-context distributions, reviewed phrase hits and provisional
acoustic hits remain separate projections. Unavailable or malformed
snapshots do not appear as zero measurements or retain stale charts.
Client-side validation checks accounting identities and evidence flags;
no live export validation or verified phone coverage is implied. Five
isolated Node tests and six synthetic Chromium interaction checks passed;
the integrated workspace fixture remains unexecuted locally. No actual
corpus yield, participant data or training results were measured
[E-SPEECH-080].

To distinguish genuinely unrepresented configured targets from missing
coverage, the index retains the validated target definitions alongside
the existing policy digest. A digest-only policy is enriched during the
normal index operation without changing its identity or invalidating
entries. The dashboard projects every configured regional target,
including zero-hit targets, from the same cached snapshot. Shortfalls
are calculated only for a complete single-qualification scan; partial
or mixed-qualification scans expose observed lower bounds and unknown
shortfalls. Reviewed phrase counts remain distinct from provisional
acoustic target counts. Twenty-four isolated SQLite tests, nine Node
tests and six synthetic browser checks passed; the integrated fixtures
remain unexecuted locally. No real corpus yield or verified phoneme
coverage was measured [E-SPEECH-081].

The incremental coverage index also retains compact reviewed speech
statistics. Word-level phone label counts require exact correspondence
between the independently reviewed staged words and the final transcript;
changed transcripts and missing evidence are excluded and distinguished
from older cache entries awaiting enrichment. Regional counts describe
label occurrences and clips containing labels, not verified phoneme
boundaries or complete phoneme inventories. Independently reviewed
quality intervals are intersected with the native clip clock and require
complete nonoverlapping aligned coverage; six duration-weighted
histograms summarize the stored measurements. The bounded normal host
refresh enriches older counted entries without resetting the existing
policy. Forty-three isolated Python tests, thirteen Node tests and five
synthetic Chromium checks passed; full host refresh and application
integration remain unexecuted locally. No actual corpus measurements,
new phonetic verification or training outcomes were obtained [E-SPEECH-082].

The bundle-bound staging path now preserves a clip-scoped projection of
saved human word and phone boundaries and categorical listening intervals
inside the immutable corpus record. Original bundle and revision digests
bind provenance, while the absolute native source clock and selected
scope prevent disclosure of neighbouring words. The projection must
match the independently reviewed word clocks, text and phone sequences;
it neither verifies phone boundaries independently nor calibrates the
categorical acoustic observations. The original staged transcript remains
the annotation referent after a final text correction. The existing
export and live revalidation path includes this immutable record; no
historical record identity is rewritten. Seventeen isolated projection
and validation tests passed. Full staging-to-export integration and
SonicMoves consumer qualification remain unexecuted locally; no actual
participant data, corpus exports or model training were produced
[E-SPEECH-083].

A dependency-free consumer reference checks the scoped annotation
projection against immutable record and review identities, native source
and clip clocks, observation/revision references, independently reviewed
word evidence and categorical listening coverage. It derives exact
clip-relative staged timing without altering the original record or
attributing timing to corrected final text. The existing qualified entry
loader invokes this conformance check before export and revalidation.
Twenty-four new conformance tests and seventeen existing producer tests
passed in isolated execution. This verifies synthetic metadata consistency,
not live rights, phonetic accuracy or synthesis model readiness. Full
integration remains unexecuted locally and access to the actual SonicMoves
repository was unavailable; no consumer implementation, participant data
or training outcome was produced [E-SPEECH-084].

### Private annotation-results figure staging

The figure validator also checks feasibility of paired timing counts before generating or verifying assets. If N tasks are scheduled, A and U are timed in the assisted and unaided arms, and P are paired, then A + U - P cannot exceed N. If G source groups are represented and H have at least one paired task, G - H cannot exceed N - P. These necessary bounds reject contradictory totals even when the nested and outer reports have been repinned; they do not prove the underlying task memberships. An isolated synthetic exercise reproduced four invalid-count acceptances; after enforcing both bounds, all nine cases passed, including five feasible configurations with complete, asymmetric, disjoint or clustered timing. The test used the exact copied figure-row validator, helper functions and controlled aggregate fixtures, not the full study pipeline [E-SPEECH-044].

The pinned counterbalanced report can be rendered offline into separate signed timing contrasts, paired timing coverage and reference-label agreement panels with exact CSV inputs and asset hashes. Timing uses a symmetric linear scale around zero; positive unaided-minus-assisted values favour assistance, while the balanced value remains unavailable unless both batches have complete paired timing. Coverage reports paired tasks divided by scheduled tasks. Reference-label agreement counts matches divided by reference-annotated tasks (not just successful arm annotations). Both batches must have at least three declared groups to display coverage; timing additionally requires three paired-timed groups per batch. Label panels conservatively withhold batch strata without complete reference annotation, because the report does not identify the number of groups contributing to the label denominator. These are private staging gates, not disclosure guarantees. F-26 is reserved for eventual reviewed empirical figures; no numerical results or uncertainty estimates are claimed [E-SPEECH-023].

### Frozen batch allocation before review

A private allocation adapter freezes the selection, prepared inventory, seed and two declared reviewer digests. It reconstructs the inventory from original source and native decoded bytes, requires six or more distinct declared groups with one recording per group, and rejects repeated original or decoded PCM digests. It ranks group digests by a domain-separated canonical SHA-256 of policy, seed and group, then alternates ranks into the two batches. Group counts differ by at most one; unsupported-native-rate recordings remain explicit, not silently discarded. No outcomes or acoustic predictions enter allocation. Batch manifests and the reviewer-role swap are pinned in a private report. The comparison can verify that report against both actual prepared inventories, reviewer assignments and the declared allocation evidence digest. This supplies reproducible assignment, not verified randomisation, precommitment or speaker independence; an operator may still choose seeds or groups, and coverage/quality imbalance and order effects remain possible. No actual archive allocation or annotation experiment was performed [E-SPEECH-024].

### Staged reference and comparison workbench preparation

A local setup adapter binds the generated allocation report, the two prepared inventories, three distinct annotation protocols, a distinct declared reference reviewer, and the navigation model and settings. It first generates only the unaided reference workbenches and a receipt with the exact HTML digests. The second stage verifies that receipt and rechecks source bytes, requires complete unaided reference decisions for both batches, validates the frozen navigation settings, and produces the existing matched-study plans and counterbalance design. Four timed comparison pages are assigned to the two reviewer directories using the frozen role swap; only assisted pages receive coarse navigation hints. Reference decisions and study plans are kept in a separate operator directory and are not embedded in the comparison pages. This is a single independent reference reviewer workflow, not an adjudicated multi-reviewer reference. File separation is not an access-control mechanism: an operator must distribute only the assigned pages and appropriate source audio, retain the original private receipts, and prevent access to reference answers or the other reviewer's decisions. Digests do not prove reviewer identity, chronological precommitment or actual blinding. No real annotations or experiment measurements were produced [E-SPEECH-025].

### Private receipt intake and completion

The local intake adapter verifies the frozen arm-stage receipt, exact retained workbench HTML bytes, both batch plans, source bytes, reference and navigation bindings, and the original allocation. An operator-declared submission inventory binds the four expected receipt slots to canonical digests or explicit nulls. The read-only status distinguishes missing, unregistered, missing-pinned-file, invalid and accepted submissions without exposing decisions or raw error content. It validates complete timed receipts against the assigned protocol and navigation condition before counting them as accepted. Only all four accepted receipts allow a new private completion bundle, containing the submission inventory, status, counterbalanced report and evidence-linked figure bundle. A completion receipt binds the resulting report and figure manifest; no existing output or submitted file is changed. Missing timings within accepted receipts remain missing observations, not incomplete submission files. This verifies artifact consistency, not actual human authorship, labour, blinding or publication eligibility. No real completed experiment was performed [E-SPEECH-026].

### Publisher metadata resolution before acquisition

The official archive download page confirms the separate OSF lossless and MP3/transcription projects and their CC BY-NC-SA 4.0 terms [@saa-download2026; @saa-refresh2026]. The OSF API v2 file-detail documentation exposes file identity, current version, byte size, SHA-256 and a provider download link [@osf-apiv2-2026]. A bounded metadata-only resolver accepts a pinned, explicitly ordered inventory of chosen storage IDs, expected filenames and declared group digests. It checks the returned identity, provider and exact publisher-project download path, and emits the existing version/hash-pinned acquisition contract only if every requested record resolves and the aggregate acquisition budget is satisfied. Missing hashes, ambiguous or changed identities and network errors remain explicit. The private report records metadata response digests and resolved pins, not participant demographics or audio. Metadata resolution does not prove the source grouping, speaker consent, rights for synthesis training or permission for commercial reuse. The live OSF project listing was inaccessible during development; no real archive file was resolved or downloaded [E-SPEECH-027].

### Bounded publisher catalogue discovery

The OSF API describes provider file listings and collection pagination [@osf-catalogue2026]. A private discovery adapter scans only the two publisher-linked storage projects, constructs folder listing paths from validated storage IDs, and accepts pagination only within the same listing endpoint with the next sequential page number. Each page is bounded by the metadata transport's JSON size, socket timeout and run deadline; the traversal additionally limits page count, folder depth and retained candidates. Only project-appropriate FLAC, MP3 and text file specifications with matching download identities are retained. Invalid entries, duplicate storage IDs, truncation and network failures remain explicit; a completed traversal is not a verified immutable snapshot. A separate pinned operator choice maps selected IDs to declared source-group evidence and optional explicitly matched transcription IDs. Partial catalogues require explicit acknowledgement. File-detail resolution remains mandatory before download; filenames alone do not establish accent, speaker identity, transcript pairing, recording quality or synthesis rights. Live archive listing access remained unavailable; no real catalogue or recording was obtained [E-SPEECH-028].

### Coverage-driven candidate planning

A deterministic offline planner prioritises explicitly reviewed archive candidates using marginal fractional target-deficit reduction, averaging contributions within the regional and pronunciation dimensions and summing the two dimension scores. Each selected declared group contributes at most one recording. Ties favour higher reviewed quality, smaller estimated byte cost, then a seeded SHA-256 rank. The greedy heuristic is not a globally optimal set-cover solution. Frozen inputs bind catalogue and review digests, baseline and target counts, research-rights declarations, group evidence and optional regional, pronunciation, quality and size evidence. Unknown regional or pronunciation coverage contributes no gain; unknown quality is not promoted to a measured score and fails a configured minimum. Unknown byte size uses the maximum permissible per-file size. Withheld or unreviewed research rights and duplicate group/transcription identities are excluded. The output records projected coverage and remaining deficits, not measured population coverage; baseline counts and declared group independence are not independently established. The proposed choice must be reviewed and separately resolved through the publisher metadata adapter. A second offline check recomputes the proposed choice and compares the pinned resolved selection's declared byte total against the original cap. It does not verify downloaded bytes or authorize acquisition or training. No real regional distribution or pronunciation accuracy has been measured [E-SPEECH-029].

### Realised coverage and feedback to acquisition planning

The reconciliation adapter recomputes the pinned coverage proposal, verifies the resolved file identities and original byte cap, and checks the acquisition and preparation reports against retained source bytes, candidate manifests, native WAV inventories and conversion evidence digests. It distinguishes proposed, acquired, prepared, reference-complete and usable contrast groups. Complete reference manifests may cover disjoint subsets of the prepared inventory; unknown, overlapping or changed subsets are rejected. The usable contrast numerator counts only independently reported A/B annotations validated against native word bounds. Other and ambiguous labels, explicit exclusions, missing review and failed downloads or preparation receive no A/B coverage credit. A regional addition requires a declared regional label and at least one usable A/B annotation in that recording; it is not independently verified regional provenance or a general acoustic-quality measurement. The resulting report compares planned and realised additions, preserves remaining deficits, proposes updated baseline counts and retains source-group digests for exclusion from future rounds. Baseline counts must be reviewed for prior overlap before reuse; no automatic subsequent acquisition or training is authorized. The evidence class remains explicit, and an incomplete review is not a completed study. No empirical coverage measurements were obtained in this increment [E-SPEECH-030].

### Persistent acquisition ledger and subsequent collection rounds

The coverage ledger stores an explicit, pinned genesis with baseline counts, evidence class and known prior identity digests, followed by up to 64 ordered pinned reconciliation reports. It replays each round rather than trusting accumulated totals: per-group A/B credit is recomputed, initial and resulting counts must match, and repeated plan/report/acquisition pins and group, storage-file, original-audio or decoded-PCM identities are rejected. Retained recordings must have complete reference decisions before a round is closed; a round with no successful preparation may close without reference credit. Acquired but unprepared groups and original files are also recorded to avoid redundant downloads, not to imply usability. The next-round adapter automatically inherits baseline counts and fixed target labels, filters previously acquired groups and storage IDs from reviewed candidates, and invokes the existing greedy planner. A post-resolution preflight additionally checks original-audio hashes and the planned byte cap; decoded PCM duplication is detectable only after decoding. Snapshots are immutable by convention and emitted to new files, with externally retained pins. Replay checks reported evidence and arithmetic, not independently authenticated speakers, source rights, chronological order or baseline completeness; the operator must retain the original artifacts and ensure only one canonical history is used. Separate synthetic and independently reported ledgers cannot be mixed. No new acquisition, training or actual corpus measurement occurred [E-SPEECH-031].

### Acquisition failure diagnostics and local recovery

A recovery adapter validates the original acquisition and preparation artifacts against the resolved selection and retained source bytes. A conservative classification distinguishes transient network failures, recoverable local decoder or capacity failures, duplicate evidence, native-format exclusions and integrity or other review requirements. Local candidate manifests prioritise capacity-deferred recordings before decoder timeout/error cases; a separate retry selection retains the exact publisher version and hash pins for transient network failures. HTTP errors without a known status and integrity failures are not automatically retried. Local recovery reuses original downloads under the existing native decoding policy, checks conversion and source pins, revalidates the original acquisition after processing, and identifies overlaps with previously prepared source-group, original-audio and decoded-PCM identities. Recovery artifacts are separate private candidate bundles; overlap flags are diagnostic and do not confer new coverage credit. Superseding or incorporating recovery results into an existing round requires separate reconciliation, avoiding double counting. Neither actual consent nor permission for synthesis is inferred. No real recovery experiment or network retry was executed [E-SPEECH-032].

### Recovery amendments to closed collection rounds

Recovery amendments are appended as events to the existing pinned coverage ledger, without replacing the original reconciliation or retroactively changing historical baselines. The local amendment builder revalidates original planning and acquisition pins, the recovery receipt, source bytes, native preparation and conversion evidence, overlap diagnostics and a complete reference annotation manifest. Only previously acquired but unprepared identities from the named original round can be promoted. Replay preserves their existing group, storage and original-audio identities, adds a previously unseen decoded PCM identity and credits only usable A/B references under the original declared region and campaign family targets. Each group can be promoted once, including promotions with no usable contrast credit. Repeated events, mismatched identities, mixed evidence classes and duplicate PCM are rejected. Subsequent acquisition plans inherit the updated baseline, without counting a second acquisition. The ledger still replays reported, externally pinned evidence rather than authenticated identity or consent; the 64-event bound includes amendments. No actual recovered archive recordings or empirical results were obtained [E-SPEECH-033].

### Reproducible cumulative collection graphics

A private campaign reporting adapter replays the pinned acquisition and recovery ledger before calculating aggregate statistics. Its acquisition-efficiency panel reports acquired groups per planned acquisition opportunity, initial preparation per acquired group, recovered groups per initially unprepared group, final prepared groups per acquired group, and usable contrast groups per acquired group. Acquisition opportunities may repeat across failed attempts; these are descriptive operational ratios, not unique-population estimates or causal recovery effects. Recovery amendments increase prepared and possibly usable counts but not acquired counts. A coverage panel separates summed proposed additions from realised increments over the declared genesis and remaining deficits, by region and pronunciation family. Repeated planned opportunities are not treated as unique realised groups. The cumulative panel uses ordered ledger events, not elapsed time. Each SVG has a corresponding exact CSV table and source, generator and output SHA-256 bindings. A conservative minimum of three acquired groups and label-level realised additions gates private staging values; complementary cells and comparisons across snapshots may still disclose small counts, so release review remains mandatory. Synthetic and independently reported evidence are labelled separately. No statistical uncertainty, independently verified regional identity, actual corpus measurements or permission to train is inferred [E-SPEECH-034].

### Publisher pagination qualification

The publisher's API documentation uses sequential page links, and the OSF support examples include an explicit JSON representation selector [@osf-pagination2026]. A compatibility correction allows only the additional `format=json` or `format=jsonapi` parameter on an otherwise identical official listing endpoint and reconstructs the next request from those allowlisted values. Repeated, blank, unexpected and nonsequential parameters, control characters, fragments and altered endpoints are rejected. An isolated Python 3.13.5 execution of the copied parser function exposed the blank-value parsing edge case; after correction all 20 positive and negative cases passed. This is a function-level synthetic result, not a successful live catalogue traversal or full repository test run. The two archive endpoints remained inaccessible through research retrieval, local GitHub DNS resolution failed, and CI was queued [E-SPEECH-035].

### Native decoder boundary qualification

A focused synthetic audio qualification used the current native decoder and WAV verification functions copied into an isolated Python 3.13.5 harness with real FFmpeg/FFprobe 7.1.5. Generated deterministic tones covered FLAC at 24, 48 and 96 kHz, mono and stereo, the inclusive 3 s and 90 s duration boundaries, and MP3 at 24 and 44.1 kHz. Negative cases covered 2 s and 92 s durations, a 16 kHz source, three channels and malformed FLAC bytes. Eleven of twelve cases initially met their expected outcome. Corrupt FLAC was rejected but misclassified as unsupported native rate because the forced demuxer returned a zero rate. Requiring positive stream dimensions corrected the diagnostic; all twelve cases then passed. All five accepted PCM16 FLAC fixtures matched the original PCM hash exactly, and the two accepted MP3 fixtures preserved decoded rate, channel count and frame count; lossy waveform equivalence was not asserted. These are isolated function-level synthetic technical measurements, not corpus yield or full repository qualification. The regression matrix is now part of the test suite, and Linux CI explicitly requires FFmpeg/FFprobe. Live archive access and full CI remain outstanding [E-SPEECH-036].

### Acquisition-to-preparation integration qualification

An isolated synthetic integration harness used copied current acquisition, batch preparation and reference verification functions, an in-memory HTTP response adapter (no live network), and real FFmpeg/FFprobe-generated FLAC. Seven planned candidate recordings yielded five acquired filesets; a corrupted hash and simulated network failure were rejected and their directories removed. A second offline preparation of the retained inputs accepted two distinct eligible recordings and rejected one identical original, one alternate FLAC encoding with identical decoded PCM, and one unsupported 16 kHz recording. Both selected PCM hashes and the retained transcription hash matched the synthetic inputs. A separate negative test exposed a contradictory fetch receipt that was accepted despite correct source bytes. The correction requires exact receipt agreement with the pinned file specification and canonical URL, including integer version and size, before preparation. The isolated harness then passed both tests (2.63 s). Reconciliation and recovery now also check historical acquired receipts against the pinned specification; associated repository regression tests are added but were not executed in the isolated harness. These results qualify selected synthetic interactions only, not live publisher access, independent annotations, or corpus yield [E-SPEECH-037].

### Eligible-only recovery reference inventories

A review-contract inspection identified that recovery previously flagged overlapping recordings but required complete annotations for the entire recovered preparation bundle before issuing an amendment. This unnecessarily scheduled duplicate recordings for human review. Recovery now regenerates a separate prepared inventory from exactly the nonoverlapping eligible selection, verifies that its native evidence rows equal the original prepared rows, and pins it in the recovery receipt. The amendment builder reconstructs and checks that inventory and validates complete annotations against it, rather than the full recovery bundle. Overlapping recordings remain in the original preparation and diagnostic evidence but cannot generate review tasks or amendment credit. An isolated Python 3.13.5 harness using copied inventory and annotation-validation functions and real FFmpeg-generated FLAC passed five synthetic cases in 1.24 s: eligible-only annotations and rejection of full-inventory binding, incomplete review, invalid selection IDs and changed preparation evidence. The harness first required missing copied constants and imports to be restored; that was a harness setup error, not a repository defect. Full recovery and ledger-amendment regression tests are added but remain unexecuted locally. No actual speech, reviewer behaviour or corpus coverage was measured [E-SPEECH-038].

### Recovery evidence replay qualification

A targeted replay exercise identified that recording-group and PCM deduplication alone did not prevent reuse of a recovery receipt, annotation manifest or prepared-inventory digest in a differently pinned amendment claiming another group. Replay now rejects reuse of any of those three evidence bindings within the campaign, while distinct recovery inventories remain eligible to contribute once. The replay state is reconstructed from the event history, including evidence pins; no mutable index or snapshot schema change is needed. An isolated Python 3.13.5 harness copied the ledger's replay and validation functions and the campaign metric function from the pinned source, with their required helper functions and constants. Seven of ten initial replay cases passed; three exposed reuse of the respective evidence bindings. After correction, ten replay cases and two reporting cases passed (12/12 in 0.13 s). In the synthetic campaign, six acquired groups remained six after two promotions, prepared groups increased from three to five, and four groups had usable contrasts. This is a function-level synthetic qualification, not a full acquisition/recovery execution, rendered-asset validation or empirical speech result. A pinned report is not a guarantee of authentic underlying annotations [E-SPEECH-039].

### Campaign figure rendering qualification

An isolated rendering exercise used the campaign SVG function copied from the pinned source, Python 3.13.5, CairoSVG 2.8.2 and synthetic data. Initially two of ten cases passed; the failures covered indistinguishable withheld/unavailable labels, unwrapped long labels, rounded integer count labels and acceptance of invalid percentage values by the rendering boundary. The renderer now wraps long labels with row heights that accommodate multiple lines, distinguishes withheld values from unavailable values, retains exact integer count labels, and rejects nonfinite, negative, Boolean or out-of-range numeric inputs. All ten rendering cases passed after correction. Two additional isolated bundle tests used the copied asset writer and controlled metric inputs with substitutes for upstream ledger and file helpers: repeated generation produced identical six-asset bundles with verified SHA-256 hashes, exact CSV values and rasterisable SVGs; a simulated rendering failure removed the partial output directory. The final isolated suite passed twelve tests in 0.86 s. This qualifies selected rendering and serialization contracts, not full ledger-to-asset integration or suitability for a particular journal's final page size. All inputs were synthetic and no empirical speech findings are asserted [E-SPEECH-040].

### Foreground stopwatch interaction qualification

The annotation-efficiency workbench uses an explicitly started per-task stopwatch; elapsed time is reported foreground time, not independently verified labour. A targeted synthetic Chromium exercise used the current inline timing handlers and ordinary review-export handler in a small DOM, with a controlled monotonic clock and dispatched lifecycle events. Two of five initial cases passed. The three failures were missing explicit pause on page-hide, missing explicit pause on ordinary review export, and displaying a hint-only (never started) task as a measured zero-second interval. The corrected handlers pause on page-hide and either export, and display "Not timed" until a task has a recorded start. The existing receipt convention preserves null for missing time and integer zero for a started zero-duration interval, including hint counts independent of the stopwatch. All five corrected browser tests passed. The tests exercised actual Chromium DOM handlers and file downloads, but simulated the clock, visibility/focus state and lifecycle events; they are not measurements of annotation effort, real background throttling or reviewer behaviour. A repository test additionally exercises task switching and saving exclusions in the full template, and Linux CI explicitly requires Chromium qualification. Full-template integration and reviewer agreement remain unverified locally [E-SPEECH-041].

### Counterbalanced comparison arithmetic qualification

An isolated synthetic exercise of the current counterbalance validation and aggregation functions found that a comparison without a supplied allocation report could accept repeated source-group, original-audio or PCM identities within one batch. It could also combine batch plans with different declared study-design evidence. The validator now requires unique identities within each batch as well as across batches and common study-design evidence. Five of nine initial cases passed; all nine passed after correction. Controlled batch effects of 1 s and 3 s for two and four tasks respectively produce an equal-batch contrast of 2 s, rather than the task-weighted 2.333 s; incomplete paired timing leaves that contrast unavailable. Additional isolated matched-study arithmetic tests checked interval intersection-over-union, native sample-clock errors, missing timing, reference-label denominators including abstentions, and the common jointly annotated boundary subset. One initially incorrect expected IoU in the test harness was corrected from two-thirds to one-half without changing the implementation. The final combined isolated suite passed 15 tests in 0.09 s. The copied functions were exercised with synthetic controlled inputs and substituted upstream receipt, plan, annotation and navigation validators, not a complete checkout or real reviewer receipts. These checks establish selected arithmetic and design invariants, not reviewer independence, reliability in a population, or a causal speed benefit [E-SPEECH-042].

### Completed annotation-study bundle integrity

The existing four-slot intake validates submissions before analysis. A completion verifier now runs automatically after writing the private completion bundle and can be run again using an externally retained canonical completion digest. It checks the fixed artifact inventory, complete accepted-slot status, distinct receipt pins and their correspondence to the nested matched reports, the counterbalanced report validation and canonical digest, the report's exact file-byte digest, evidence class, figure manifest, and all six expected CSV/SVG byte digests. Duplicate JSON keys, unexpected files and noncanonical paths are rejected. Generator and helper digest bindings are retained without requiring the installed generator to match historical software. A failed final verification removes the newly created incomplete bundle. An isolated Python 3.13.5 filesystem harness with the exact verifier function and substituted upstream module helpers passed 15 synthetic cases in 0.13 s. This is integrity verification relative to a trusted external pin, not proof of original receipt authorship, independent reference quality, live acquisition or publication eligibility. The full staged-study integration and figure-metric validator were not executed in that isolated harness [E-SPEECH-043].

### Full-queue analysis-only scheduling

The discovery child now checks the active private retention queue before receiving a stream. When capture capacity is exhausted but unanalysed retained material and some byte capacity remain, the configured local full-analysis batch runs without a receiver pass; otherwise the full queue returns a no-capture result. Both outcomes explicitly report zero new capture exposure and zero newly retained clips, not a failed or unknown capture measurement. A shared capacity calculation is used by the controller and child; receipt sizes remain subject to transactional storage limits. Synthetic regression tests are added for no-capture and local-backlog dispatch, but were not executed in a full checkout. No live throughput or corpus-yield improvement is asserted [E-SPEECH-045].

### Expanded location-led speech discovery

The street-interview worklist now recognizes 152 place names across the
existing twelve geographic discovery buckets, compared with 87 in the
prior bounded vocabulary. In addition to explicit title prefixes it
recognizes constrained interview, conversation and walking location
phrases. Easy English's publisher metadata illustrates why title-prefix
matching alone misses potentially relevant interviews
[@street-easyenglish2026; @street-easyenglish-title2027]. Two additional
football interview publisher leads extend the discovery catalogue
[@street-magpie2027; @street-sinclair2027]. Conflicting explicit cues and
known compound locations abstain; geographic leads are not speaker
attributions. The expanded vocabulary also supports complete-clause
self-reports, which remain separate review evidence. The existing
coverage-based ordering is reused without admitting speech or changing
recording permission. Thirty-eight isolated synthetic tests passed;
no live feed, real recording, acoustic classification, approval or
collection-yield improvement was measured [E-SPEECH-085].

### Historical publication discovery

The regional intake worker now extends explicitly approved YouTube
metadata watches beyond recent RSS publications through a bounded
flat channel-tab listing (up to 500 positions per attempt).
The upstream extractor documents missing flat-entry metadata
[@yt-dlp2026; @yt-dlp-flat2027]. Therefore catalogue observations remain
separate from dated RSS publications; unknown publication dates stay
null and channel-tab membership is not verified video ownership.
A durable cadence, atomic snapshot replacement, permission rechecks,
metadata caps, duplicate elimination and coverage-aware ranking are
implemented. The next implementation rotates the window through up to 5,000 listing positions, using a persistent channel-bound cursor and a 450-position stride (50-position overlap), with atomic advancement after success and wrap on short pages or the position cap. A subsequent implementation accumulates distinct watch/video observations, refreshes duplicate IDs, and retains prior leads across empty windows and rotations. The shared 10,000-row cap admits new IDs only while capacity remains; known IDs can still refresh and the cursor advances with explicit capacity omissions. A changed channel removes obsolete observations. Up to 2,000 RSS and 10,000 historical observations are ranked before worklist selection, reducing position-cutoff bias. A further capacity policy interleaves distinct video IDs across currently approved channel IDs and title-derived geographic buckets before considering redundant watch observations or inactive metadata. Existing IDs precede new IDs within a bucket. At capacity, atomic selection may displace stored metadata, with explicit omission and displacement counts; no recording or corpus admission is changed. The deterministic policy favors lexical ordering in partial rounds and does not measure dialect or independent-speaker balance. Five isolated exact-blob policy tests passed; integration and yield remain unverified [E-SPEECH-089]. Observations may become stale and require independent eligibility rechecks. A further extension reuses the validated approved-duration coverage snapshot at storage pressure: each title-derived region within a channel receives one base slot per cycle and up to three extras, computed as the ceiling of three times the measured fractional shortfall. All represented buckets receive a base opportunity before extras; missing or invalid feedback receives no bonus, and equal channel interleaving remains unchanged. A local record binds the last successful scan to its coverage status and snapshot digest. The policy is a bounded heuristic for candidate retention, not an estimate of speaker diversity or evidence of improved collection yield; rebalancing occurs only on successful scans exceeding capacity. Eight isolated exact-blob selector tests passed; full integration remains unverified [E-SPEECH-090]. Scheduling now also records a channel-bound proxy for historical discovery yield: distinct title-located video IDs absent from the retained channel inventory before capacity selection. A successful scan updates an exponentially smoothed score (one quarter weight on the newest count); failed attempts do not update it. Among due approved watches, the oldest watches overdue by at least 24 hours come first, then exploration with fewer than two observations or absent/stale history, then decreasing score. Existing rate limits remain unchanged. This proxy can count rediscovered evicted metadata and is neither verified audio yield nor independent speaker coverage; prioritization cannot guarantee a service deadline under saturation. Nine isolated exact-blob policy tests passed; integrated persistence and live collection remain unverified [E-SPEECH-091]. A further feedback mechanism enriches the existing bounded approved-corpus index with YouTube channel attribution using consistent stored origin and receipt-bound publication metadata. Only current counted approved clips contribute aggregate duration and clip counts by reviewed region, together with scoped quality-measurement duration and seconds at speech-quality score ≥ 0.8. Missing quality is kept distinct, and quality scores do not directly change scheduling. With at least three clips and 15 approved seconds, established due channels can receive a positive bonus of up to five estimated metadata leads, based on approved seconds weighted by one plus regional coverage shortfall and divided by 30. Overdue and exploration safeguards are unchanged. Complete, fresh, plan- and qualification-bound automatic snapshots are required; incomplete enrichment or invalid data falls back to metadata-only prioritization. Attribution consistency is not independent publisher authentication; the observed positive duration is not an acceptance rate, independent speaker count, or prospective yield. Nineteen isolated exact-blob synthetic tests passed, but the index and daemon integration and empirical outcomes remain unverified [E-SPEECH-092]. To distinguish observed acceptance from cumulative positive evidence, a host-local diagnostic now joins a bounded census of staged corpus decisions under one pinned qualification to verified committed analysis exposure on the same acquisition receipt, video, publisher and native frame clock. The denominator is nonoverlapping analysed core duration, excluding contextual overlap. Recorded final review acceptance is the fraction of approved among approved and rejected staged clips, with pending clips reported separately; current approved duration excludes inactive grants and requires current counted index evidence. Overlapping approved ranges on one receipt are unioned before calculating approved seconds per analysed hour. Incomplete census or uncertain exposure suppresses ratios, and missing current approval evidence suppresses the affected duration ratio. This selected-cohort diagnostic does not measure pre-staging dismissal rates, independent speakers, compute efficiency or unbiased future publisher performance, and does not steer scheduling. Six isolated synthetic tests passed; the full audit integration and empirical measurements remain unverified [E-SPEECH-093]. The diagnostic is now refreshed automatically by the existing idle collection controller when both inventories and complete corpus feedback are available, with a six-hour success cache and fifteen-minute failure retry. A plan-, inventory-, qualification- and approved-publisher-aggregate-bound snapshot can add at most two metadata-lead equivalents to established due-channel priority. Eligibility requires complete matched-cohort evidence, at least three distinct reviewed videos, ten final decisions and 600 analysed seconds, with no pending or unverified approved clips. The additional score is proportional to current approved duration divided by analysed duration plus 600 seconds, shrinking small observations toward zero; overdue and exploration classes remain unchanged. These thresholds and shrinkage are engineering choices, not statistical confidence bounds or demonstrated causal performance. Changed or stale feedback does not incur a penalty; the positive increment is withheld until valid refresh. Sixteen isolated exact-blob tests passed; controller integration and real collection efficiency remain unverified [E-SPEECH-094]. The automatic exposure audit now retains bounded, private per-block successful hash observations across passes. Committed receipt and manifest clocks are checked again, while unchanged file identity (device, inode, size, modification and change times) and matching SHA-256 observations younger than seven days permit advisory reuse. The existing 128 MiB hashing budget is preserved, and partial video verification can resume after a fifteen-minute retry without contributing incomplete exposure. File identity is a change detector, not a fresh cryptographic proof; full manual and admission/export verification remain independent. The staged corpus census retains its separate bound, and no throughput or runtime improvement has been measured. Five isolated exact-blob synthetic cache tests passed; integration remains unverified [E-SPEECH-095]. Automatic corpus efficiency accounting now also backfills compact decision and native-clock records in the existing private registry, with transactional invalidation on clip, grant, coverage-entry and policy changes and live expiry checks. The 500-record and 32 MiB metadata bounds apply per backfill pass rather than to the whole automatically measured cohort; aggregate reports are bounded to 100,000 compact records. Partial reports retry after fifteen minutes and cannot influence priority. No full audio or transcript is cached in the derived table, and the full manual audit and export checks remain independent. Eight isolated exact-blob SQLite tests passed; the corpus integration and real performance remain unverified [E-SPEECH-096]. To avoid treating repeated clips from one attributed alias as diverse target coverage, the approved index now aggregates distinct reviewed alias digests per existing lexical or provisional acoustic target, saturating at the smaller of three and the configured clip quota. Automatic regional YouTube discovery uses the larger of duration shortfall and half the mean fractional alias shortfall, preserving unmet duration demand and retaining bounded demand for linguistically concentrated cohorts. The counts-only feedback is checked against the same target inventory and clip evidence, and missing or invalid optional data falls back to duration-only priority. Acoustic probes remain provisional; reviewed alias counts are not verified independent speakers or representative pronunciation measurements. Five isolated synthetic tests passed; integration and actual diversity improvements remain unverified [E-SPEECH-097]. The same per-target alias gaps now inform radio discovery and individual review selection. Radio research demand is the maximum of its pending-adjusted clip shortfall and half the regional mean alias shortfall; pending hypotheses cannot satisfy approved alias quotas. A provisional worklist target hit receives a diminishing alias-review credit equal to its fractional gap divided by one plus prior shortlist hits for the same region, target and grant. This is a review opportunity, not a new alias observation. Context hints receive full weight for reviewed labels or capture-origin source kind, half weight for publisher/operator reports and zero for unsupported or conflicting evidence; provisional selection credit uses the same weights. Existing primary clip demand, regional rounds, source eligibility and exploration protections remain. Six isolated exact-blob alias tests and one radio ranking smoke test against the exact module passed; full integration and actual diversity improvements remain unverified [E-SPEECH-098]. Word-bound probes now additionally identify unresolved safe occurrences where greedy phone sequences are missing or match none of the configured variants. A matched variant does not supply evidence for its opposite; unresolved leads remain separate from target hits and alias quotas. The metadata-only scan reports per-target opportunity counts, radio ranking applies a bounded positive exploratory increment, and review selection awards diminishing credit for unresolved target words after actual-hit priorities. No new acoustic inference is performed. These heuristics aim to recover useful review opportunities from incomplete evidence, not to estimate the probability of particular pronunciations. Six isolated exact-blob synthetic tests passed; integration and actual collection effects remain unverified [E-SPEECH-099]. Existing word-scoped rise/fall probes now additionally identify partially observed pitch contours. The established complete-contour gate retains at least 12 high-confidence voiced frames, 80 ms edge tolerances, 50 ms continuity tolerance and a directional net change of at least three semitones. Partial evidence requires at least six ordered high-confidence voiced frames spanning 120 ms in an eligible word, but cannot satisfy the complete-contour gate; absent or disordered evidence is not promoted. Separate opportunity counts share the bounded radio bonus with pronunciation leads and receive diminishing review credit without filling target or alias quotas. These are exploratory net F0 observations, not verified intonation, stress or rhythm. Fifteen isolated helper tests passed; integration and live collection effects remain unverified [E-SPEECH-100]. Existing high-confidence native-clock word alignments and complete single-cluster activity observations now also provide aligned-span word rate, inter-word gap share and normalized adjacent-word duration variation. The bounded descriptor excludes leading/trailing padding, ambiguous activity and unsafe word scopes; no transcript, individual word timestamps or cluster identifiers are retained in its summary. Counts-only pilot timing histograms expose variation in the pending discovery inventory and diminishing region-local review credit favors less repeated timing bins after existing priorities. These are word-level timing proxies, not verified silence, syllable rhythm or stress measurements; they do not satisfy target quotas or change radio scheduling. Thirteen isolated exact-blob synthetic tests passed; integration and empirical effects remain unverified [E-SPEECH-101]. The existing approved coverage index now incrementally enriches counted entries with the same scoped provisional word timing descriptor, distinguishing unavailable observations from incomplete enrichment. Counts-only regional histograms with a common measured-clip denominator inform individual review credit and a small positive radio source increment when at least five approved and three pending clips respectively have measurable timing evidence. Review credit is inversely proportional to one plus the approved and previously shortlisted bin counts; the source increment is capped at five percent of remaining score headroom and favours observed bins that are relatively scarce in the approved inventory. Overall completeness and authorization gates and the existing demand, exploration and overdue priority classes remain unchanged. These are selected-cohort timing proxies and heuristic weights, not verified syllable rhythm or demonstrated future yield. Nineteen isolated exact-blob tests passed; full integration and empirical effects remain unverified [E-SPEECH-102]. StemLab's existing CTC comparison paths also permit a narrowly scoped vowel-token occupancy descriptor, using only safe aligned words with an exact greedy/uniquely-best compared sequence agreement, a single recognized vowel token, classified remaining tokens and valid native-clock intervals. Blank occupancy is excluded, and a clip needs at least three eligible words. The summary reports median emission-cell occupancy and its median share of the aligned word; counts-only regional histograms and diminishing review-bin credit encourage exploration without filling linguistic quotas. Both greedy and compared paths derive from the same model, and occupancy is not an independently verified vowel boundary or syllable stress measure. Twelve isolated exact-blob synthetic tests passed; full integration and empirical effects remain unverified [E-SPEECH-103]. A further exploratory descriptor combines the same scoped CTC occupancy with existing SwiftF0 pitch and backend level observations. It compares only repeated recognized vowel tokens within the same anonymous within-clip cluster, requiring at least three usable occurrences per group. Relative to group medians, occupancy of at least 1.25 times, F0 at least two semitones higher and level at least three dB higher define three independent pilot flags, reported as an eight-category co-occurrence histogram without identities or timestamps. Missing or sparse paired evidence remains unmeasured. These cues are not lexical stress labels or independently validated vowel duration; the descriptor does not influence scheduling, quotas or admission. Eighteen isolated exact-blob tests passed; integration and acoustic qualification remain outstanding [E-SPEECH-104]. The exploratory held-out evaluator now reuses the same cue masks and compares independently labelled perceived word prominence rather than lexical stress. Native reference word intervals are matched by fixed intersection-over-union of at least 0.8; uncertain labels, unaligned/missing predictions and unmatched measured predictions are counted explicitly. The primary fixed two-of-three rule and single-cue, any-cue and all-cue comparisons report both conditional and strict balanced accuracy; the latter treats abstentions as incorrect in class-specific denominators. Operator-attested reference independence, rights, exclusions and pinned source/observation bindings are required but are not independent proof of these claims. IViE offers a candidate British Isles multi-style annotated corpus, and the Lancaster/IBM and ProPOSEC descriptions motivate separating independent prosodic annotations from dictionary stress [@ivie2027; @ucrel-prosody2027; @proposec2010]. No audio or real reference labels have been imported. Twenty-seven isolated synthetic tests passed; no real model qualification or scheduling change follows [E-SPEECH-105]. A local IViE adapter now parses a strict single-field xwaves subset and retains hashes of the original annotation and audio assets. Following the IViE guide, orthographic points are word ends and P marks indicate rhythmically prominent syllables [@ivie-guide2001; @ivie-xwaves2019]. Independently reviewed native word starts and complete annotation coverage are therefore required; mapped word labels form a separate IViE rhythmic-word prominence task, not a lexical-stress or generic perceived-prominence reference. Hesitations and uncertain words remain uncertain. The importer records region/style inventory and declared source/speaker group counts and rejects overlapping original-audio slices and declared development overlap. It does not choose or balance real groups automatically. Thirty-three isolated synthetic tests passed, including an import-to-evaluation round trip. No actual archive, native sampling-rate compatibility, reference labels or empirical scores have been established [E-SPEECH-106]. The IViE preparation path now supports metadata-only stratified selection of complete transitive source/participant components, including both declared participants in paired speech. It greedily allocates a bounded clip budget to uncovered region/style strata and unmet quotas without reading annotations or evaluated predictions; nonselected groups are added to exclusions and residual shortfalls are explicit. The importer and evaluator preserve all declared participant groups and reject overlaps with exclusions. Oxford's revised searchable inventory exposes paired-speaker metadata, but does not establish annotated coverage for every original variety [@ivie2027; @ivie-search-inventory2027]. The declared groups are operator attestations, not verified identities, and this allocation is neither globally optimal nor representative sampling. Forty isolated synthetic tests passed; no real inventory selection or acoustic qualification has occurred [E-SPEECH-107]. A published phonetic study reports 16 kHz IViE recordings [@kavanagh2012-ivie-clock], motivating a narrowly scoped native 16–96 kHz evaluation compatibility change without upsampling or relaxing training-corpus admission. A bounded local preflight inventories file hashes, PCM headers, annotation clocks and region/style status counts before independent word-start review. The publisher's revised search returned 3,480 catalogue matches, not a validated labelled sample [@ivie-search-inventory2027]. Forty-four isolated synthetic tests passed; no actual corpus archive, reference dataset or acoustic qualification is established [E-SPEECH-108]. The catalogue adapter now derives stable declared participant and recording group keys from saved revised IViE result-table metadata and maps unambiguous local recording basenames to explicit operator-verified tier suffixes. It checks the published result denominator, reports missing and ambiguous assets separately, and emits bounded preflight inventories [@ivie-catalogue-mapping2027]. The keys support reproducible grouping, not anonymity or verified identities; resource batching is not a held-out split. Fifty-five isolated synthetic tests passed, including an HTML-to-native-WAV preflight fixture; real publisher HTML and acquired assets have not yet been tested [E-SPEECH-109]. A bounded acquisition adapter now follows individual published IViE search-result asset links under an explicit non-commercial-use attestation, preserving source URLs, native audio, file digests, declared participant groups and the publisher notice. Direct inspection confirmed a timed rhythmic prominence tier and a separate untimed transcript example; the latter is not an independent orthographic timing reference [@ivie-individual-search2027]. Acquired recordings remain pending independent timed orthography and review. Sixty-six isolated synthetic tests passed, with no live audio acquisition or acoustic qualification claimed [E-SPEECH-110]. Receipt-bound continuation now uses the frozen local catalogue, checks scope and artifact hashes, skips completed records and reuses verified assets of a partially completed record without re-requesting them. Seventy-one isolated tests passed; this is a synthetic reliability result, not verified live acquisition [E-SPEECH-111]. The operator subsequently reported a successful live acquisition of eight Belfast recordings from 1,102 eligible catalogue rows (3,480 total); all reported WAVs were native mono 16 kHz, totaling 120.849 seconds, with six below the current three-second evaluation minimum. This is acquisition evidence rather than independently audited acoustic or model performance [E-SPEECH-112]. A receipt-bound independent timing handoff stages original audio and optional untimed transcripts separately from prominence tiers and model outputs, preserving source bindings and explicit exclusion statuses privately. Independence remains an attestation, and no timing labels are generated. Seventy-seven isolated synthetic tests passed; review, returned reference preparation and evaluation remain outstanding [E-SPEECH-113]. A subsequent return validator checks packet and audio binding, complete task accounting and native-clock interval structure before accepting a content-addressed submission. Tests are authored but execution and reference conversion remain pending [E-SPEECH-114]. A separate development-only timing proposal runner reuses pinned local StemLab ASR, retaining native coordinates across disjoint ownership cores with overlapping context and excluding flagged, low-confidence and ambiguous word hypotheses. Proposal artifacts bind audio and model provenance and are explicitly ineligible as independent references; the blinded reviewer must not see them. They are not forced alignment or independently verified boundaries. Nine isolated helper checks passed; repository integration and real inference remain unexecuted [E-SPEECH-115]. A host-configured authenticated panel bridge subsequently exposes only pinned blinded task metadata, verified audio, bounded waveform and untimed transcript, and delegates returned annotations to the existing structural validator. This provides an interface boundary for independent timing review, not proof of reviewer independence or a completed visual editor. Eight isolated bridge checks with synthetic dependencies passed; integrated tests remain pending [E-SPEECH-116]. A dedicated visual timing workspace adds native-sample interval editing, audio hash verification, explicit task accounting and local packet-bound draft export and restoration, without automatic model timings or prominence labels. Six helper tests and five synthetic render interaction groups passed; deployment, independent review and reference conversion remain unverified [E-SPEECH-117]. A private post-review converter now joins accepted independently reviewed native-clock intervals to the pinned publisher prominence tier through the acquisition receipt, frozen catalogue and separate private binding. It rechecks original and reviewed audio, optional untimed transcript provenance and declared development exclusions; ambiguous label assignment fails closed. It retains incomplete, short and unusable recording counts and explicitly marks the absence of publisher orthographic corroboration. A complete-word and publisher-tier scope attestation is required, especially for paired speech; this is not an independently verified guarantee of negative-label completeness or speaker attribution. The result is a private pinned benchmark input, not a completed evaluation, corpus admission or training grant. Synthetic tests are authored but unexecuted [E-SPEECH-118]. The existing StemLab phone CTC path evidence also supports a restricted model-occupancy descriptor, not independent vowel timing. For at least three safely aligned words with one recognized vowel token and a unique best fully compared variant agreeing with the greedy sequence, the discovery scan summarizes median vowel-token emission occupancy and its share of the supplied word window, excluding blank gaps. Counts-only pilot histograms and diminishing region-local shortlist credit support review variety without changing target counts, radio selection or training admission. The selection is conditional on model agreement and does not establish syllable count, actual vowel duration or lexical stress. Ten isolated exact-blob synthetic tests passed; integration and empirical validity remain unverified [E-SPEECH-140]. Cumulative-retention and deep-ranking fixtures were added but not run locally [E-SPEECH-088]. The listing can shift between observations, so coverage is neither exhaustive nor an exact chronological traversal. Rotation regressions were added but not executed in the development environment [E-SPEECH-087]. No live audio or training permission is implied. Twelve new isolated catalogue cases
and 38 prior location/ranking regressions passed; real channel yield,
coverage bias and daemon integration remain unmeasured [E-SPEECH-086].

### Historical catalogue reconciliation

Parallel historical traversal work used the upstream playlist range and index interfaces [@yt-dlp-window2027]. The isolated parallel implementation reported 65 passing synthetic checks including 15 new tests and 950 distinct IDs from two overlapping full windows [E-SPEECH-087]; this was not a test of the later combined implementation. The reconciled path retains main's coverage-aware capacity, yield and provider cooldown policies, adds explicit absolute indices for deeper windows, interleaves watch/depth bands and records traversal resets and last successful requested windows. No new live yield or integrated validation is claimed.


### Cross-source pending speech inventory

A read-only local inventory combines the existing Common Voice spontaneous English, LibriVox publisher-original and OpenSLR SLR83 pending-cohort audits without changing their source contracts. Each cohort is pinned to the expected native acoustic-gate fingerprint and results-journal digest. Exact-source and prepared PCM SHA-256 collisions are counted across all audited records; every pending record participating in either collision is excluded from the distinct-pending subtotal, while held-acoustic records and the original denominators remain separately visible. The output contains aggregate counts and durations by source kind and a plan digest, not private source locators or recordings. This conservative screening is not evidence of distinct speakers, independence of evaluation splits, acoustic near-duplicate exclusion, regional identity or rights to train. The combined inventory has not yet been run on live cohorts [E-SPEECH-119].


### Acoustic screening of pending licensed speech

The exact cross-source inventory is supplemented by a bounded all-pairs recording-reuse screen using the existing StemLab time-frequency fingerprint protocol. The local command revalidates each source cohort and prepared WAV/PCM digest before comparison; exact-source and PCM collisions are classified as suspected reuse independently of the acoustic score. Non-exact pairs retain the existing suspected-reuse, no-match-detected and inconclusive distinction, including available match-window evidence in a private report. The maximum complete audit is 71 recordings (2,485 unordered pairs), including held-acoustic records. The screen declines oversized inventories instead of reporting partial comparisons as complete; disjoint batches do not demonstrate cross-batch independence. Record-level accounting assigns suspected reuse precedence over inconclusive results. No-match-detected does not establish recording or speaker independence, and no source decisions or training rights change. Eight synthetic tests passed using exact module and fixture copies with isolated dependency substitutes; live corpus and integrated StemLab execution remain unverified [E-SPEECH-120].

### Regional balancing of licensed pending intake

New Common Voice spontaneous-English pending plans now interleave deterministic regional-lead buckets, retaining a separate unassigned bucket. Whole-label matches use bundled regional profile names, identifiers, and a small explicit alias set; conflicting regional labels and broad British/English descriptions are not assigned to a specific region. Conflicting specific labels within eligible rows of a publisher pseudonymous group are kept unassigned. Selection consumes a regional slot only when a distinct train-only group and non-excluded source digest are accepted. Exact aliases also admit specific labels previously missed by the broad UK/English filter. The plan preserves the existing pending receipt schema and records the alias-map digest in its selection description. This is source-lead balancing, not verified accent coverage, and does not use pending seconds to reduce approved-corpus shortfalls. Six new synthetic cases authored; actual corpus distribution and integrated validation remain unmeasured. [E-SPEECH-121].

### Approved-coverage-driven licensed speech selection

New Common Voice pending-intake plans reuse the existing daemon-approved corpus feedback automatically when the host collection plan is configured. The shared snapshot validator checks freshness (seven days), current collection-plan and qualification bindings, complete indexed single-qualification coverage, and nonnegative approved regional duration. The licensed selector uses duration shortfalls only (not YouTube publisher or alias bonuses); the existing discovery target is one approved hour per region. Each nonempty regional bucket gets a base selection slot before bonus rounds. A measured relative shortfall g adds floor(3g) slots per cycle, for one to four slots in total. Unmeasured and unassigned buckets retain one slot; rejected records do not consume a slot. Missing, stale, incomplete or invalid feedback falls back to ordinary round-robin; the manifest selection description retains feedback status and snapshot digest when available. No pending material reduces approved deficits, no permissions change, and no daemon work is launched by this read-only planning step. Eight isolated exact-source selector tests passed; two new integration cases remain unexecuted. No live regional yield or diversity improvement is asserted [E-SPEECH-122].

### Scheduled licensed pending-speech preparation

A host-authorized local Common Voice schedule now shares the ordinary idle daemon worker with other scheduled collection and model work. An explicit private configuration binds the publisher metadata, speech-gate configuration and native model fingerprint, and bounds cadence, timeout and batch count. The worker persists a running reservation before starting a lease-protected subprocess; previous completed batches are re-audited against recorded manifest and result digests. Exact original-source hashes and publisher pseudonymous groups from those batches are excluded from new selection. Coverage-weighted planning is reused, without counting provisional speech as approved regional coverage. A successful batch retains pending/held receipts, while failure, cancellation or uncertain interruption blocks automatic replay. No remote acquisition, model download, training or corpus admission is enabled by the schedule. The current bound is 8 recordings per batch and 32 batches, and exclusions do not extend across independently managed schedules or detect acoustic duplicates. Synthetic regression fixtures were authored but not executed; no empirical yield or runtime claim is made [E-SPEECH-123].

### Cross-cohort exclusion evidence

Prior licensed speech cohorts can now be declared using a byte-pinned private inventory plan, reusing the existing source-specific audit dispatch. Only after a complete successful audit are exact original-source and prepared-PCM digests collected across sources; Common Voice publisher-group digests are excluded only within its fixed release namespace. Both pending and acoustic-held rows contribute exclusions. New manual plans can exclude prior sources and groups; configured schedules apply these exclusions before selection and reject exact decoded PCM collisions against the declared prior inventory and their own audited history after preparation. A collided or partial batch is retained and the schedule blocks instead of counting success. Prior input trees must remain separate from scheduler writers. The method covers explicitly inventoried cohorts, not unknown recordings or concurrent reservations; no claim of speaker independence, near-duplicate exclusion or training eligibility follows. Seven synthetic regression cases were authored but not executed; no empirical acquisition or duplicate-rate improvement has been established [E-SPEECH-124].

### Persistent historical collection exclusion index

A private workspace-wide append-only licensed collection index stores audited cohort result digests and normalized exact original-source, decoded-PCM and same-release Common Voice group digests. It does not store raw audio, transcripts, raw publisher identifiers or cohort paths. Identical evidence entries are idempotent. The manual Common Voice CLI and scheduled child use the same index automatically; planning excludes historical source and group hashes, and preparation holds a local index lease, checks the current exclusions again, and registers fully audited output. A decoded PCM collision is recorded as historical evidence but still blocks successful completion. Existing completed batches in an active schedule can be adopted after their original pinned history audit; older or externally prepared Common Voice, LibriVox and SLR83 cohorts can be explicitly imported using the existing byte-pinned inventory plan. Historical evidence remains exclusionary even when source files are moved or removed, and is not an assertion of present corpus coverage. The index is bounded to 256 cohorts (up to 16,384 records) and 8 MiB, with capacity checked before new preparation. No remote acquisition, training or corpus admission follows. Seven isolated exact-source index tests passed using substituted dependency imports; a new scheduler integration fixture was authored but not executed. Live acquisition and host-level behavior remain unmeasured [E-SPEECH-125].

### VCTK licensed read-speech intake

VCTK 0.92 is a distinct licensed read-speech source, not spontaneous conversation. The publisher repository and README identify 110 speakers with varied accents, approximately 400 read sentences per speaker, and CC BY 4.0; the documented delivered audio is 48 kHz/16 bit [@vctk2019; @vctk-readme2027]. The new local adapter requires the publisher's exact README checksum, pins local speaker metadata and source/transcript bytes, accepts only an explicitly selected mic2 FLAC with matched text and a verified native STREAMINFO clock, and balances broad publisher accent-label buckets (English, British, Scottish, Welsh and NorthernIrish). One recording per pseudonymous publisher group and a 3–10-second native window are selected per cohort. Local offline decoding and the existing StemLab speech gate prepare pending or acoustic-held receipts; decoded sample count is checked against the original clock. VCTK is integrated into the existing pending inventory and historical collection index; the group namespace is separate from Common Voice, whereas exact source and PCM collision checks span sources. No publisher label is a confirmed regional accent, no official train/evaluation split is invented, and no training or qualification is granted. The current development evidence is the publisher record and implementation with synthetic fixtures, not a downloaded corpus or measured regional distribution [E-SPEECH-126].

### Resumable licensed corpus provisioning

The VCTK 0.92 acquisition path now binds the three official Edinburgh DataShare bitstreams (archive, README and licence) to the publisher's MD5 values and records locally computed SHA-256 digests. Transfer is explicitly authorized, bounded by asset size and disk reserve, restricted to the identified publisher HTTPS endpoints, and resumable using a matching Content-Range response; partial data is retained on failure. Completed files are reused only after their checksum matches. The original archive is retained; extraction rejects unsafe names, duplicate/case-colliding paths, symlinks, special/encrypted members and excessive counts or sizes. It publishes only the adapter's supported metadata, text and mic2 audio subset after successful extraction and metadata validation, preserving the separate README and licence. The resulting corpus can be passed directly to the existing indexed pending intake CLI. Acquisition neither confirms accent nor creates training-eligible data. The official record, README and licence were rechecked [@vctk-readme2027; @vctk-acquisition2027]. Seventeen isolated synthetic tests passed; live transfer, archive compatibility and empirical corpus yield remain unmeasured [E-SPEECH-127].

### Unified licensed acquisition management

The host-local licensed acquisition manager exposes a common typed inventory and operation interface while preserving source-specific provenance and authorization boundaries. Its bundled catalogue distinguishes publisher-download support (VCTK), locally provisioned spontaneous speech (Common Voice), and existing-cohort audit support (LibriVox and OpenSLR SLR83). Offline status separates absent, partially acquired, uncertain extraction, receipt-present, local metadata-validated, audit-required and invalid evidence states. Explicit verification can rehash retained VCTK publisher assets or invoke the existing source-specific pending audit. A VCTK receipt and retained asset verification do not establish that every extracted audio file is unchanged; Common Voice metadata validation does not establish audio availability. Explicit acquisition dispatches to the pinned VCTK adapter without arbitrary URLs. Planning and preparation reuse the existing coordinated source CLIs, including shared historical exclusions, rather than bypassing their validation or index lock. No automatic network action, new corpus grant, training or model download follows. This increment is implementation and fixture evidence only; eight synthetic cases were authored but not executed [E-SPEECH-128].

### Scheduled publisher acquisition

The host-local acquisition manager now has an explicit daemon schedule binding the exact inventory bytes and a bounded ordered list of supported publisher-download source IDs. The existing idle worker persists a running reservation before invoking a lease-protected subprocess. The subprocess revalidates authorization and storage capacity, dispatches the existing acquisition adapter and records a completed publisher receipt digest only after the manager confirms the published receipt. The parent checks schedule and inventory bytes during execution, emits elapsed-time heartbeats, enforces a configured timeout and cancels and reaps its owned child on daemon shutdown. Previously completed entries are checked against their recorded receipt pins before advancing. Uncertain, failed or interrupted attempts block automatic replay; retained partial downloads can be inspected and resumed explicitly. No acquisition is authorized merely by catalogue membership. This increment schedules provisioning only; it does not automatically run VCTK preparation or train a model. The single-worker design serializes acquisition and other daemon work; responsiveness during large downloads remains an engineering limitation. Twelve synthetic regression cases were authored but not executed, and live acquisition, throughput and latency remain unmeasured [E-SPEECH-129].

### Dedicated publisher acquisition worker

Authorized publisher provisioning now runs in a dedicated, single acquisition thread and its own leased subprocess, independent of the ordinary daemon job/model worker. The acquisition stop event is signalled before daemon shutdown, the owned child is cancelled and reaped, and the acquisition thread is joined before releasing the daemon lease. The existing pinned schedule and running/blocked reservation semantics remain unchanged. The acquisition child uses licensed-acquisition-worker.lock rather than worker.lock; a surviving acquisition child cannot take the ordinary model/job lease or permit another acquisition child to overlap. Source directories selected for acquisition, schedule configuration and inventory must now be outside the ordinary daemon workspace, preventing races with workspace file operations. Download and extraction recheck remaining storage plus reserve periodically (approximately ten seconds during chunk processing); extraction also checks the reserve before publication. This is a protective check rather than a filesystem quota or an absolute resource reservation. Network, CPU and disk contention may still affect ordinary jobs, and no new model inference or preparation runs in this lane. This supersedes the single-worker limitation of the earlier scheduled acquisition implementation. Two isolated disk-pressure function tests passed; full daemon concurrency regression remains unexecuted and live latency or throughput is not measured [E-SPEECH-130].

### Acquisition-to-pending preparation handoff

The existing licensed speech preparation scheduler now supports VCTK cohorts linked to a completed publisher acquisition reservation. A source-specific configuration binds the exact acquisition configuration digest and source ID. Preparation waits until that source has a completed receipt in the acquisition scheduler's state; a blocked acquisition is reported as a deferred error rather than treated as a completed source. The first pending preparation reservation pins the acquisition configuration, inventory, receipt, README and speaker metadata digests; subsequent batches and restarted schedules require the same binding. The parent rechecks these bounded pins and the speech model configuration while the child is active, and both parent and child revalidate the binding before publishing successful completion. The ordinary model/job worker retains its existing lease and shared collection index; VCTK publisher-group exclusions use their separate namespace, and exact source and PCM exclusions span registered corpora. The VCTK-specific plan, prepare and audit adapters are reused, with 3–10-second duration bounds and immutable batch evidence. The legacy Common Voice configuration and its existing status remain supported. No model download, accent confirmation, human approval, synthesis training or corpus admission follows. Six synthetic regression cases were authored but not executed; end-to-end provisioning and preparation remain unmeasured [E-SPEECH-131].

### Multi-source pending preparation queue

The ordinary daemon worker now accepts an explicitly pinned multi-source licensed preparation queue. Up to eight independent Common Voice or acquisition-bound VCTK schedule configurations are listed with exact file digests and stable local IDs. Queue validation protects every schedule's input and output trees, including pending acquisition destinations and declared prior cohort evidence. The round-robin cursor is persisted before dispatch, and each schedule retains a separate reservation and completed-batch history keyed by the queue digest and local ID. A blocked, interrupted, completed or not-yet-ready schedule does not prevent another eligible schedule from advancing. Each queued child revalidates its queue identity and configuration before acquiring the shared collection-index transaction and preparing one batch, and the parent checks the queue digest during execution. Model work remains serial on the ordinary worker, with the separate publisher acquisition lane unaffected. No approval, new data rights or training authorization follows. Eight synthetic regression cases were authored but not executed; actual throughput, source fairness and collection yield remain unmeasured [E-SPEECH-132].

### OpenSLR 83 publisher provisioning

The OpenSLR 83 Midlands female archive now has a bounded publisher acquisition adapter using the exact HTTPS asset URLs listed by OpenSLR [@slr83-acquisition2027]. The adapter downloads the archive, publisher description, separate licence and combined index sequentially, retaining the original archive and computing local SHA-256 hashes. Because the consulted publisher listing does not expose a cryptographic checksum, the receipt explicitly records published_sha256 as null; interrupted or uncertain unsigned transfers are retained for inspection rather than automatically appended or replayed. Archive verification enforces bounded flat regular members, rejects unsafe paths, collisions, encryption and unsupported members, and checks ZIP CRC before retaining the exact embedded licence and archive index. Both licence documents are retained, with the published CC BY-SA 4.0 basis recorded. The receipt preserves the fields required by the existing Midlands pending-cohort auditor. The acquisition manager and dedicated scheduler support a distinct slr83-source adapter, with source-specific storage preflight, without changing the existing slr83 cohort-audit contract. This provisions source files only, not actual prepared speech, accent confirmation or training eligibility. Ten synthetic regression cases were authored but not executed, and the actual archive was not retrieved [E-SPEECH-133].

### OpenSLR indexed pending speech preparation

The OpenSLR 83 Midlands female acquisition can now be converted into bounded full-utterance pending cohorts. The planner cross-checks the archive-specific and master three-column indexes against retained source evidence, derives opaque publisher-group and script digests, verifies the 48 kHz mono 16-bit original WAV clock, selects complete 3–10-second utterances, and round-robins available publisher groups while avoiding repeated script identifiers, normalized script text and source hashes within a cohort. Publisher-group labels are provisional grouping evidence, not verified identity or accent. Preparation retains original WAV bytes and exact manifest, uses offline FFmpeg conversion and the existing pinned native StemLab speech gate, checks decoded sample count against the original clock, and writes pending/held receipts compatible with the publisher auditor. Newly provisioned archives require the stronger source-row and metadata audit; older audit receipts retain the legacy contract. The manager dispatches the planner and preparer and the CLI holds the shared collection-index lease, excludes historical source hashes, registers audited cohorts, and blocks cross-corpus exact PCM collisions. No training eligibility follows; the scope remains Midlands female, not all eleven archives. The corpus authors' paper (section 6, p. 6538) supports the index layout, filename components and source PCM format [@slr83-format2027]. Six isolated parser and native-clock checks passed; the five integrated synthetic cases were authored but not executed, and real collection yield remains unmeasured [E-SPEECH-134].

### Unattended OpenSLR pending preparation

The licensed preparation scheduler and multi-source queue now accept OpenSLR Midlands through the existing completed-acquisition handoff. The schedule binds acquisition configuration, inventory, receipt, archive and both index digests, and the worker rechecks bounded metadata pins during preparation. The existing publisher auditor requires each prepared OpenSLR cohort to be a direct child of its original archive directory; the scheduler therefore retains independent plan files in a separate output root and writes only deterministic pending-scheduled-CONFIG_SHA256-NNNN child cohorts beneath the acquired source. Cross-schedule validation protects other sources, plans, model configurations and output trees. Restart history checks both locations, re-audits each completed cohort and rejects unaccounted scheduled artifacts. Repeated publisher groups are allowed for OpenSLR, while exact source and PCM exclusions remain workspace-wide; held duration is derived from audited rows. The worker checks storage on both output and source volumes. The preparation remains pending only, uses the existing ordinary worker and does not authorize training. Five isolated scheduler-helper checks passed, while six integrated synthetic tests remain unexecuted; no empirical OpenSLR collection yield or latency was measured [E-SPEECH-135].

### Regional OpenSLR archive expansion

The OpenSLR 83 acquisition and preparation adapters now share a fixed catalogue of the eleven archive filenames listed by the publisher, with broad publisher dialect labels and expected utterance prefixes. An optional archive name in each slr83-source inventory entry selects the exact authorized archive; omitting it preserves the original Midlands female behavior. The acquisition receipt continues to bind locally computed SHA-256 digests, the selected original archive URL, CRC verification and retained licence/index documents, without claiming a publisher checksum. Preparation derives its source archive from the receipt, checks archive/master index agreement and the expected group prefix, and retains the existing distinct-script and whole-utterance selection policy. New non-Midlands plans have a regional policy identifier and explicit archive name; original Midlands plans and older Midlands audits retain their existing formats. The manager and scheduler validate the selected archive against authorization, use source-size-specific storage checks, and support up to sixteen sequential acquisition sources and sixteen preparation schedules. Non-Midlands budgets are two GiB compressed, four GiB expanded, and ten thousand members; Midlands limits are unchanged. Existing pending cohorts remain subject to the shared exact source/PCM collection index and human review. This is configured archive support, not proof of empirical coverage. The publisher listing provides the archive names and line counts; the corpus paper illustrates the expected identifier layout [@slr83-format2027; @slr83-regional2027]. Synthetic fixtures cover all archive choices but remain unexecuted, and original-archive compatibility and actual collection yield remain unmeasured [E-SPEECH-136].

### LibriVox regional source provisioning

The LibriVox regional source adapter introduces a fixed seed catalogue of ten publisher-linked chapter recordings from the two Celebration of Dialects and Accents projects. The publisher chapter labels provide unconfirmed leads for Irish English, Received Pronunciation, South-East London, Black Country, Southern English, Northern Ireland, Lancashire, Mid-Atlantic British (mixed) and Mid-England speech. Metadata-only discovery queries the two exact Internet Archive item identifiers using the documented metadata API, accepts only publisher-linked MP3s explicitly marked original with bounded size and MD5/SHA-1 fields, and excludes derivatives and unlisted files. Acquisition requires explicit local-rights acknowledgement, retains the exact metadata snapshots and discovery plan, downloads sequentially with a restricted HTTPS object-specific redirect policy, verifies both archive-published digests, and computes a local SHA-256. The manager introduces a separate librivox-source provisioning kind, preserving the existing librivox pending-cohort audit format; the dedicated acquisition worker applies its bounded storage preflight and existing persistent reservation and cancellation policy. No excerpt selection, acoustic screening, confirmed accent, corpus admission or training authorization follows from the acquisition receipt. The public publisher catalogues and archive metadata API documentation were inspected [@librivox-regional2027; @archive-metadata2027]. The original item metadata and audio were not retrieved in this development environment, so original-file eligibility and download compatibility remain unmeasured [E-SPEECH-137].

### Bounded LibriVox excerpt preparation

The LibriVox source provisioning adapter now supports bounded offline excerpt preparation. Planning selects distinct verified original chapters, preferring different publisher dialect leads, and excludes historical source hashes. The original chapter is preserved with the exact acquisition receipt, discovery manifest and metadata snapshots in a self-contained cohort. The preparer decodes at most the first 64 seconds to a 16 kHz mono PCM analysis prefix, tests complete eight-second windows beginning at 8, 24, 40 and 56 seconds when available, and uses an explicit zero-offset fallback only when a shorter chapter has at least eight seconds but no full preferred window. The pinned StemLab speech gate scores each candidate; selection ranks passing windows before non-passing windows, then by clean fraction and earliest start. One excerpt per original chapter is retained, marked pending when passing and held-acoustic otherwise. The audit checks original-file hashes, metadata and plan bindings, prefix identity, candidate sample slices and score receipts, deterministic ranking, selected PCM and timestamps. Offsets refer to the decoded chapter analysis clock, not independently established native MP3 sample timing. The audit does not independently re-decode the prefix or rerun inference. Publisher labels and acoustic scores do not confirm accent, speaker identity, transcript alignment or corpus eligibility. Registration uses the shared historical source/PCM index and preserves the legacy LibriVox cohort audit contract. Five isolated helper checks passed, including synthetic FFmpeg decoding; five repository regression cases remain unexecuted and actual speech yield is unmeasured [E-SPEECH-138].

### Unattended LibriVox excerpt preparation

The existing licensed speech preparation scheduler and multi-source queue now accept completed LibriVox source acquisitions through the same explicit acquisition configuration and source-ID binding used for VCTK and OpenSLR. A reservation pins the acquisition receipt, discovery manifest and both publisher metadata snapshots; the parent checks these bounded digests while a child executes. The serial worker uses the existing original-chapter exclusion and collection-index lease, checks a conservative storage budget for chapter copies and analysis prefixes, and stores the self-contained excerpt cohort beneath its ordinary batch directory. Restart audits bind the cohort's source-plan.json to the reserved plan and publisher metadata, without introducing a speaker-group identity claim. Held duration is computed from audited rows and each excerpt must account for exactly eight seconds. Source or PCM collisions, changed evidence and insufficient remaining distinct chapters block completion instead of silently repeating material. Neither publisher labels nor prepared excerpts confer training eligibility. Seven repository regression cases were authored but not executed; native inference and live acquisition remain unverified [E-SPEECH-139].

### Acquisition reporting contract and CI follow-up

Cross-platform CI subsequently confirmed the repaired manuscript integrity check and ran the full ordinary Python suite. The LibriVox scheduling fixtures and regional preparation fixtures passed on Linux; one OpenSLR acquisition regression failed because the initial acquisition result omitted its authorized archive identity even though the retained receipt and verification result contained it. The initial result now also carries the selected archive filename and explicit absence of a publisher checksum, and the regression checks agreement among acquisition, verification and reuse. This is a reporting-contract correction, not new evidence of a successful real publisher transfer. The corrected branch has not yet completed CI [E-SPEECH-141].

### LibriVox narrator catalogue leads

LibriVox regional discovery now also uses a bounded metadata-only catalogue page and eight publisher reader IDs linked from the voluntary accent register [@librivox-accent-register2027; @librivox-catalogue-api2027]. These leads cover West Country, South West England, Yorkshire, Northern England, South-East England/London, Scottish with Irish influence and Welsh English. Self-described accent evidence is not a confirmed accent or speaker identity; mixed and qualified labels are retained, and residence is not used as a dialect label. The parser requires English project/track metadata, a single matching catalogue reader, a publisher catalogue URL, an Internet Archive item reference and a safe MP3 filename, retaining at most one chapter per project-reader pair. It stores no reader display names or unrelated biographical text and does not accept the API listen URL as proof of original-file provenance. The report binds its requested page and response digest and can be generated offline from a supplied snapshot. Offset pagination is advisory, not a stable cursor or an exhaustive census. No audio is downloaded or eligible for training through this operation. Five synthetic regression cases were authored; the actual API response was unavailable in the development environment [E-SPEECH-142].

### Verified narrator catalogue acquisition

An additional LibriVox acquisition adapter now converts bounded narrator catalogue leads into an explicitly pinned original-file plan. It prioritizes distinct reader catalogue IDs within each bounded page, checks at most ten chapter leads and retains the exact private catalogue and Archive.org metadata snapshots. Only exact catalogue filenames marked original with bounded size and published MD5/SHA-1 evidence are eligible; missing and derivative files, duplicate digest pairs and out-of-budget files are omitted with counts. The acquisition command requires the exact plan digest and applicable local-rights acknowledgement, downloads only its authorized objects through the existing restricted HTTPS transport, verifies original bytes against published digests, computes SHA-256 and retains a separate acquisition receipt. A completed acquisition can be checked offline against the retained plan and source metadata; interrupted evidence is not automatically replayed. Metadata agreement and integrity checks do not independently establish voice identity, accent, copyright status or audio suitability. This adapter is separate from the fixed-seed scheduler and pending-preparation contract, which are unchanged. Five synthetic cases were authored but not executed locally. Cross-platform predecessor CI also revealed fixture newline conversion and ZIP filename normalization on Windows; byte-preserving fixtures and original-name equality checks now prevent platform-specific normalization from obscuring the intended integrity checks [E-SPEECH-143].

### Scheduled expanded LibriVox acquisition

The unified acquisition inventory now supports a dedicated librivox-reader-source entry carrying the exact SHA-256 of a previously verified catalogue acquisition plan. Inventory loading and local status replay the retained metadata evidence and reject any changed plan digest. A source containing only its expected catalogue, metadata and plan files is ready for provisioning; a source with no eligible originals or uncertain partial files is not scheduled. The dedicated acquisition worker applies the planned byte allowance and existing disk reserve, revalidates reader-plan evidence alongside configuration and inventory pins, and records the completed receipt using its ordinary reservation and restart contract. Explicit local-rights acknowledgement remains required. No new discovery authorization, automatic excerpt preparation or training admission follows from this integration; the fixed-seed LibriVox source and historical cohort formats are unchanged. Five synthetic integration cases were authored but not executed in the development environment [E-SPEECH-144].

### Expanded narrator excerpt preparation

Expanded LibriVox reader acquisitions now share the existing bounded StemLab excerpt preparation algorithm. The reader receipt separates metadata validation from checking every original, enabling a portable cohort containing the selected original chapters, the exact acquisition plan and receipt, catalogue snapshot and bounded archive metadata snapshots. The new reader-excerpt plan schema binds the original plan digest and retains chapter-level catalogue attribution and provisional accent labels. Selection prefers distinct reader catalogue IDs, with historical original SHA-256 exclusions and the same eight-second window ranking, held-acoustic accounting and PCM collision checks used for fixed-seed chapters. The unified manager dispatches plan and prepare; the ordinary daemon worker and multi-source queue accept acquisition-bound librivox-reader schedules, wait for completed receipts, pin the catalogue and all archive snapshots, and account for their larger retention budget. The existing portable LibriVox auditor and collection index retain their existing cohort kind. Reader IDs represent catalogue attribution rather than verified voices; no automatic accent confirmation, corpus admission or training authorization is introduced. Two additional synthetic integration cases were authored but not executed in the development environment [E-SPEECH-145].


### Bounded multi-page narrator catalogue discovery

The existing metadata-only discovery command now supports an explicit bounded scan of up to sixteen consecutive catalogue pages. Exact response bytes are retained separately with their offsets, request limits, SHA-256 digests and per-page counts of provisional reader leads. The scan reports distinct catalogue reader IDs and advisory continuation, rejects visible repeated project IDs or selected section IDs between pages, and preserves incomplete evidence without publishing a completed manifest. At the maximum page size this bounds inspection to 800 projects, 160,000 sections and 128 MiB of retained raw responses, rather than assuming the first page contains eligible leads. The unchanged single-page acquisition planner can consume a selected retained snapshot with its original request parameters. Offset pagination remains unstable, and neither completeness nor independently verified speaker coverage is established. No audio or training authorization follows. Four synthetic tests were authored [E-SPEECH-146].


### Cross-page provisional narrator diversity

An offline prioritisation command replays the exact retained catalogue pages and completed scan manifest, requiring its byte digest, canonical offsets and identical reconstructed summaries. It evaluates the actual single-page acquisition candidate sets at a fixed 1–10 candidate budget, including the existing filename exclusions. A greedy order prioritises the number of newly represented reader catalogue IDs, then the sum of inverse eligible-page frequencies of those new IDs, then minimises additional within-reader candidate pairs and breaks ties by ascending offset. The report binds the page snapshots and original request parameters without changing the acquisition schema. Empty candidate pages are omitted. This targets diversity of provisional catalogue attribution within one scan, not verified regional coverage or a guarantee of original-file availability, speaker independence or actual acquisition yield. No audio or training authorization follows. Four synthetic tests were authored [E-SPEECH-147].



### Historical narrator concentration and approved-duration feedback

The cross-page ranking now automatically uses the existing validated approved-duration feedback for configured workspaces. A conservative explicit mapping assigns only single-region catalogue leads to South West, Yorkshire and Wales; mixed and broad claims are not assigned. The primary objective remains newly represented catalogue IDs; the next criterion sums bounded regional weight bonuses across distinct candidate IDs before rarity and concentration tie-breaks. A private byte-pinned history manifest may identify up to 32 prior reader acquisitions, each bound to exact plan and receipt digests. The replayed receipt rows are deduplicated by recorded original SHA-256 and counted by catalogue ID, rejecting inconsistent attribution. These historical counts initialise the diversity objective while proposed counts are reported separately. Original audio is not reopened during this advisory step; recorded acquisition history is not an approved corpus audit, and neither acquisition nor proposed candidates reduce approved regional shortfalls. The existing privacy-preserving exact-source/PCM collection index is unchanged. Three additional synthetic tests were authored [E-SPEECH-148].


### Managed acquisition history in page prioritisation

The unified licensed acquisition manager now exposes an offline advisory page ranking operation that binds the exact inventory bytes and a completed scan digest. Registered narrator source plans and present receipts are validated with the existing local status and recorded-source checks; original file presence and sizes are checked, without reopening or rehashing audio. Valid completed receipts automatically supply the existing digest-deduplicated historical narrator counts. Unprovisioned or empty sources are reported separately, uncertain partial acquisitions block ranking, and other source types contribute no reader attribution. The output privately records the inventory digest and the history bindings and checks their pins again before publication. No directory discovery outside the inventory or mutation of acquisition, approval or scheduling state occurs. This is a bounded inventory view, not a proof of corpus completeness or independent voice identity. Two synthetic integration cases were authored using actual local receipt validation and a substituted publisher transport [E-SPEECH-149].


### Ranked metadata-only acquisition plan generation

The unified licensed acquisition manager can now produce ordinary per-page narrator acquisition plans from a freshly computed, inventory-bound ranking. A bounded batch attempts one to four ranked pages, each retaining the original candidate budget and request parameters. Registered catalogue response digests are excluded even for sources not yet provisioned. Existing archive metadata verification determines original-file eligibility; empty plans retain evidence but produce no registration proposal. A completed private batch records the inventory, scan, ranking and individual plan digests and proposed source entries, after rechecking input pins and generated plans. Failures retain incomplete evidence rather than publishing a completed batch or silently retrying. The operation requests metadata only and does not modify authorization, inventory or scheduling state. Identical catalogue-response exclusion is not cross-page audio deduplication. Three synthetic integration cases were authored with substituted publisher metadata [E-SPEECH-150].


### Verified registration and acquisition schedule handoff

A local registration operation consumes the exact inventory and reviewed ranked-plan batch digests, validates the retained ranking and reconstructs the selected page sequence, replays every generated plan and compares its summary. Only nonempty unprovisioned proposals are appended to a fresh validated inventory, with the original inventory and acquisition state unchanged. An explicit source-terms acknowledgement and a fresh eligible daemon state location permit generation of a standard schedule configuration containing only the new source IDs; the existing scheduler validates this configuration without activating it. A final registration manifest binds the input and output digests. Existing acquisition state blocks schedule generation rather than silently rotating an authorization or reservation. This is a configuration handoff, not actual acquisition, corpus admission or training. Three synthetic integration cases were authored [E-SPEECH-151].


### Completed acquisition schedule succession

An explicit offline handoff permits repeated acquisition batches while preserving terminal receipt evidence. The successor configuration must retain the previous inventory entries, exclude previously scheduled IDs and bind exact previous configuration, terminal-status and successor configuration digests. The daemon and acquisition-worker leases exclude active writers; only a fully validated completed predecessor may be rotated. Its exact terminal status bytes are archived by configuration digest before atomic replacement with a new waiting status. Repeated handoff after an interruption before replacement requires identical archived bytes and pins. Historical preparation resolves its original terminal status through the archive, whereas acquisition rejects archived configurations. The procedure neither launches the daemon nor changes authorization automatically. Three synthetic integration cases were authored [E-SPEECH-152].


### Live acquisition schedule succession

A no-clobber local successor request binds a completed predecessor configuration and terminal-status digest to an explicitly authorized successor configuration. The acquisition worker consumes the request only at a complete state under its worker lease and reuses the archive-before-replacement handoff. It changes its in-memory configuration after successful replacement. Restart resolution follows at most 32 pinned queued links from the original configuration, checking complete archived status evidence, before selecting the active configuration; interruption before replacement is retryable with identical evidence. Existing preparation retains its historical status binding. No acquisition authorization is inferred, and no external writer replaces active daemon state. Three synthetic integration cases were authored [E-SPEECH-153].


### Recurring metadata-only discovery scheduling

A separately configured metadata request policy now permits the completed acquisition worker to reserve bounded catalogue discovery attempts with persistent continuation offsets and attempt counts. An interruptible child retains a scan, freshly ranked metadata plan batch and result, under the acquisition worker lease and explicit deadline. Empty proposal batches can advance the cursor after a bounded interval; nonempty batches await explicit registration, authorization and completion of a successor containing the proposed sources. Uncertain reservations block replay, and catalogue exhaustion, attempt and inventory limits bound the policy. No new rights, original audio or training admission are inferred. Three synthetic integration cases were authored [E-SPEECH-154].


### Retained catalogue-page backlog

A bounded persistent backlog links a scan attempt and exact scan digest to the eligible page digests not yet attempted. Subsequent planning attempts replay the originating scan and re-rank the remaining page subset with current acquisition history and coverage, instead of issuing new catalogue requests. Already registered pages and attempted pages, including empty verified-original plans, are removed from the remaining work. Both child and parent validate the retained page scope and attempted ranked prefix before committing progress. Catalogue exhaustion does not terminate planning until retained pages drain, subject to the existing overall attempt budget; legacy statuses retain their cursor without retrospective reconstruction. Three synthetic integration cases were authored [E-SPEECH-155].


### Cross-page original-file duplicate screening

Managed ranked acquisition plans now retain an ordered, bounded exclusion set derived from hashes of publisher MD5, SHA-1 and original byte size. The set includes every registered reader plan's accepted originals, regardless of provisioning status, and accepted originals in earlier pages of the current batch. Matching tuples exclude prospective redundant transfers before authorization. The v2 plan format replays the same exclusions from retained metadata; registration reconstructs the exclusion history and rejects overlapping original keys, while v1 plan replay remains supported. Publisher tuple matching is an early metadata signal rather than independent audio-byte verification, and its scope is the managed reader inventory, not all source adapters or the entire corpus. Three synthetic integration cases were authored [E-SPEECH-156].


### Bounded candidate replacement

Managed acquisition planning now treats the requested chapter count as an accepted-original target and constructs a deterministic reader-balanced reserve of at most twice that count. Metadata is requested lazily for visited archive items and cached within the plan; inspection stops at the target or reserve exhaustion. Duplicate, missing, derivative and out-of-budget candidates can be replaced, while invalid metadata still fails closed. A replayable v3 plan binds its candidate budget, checked count, omissions, exclusion keys and exact visited archive metadata, without changing acquisition receipts or training authorization. Older v1 and v2 plans remain readable. Three synthetic cases were authored [E-SPEECH-157]; actual collection yield and ranking calibration remain unmeasured.


### Replay-derived metadata acceptance feedback

Managed prioritisation now derives per-reader accepted and checked counts from pinned registered acquisition plans, including unprovisioned plans. Actual checked prefixes, rather than unused reserve candidates, supply observations. Repeated reader/archive-item/filename observations are counted once with acceptance dominating context-dependent rejection. A symmetric Beta(2,2) smoothing prior makes an unseen narrator neutral at 1/2; the candidate-weighted mean acceptance estimate serves as a late deterministic tie-break after diversity, approved regional shortfall, scarcity and repetition. The private ranking records exact evidence bindings and rational estimates. This is provisional metadata acceptance feedback, not a calibrated prediction of acoustic quality or usable training yield. Registered-plan selection bias excludes unregistered rejected-only batches and limits generalisation. Three synthetic tests were authored [E-SPEECH-158].


### Completed discovery evidence feedback

The recurring worker now retains an ordered, bounded ledger of parent-committed batch digests and uses their replay-validated plan outcomes as additional metadata acceptance observations, including empty plans. It excludes partial reservations and does not infer history from arbitrary files; canonical plan and candidate-locator deduplication prevent double counting registered proposals. Prior statuses lacking a committed ledger do not retrospectively authorize historical evidence. The method reduces registered-plan selection bias for subsequent attempts but remains limited to actually checked candidates and metadata eligibility, rather than acoustic or training outcomes. Three integration cases were authored [E-SPEECH-159].


### Audited acoustic acceptance feedback

An explicitly pinned cohort manifest supplies up to 32 reader-attributed portable excerpt audits under a single model fingerprint. Each observation joins the audited speech gate decision to the pinned source plan by opaque ID and original SHA-256. Consistent repeated chapter observations count once and conflicts fail closed. The same Beta(2,2) smoothing provides a late acoustic acceptance tie-break ahead of metadata acceptance while retaining diversity and approved regional shortfall precedence. Missing evidence remains neutral. The method estimates screening acceptance for bounded prefixes, not human approval or calibrated training utility, and does not trigger new inference. Automatic daemon cohort-manifest assembly remains future work. Integration and ranking tests were authored [E-SPEECH-160].


### Automatic preparation-to-discovery acoustic feedback

The recurring discovery worker now assembles a private acoustic-history snapshot from the configured licensed preparation queue or single schedule, accepting only terminal completed reader schedules with matching configuration, reservation and committed cohort pins. The most recently completed schedule determines the model fingerprint; up to 32 newest cohorts of that fingerprint are retained, avoiding pooling incompatible models. The existing portable audit supplies gate outcomes, while the parent binds the manifest digest to the ranking before committing discovery progress. Missing completed evidence remains neutral; malformed committed evidence blocks progression. Unfinished jobs are not interpreted as rejection, and removed historical queue entries are not automatically recovered. The method does not execute new inference or establish human approval. A synthetic scheduled integration case was authored [E-SPEECH-161].


### Human usefulness as a separate collection-feedback stage

An exact private manifest binds explicit operator-attested usefulness judgments to audited passing reader excerpts via opaque ID, source and PCM hashes, cohort receipt and model fingerprint. Unreviewed and acoustically held excerpts do not enter the human-review denominator. Consistent repeated chapter decisions are deduplicated, conflicts rejected, and Beta(2,2) smoothed usefulness serves as a late tie-break ahead of acoustic and metadata acceptance, subordinate to diversity and approved regional deficits. Incompatible model populations are not pooled. Recurring discovery retains the pinned manifest snapshot. This is conditional usefulness feedback, not confirmed accent, corpus approval or training admission. Evidence hashes are operator attestations and a native review-journal bridge is not yet established. A synthetic integration extension was authored [E-SPEECH-162].


### Licensed excerpt review control panel

The existing authenticated Next.js control panel now exposes a dedicated licensed-excerpt usefulness queue backed by a host-pinned acoustic history. Opaque task identifiers bind the exact cohort evidence and PCM; playback re-audits the selected passing excerpt and verifies the WAV. Explicit operator-confirmed decisions are retained under an OS lease in a validated, atomically published private feedback manifest. Identical submissions are idempotent and conflicting ones are rejected. The discovery daemon can snapshot the shared store automatically without a fixed per-edit digest. The interface does not confer accent verification, corpus approval or training rights. Host history selection and model-version changes remain explicit. Synthetic backend and API cases were authored [E-SPEECH-163].


### Automatically populated licensed review queue

The panel now derives its bounded review history from the same host-authorized terminal-completed preparation selector used by recurring discovery. Each request owns a deterministic temporary snapshot; unchanged evidence preserves task and packet bindings, while changed completed history rejects stale operations. Saved decisions remain in the separate immutable-judgment store. An empty completed set produces an empty queue, and a pinned explicit history remains a host override. Different model fingerprints are not silently merged. Selection is limited to currently configured completed schedules, rather than all partial batches or historical queue entries. Synthetic integration and Node configuration regressions were authored [E-SPEECH-164].


### Incremental committed-batch review and feedback

The automatic review and acoustic-history selectors now consume a validated committed prefix of preparation batches even when their schedule is waiting, running or blocked. An uncommitted output directory is never evidence. The scheduler retains the last successful commit timestamp during later attempts, avoiding chronology changes solely due to starting or failing a batch; older in-progress receipts use an attempt-start proxy. Existing model isolation, source authorization and cohort limits remain. The preparation metadata budget also accounts for the existing expanded candidate reserve. Synthetic integration and timestamp cases were authored [E-SPEECH-165].


### Persistent historical cohort review

Parent-committed reader cohort bindings are now retained in a bounded append-only workspace index, independently of the active preparation configuration. The index binds source-plan and result digests, model fingerprint, preparation configuration and first observed commit chronology; preparation and feedback workers recover committed prefixes rather than infer evidence from directory listings. Historical review selects a bounded model-specific page, preserving existing decisions and excluding incompatible model populations. Automatic discovery uses the most recent model's bounded historical page. The index retains references, not audio copies, and refuses additions at capacity rather than silently evicting recordings. A status-to-index interruption is recoverable while the source schedule remains accessible; browser-based historical navigation and scalable review-store sharding remain future work. Synthetic integration and selection cases were authored [E-SPEECH-166].


### Historical review navigation and model-specific storage

The authenticated Next.js panel now exposes a bounded historical model catalogue and page selection, with unreviewed-only filtering. Audio and decision operations bind the selected model/page and exact history/task/PCM digests. Separate deterministic model-specific decision stores retain compatible legacy manifests and accommodate up to the 256-cohort historical index capacity. Discovery selects the store matching its acoustic model rather than pooling judgments across versions. The existing pinned history override, immutable judgments and audit contract remain. The increase in full-store validation work is unbenchmarked, and the historical index remains bounded. Synthetic integration and request-validation cases were authored [E-SPEECH-167].


### Incremental selected-cohort review validation

Review-store writes now perform a full audit of the selected cohort and build a transient chapter-keyed index over pinned historical manifests and journals. The shared observation validation enforces model separation, source and PCM identity, and duplicate/conflicting decision checks. The ranking path retains full audio audits rather than treating metadata consistency as proof of audio integrity. The method bounds expensive audio auditing for individual saves to one selected cohort, while metadata work remains linear in historical store size. The synthetic regression instruments publisher audit calls and distinguishes metadata integrity from audio corruption detection. No persistent trusted audit cache or benchmarked speedup is claimed [E-SPEECH-168].


### Exact-byte metadata validation and browser regressions

The review metadata validator now parses the same bounded bytes whose digest was verified, retaining duplicate-key rejection and final pin checks. Raw chapter-journal identity is resolved through the original-source hash rather than the normalized audited registry field. This corrects a representation mismatch in metadata-only indexing while keeping the full feedback audit intact. Browser CI exposed ambiguous accessibility alert selectors and a missing observation pin in an older synthetic fixture; these were corrected, and a licensed historical navigation regression was authored. Persistent sharding and performance measurement remain unimplemented in this increment [E-SPEECH-169].


### Persistent advisory catalogue projections

Historical queue summaries use small rebuildable per-cohort metadata shards keyed by exact cohort evidence bindings. Warm access validates current plan and journal digests, avoiding repeated decoding of large journals for advisory task counts. The canonical task, review-write and full acoustic-feedback checks do not trust these projections. Corrupt or unavailable metadata is reported separately from eligible counts; the archive bound remains unchanged. A reproducible synthetic cold/warm benchmark captures elapsed time, cache hit counts, metadata bytes and cache footprint, with exact projected-task parity and no audio inference. No benchmark measurement is yet reported. The browser regression suite improved to eight passes of nine, with a remaining restoration selector ambiguity addressed in the authored patch [E-SPEECH-170].


### Expanded history with independently bounded feedback audits

Historical cohort bindings and model-specific decision manifests now support 1,024 cohorts and 32-page navigation, while retaining the existing metadata byte budget. The automatic human-feedback snapshot selects a maximum of 256 cohorts by first-review insertion order without truncating the durable store; explicitly pinned larger feedback manifests fail the audit budget check. The acoustic snapshot and all full evidence checks remain unchanged. This sampling policy is a bounded operational compromise, not a claim of unbiased feedback. Linux CI now executes and archives synthetic cold/warm catalogue measurements at the old and expanded capacity; results were not yet available at implementation time. The remaining browser fixture ambiguity after editor restoration was also addressed [E-SPEECH-171].


### Coverage-aware feedback subset selection

The bounded human-feedback audit now selects cohorts using validated unique chapter identities, prioritising distinct catalogue region leads and readers followed by diminishing marginal coverage with approved-duration shortfall weights. Mixed and broad attribution remains unassigned to a specific region. The algorithm excludes the usefulness outcome from its scoring inputs and records deterministic selection indices and population/selected counts with exact input and output digests. Full selected-cohort audio audits remain mandatory; metadata validation of the larger population does not qualify audio. This is coverage-oriented selection, not probability sampling, so its estimates must not be presented as population acceptance rates. Synthetic tests exercise rare older regional leads, weighting, deduplication and a 1,024-cohort manifest [E-SPEECH-172].


### Exploratory narrator candidate discovery

A separate metadata-only exploration contract now inventories previously unregistered reader IDs from the exact retained LibriVox scan. Safe English single-reader sections are grouped by catalogue reader and distinct project, and a bounded deterministic shortlist retains provenance for subsequent attribution research. The existing eight-reader replay contract is unchanged; novel candidates remain unresearched and unlabelled. The recurring worker binds the report to its scan and verifies replay before committing progress. No new network requests or recordings are authorized. Project counts indicate catalogue opportunity, not speaker identity, dialect, verified originals or training suitability. Synthetic offline and integration cases were authored [E-SPEECH-173].


### Publisher-linked provisional regional attribution

The exploration stage now matches exact catalogue IDs against a versioned research registry derived from two LibriVox accent demonstration collections (catalogued 21 September 2009 and 4 December 2013). Five reader links and section labels were verified against publisher pages. Three specific UK regional leads are ranked using approved-duration shortfall weights, with broader labels retained unassigned. The report preserves registry, exploration and coverage bindings and is replay-checked before recurring discovery commits. Recording labels do not establish a speaker's general accent, original integrity or training suitability; no new IDs enter acquisition automatically. The voluntary LibriVox Wiki register provides contextual support for keeping residence distinct from accent. Bibliographic URLs and section provenance are retained in the publisher speech guide [E-SPEECH-174].


### Recording-bound demonstration acquisition

The v4 reader acquisition policy binds the five researched narrator leads to exact demonstration project, archive item and filename tuples, with matching sole-reader catalogue attribution. It reuses the existing fixed-seed recording locators rather than adding unverified narrator-wide labels. Original metadata and replay checks remain mandatory. Downstream review and feedback recognize only the exact researched recording bindings for the new IDs. The earlier v1–v3 replay contract is preserved. This adds narrator-specific provenance to previously identified recordings, not a new audio collection count. Automatic v4 targeting and cross-inventory deduplication remain outstanding. Publisher labels were rechecked against both accent demonstration projects; synthetic original-transfer and replay tests were authored [E-SPEECH-175].

A local-only v4 acquisition route can reuse an existing fixed-seed original when its exact receipt, publisher object and published checksums match the new plan. The independently copied bytes are verified against both published checksums and the original receipt SHA-256 before publication. Missing or conflicting originals fail closed rather than triggering a network download. Existing receipt schemas are preserved; this reduces redundant transfers, not retained disk bytes, and does not constitute a newly collected recording. Synthetic regression coverage was authored; no live savings were measured [E-SPEECH-176].

Recurring discovery additionally ranks exact recording-specific demonstration targets across retained catalogue pages. The advisory report separates exact publisher/reader/file matches from unrelated titles by the same narrator, flags already registered plans, ranks unregistered leads by specific regional coverage shortfall and records metadata-only fixed-seed receipt candidates. Parent-side replay binds the report to the scan, attribution and inventory. No additional catalogue queries or audio reads are required. A receipt match is a reuse lead rather than evidence of live audio integrity; the subsequent explicitly authorized plan and acquisition retain their independent verification requirements. The report does not automatically generate or register acquisition plans [E-SPEECH-177].

For fresh recurring scans, the local-first planner additionally constructs up to two replayable v4 demonstration proposals from complete unregistered pages covered by one common fixed-seed receipt. Retained archive metadata must match the pinned discovery digest, and all proposed originals must match the fixed receipt without duplicating registered reader or current legacy-plan original keys. Selection preserves ranked page priority and configured candidate and inventory bounds. The parent reconstructs and verifies the proposals independently. This is an offline metadata operation; pages without complete receipt coverage are deferred, and retained backlog runs do not regenerate proposals. These separate proposals do not yet enter the recurring registration batch or authorize acquisition [E-SPEECH-178].

The ordinary registration workflow now supports explicit selection of a pinned local demonstration proposal bundle alongside the legacy batch, including demonstration-only registrations. It revalidates v4 plans, fixed-source receipt and metadata bindings, and duplicate original keys before creating a fresh inventory. Local reader inventory entries retain the source directory and receipt digest, enabling the existing acquisition worker to reuse independently verified local audio bytes without network fallback. Schedule acknowledgement and predecessor handoff remain mandatory; registration alone does not activate a schedule. The recurring awaiting-review gate continues to track the legacy proposals, and selection of the local bundle remains an explicit operator decision [E-SPEECH-179].

The recurring discovery state now commits both legacy and local demonstration proposal digests and holds cursor progression until every proposed source has been registered with its exact bindings and acquired in a completed successor schedule. A demonstration-only batch therefore remains reviewable even at catalogue exhaustion. Historical local proposal artifacts are checked independently without pooling their metadata-only selection outcomes into legacy planning-yield estimates. Existing ledgers without local proposal pins retain their earlier semantics; no unpinned historical proposal is retrospectively adopted. Synthetic integration coverage was authored for the review gate, receipt mismatch and tampered artifact handling [E-SPEECH-180].

A separate v5 acquisition policy expands beyond the fixed demonstration recordings using four additional catalogue reader identities linked to explicit voluntary self-descriptions [@librivox-additional-register2027]. It retains conservative specific regional leads for South-East England and Wales, with mixed Northern English/Welsh and broad Southern English left unassigned. The registry is frozen and digest-bound, and the policy uses bounded original-only metadata backfill and exact replay without changing earlier plan schemas. These narrator-level leads do not establish the accent of any recording. The CLI supports explicit v5 planning and existing authorized acquisition; recurring v5 planning remains outstanding. No additional audio was acquired or evaluated in this research pass [E-SPEECH-181].

Fresh recurring discovery now uses a combined reader-ranking policy over the eight legacy and four additional voluntary narrator leads. The original scan manifest remains independently replayable; a distinct ranking schema and v6 plan schema preserve the combined registry digest and bounded metadata backfill semantics. Both expanded-only and mixed-reader pages can produce ordinary acquisition proposals within existing budgets. Registration verifies the combined candidate scope and original exclusions, and retained backlogs preserve their policy across restarts. Earlier plan formats and in-flight legacy scans retain their prior behavior. No accent confirmation, audio acquisition or training authorization follows from metadata ranking [E-SPEECH-182].

The combined ranking's v4 schema makes exact page coverage policy-aware: a previously registered narrower-policy plan does not exclude the page from v6 planning. Existing original digest exclusions remain in force, and a policy-specific source identifier distinguishes the new proposal from the historical plan for the same scan and offset. The ordinary registration and committed-history replay independently verify the selected policy and naming. Previously retained scans can be explicitly reranked without new catalogue requests, then replanned with bounded archive metadata requests. Fresh recurring discovery applies the same policy automatically; historical scan enumeration remains separate work. A registered v6 plan is still a bounded coverage claim, not proof that every eligible recording was collected [E-SPEECH-183].

The recurring scheduler now automatically identifies historical catalogue scans with additional voluntary-reader leads not previously attempted under the combined policy. Selection is constrained to the current configuration's committed batch ledger, pinned ranking and replayed catalogue bytes. Registered combined plans and committed combined attempts, including negative outcomes, exclude repeated exact-page attempts. Historical backlog reservations preserve the live offset independently of the retained scan's original continuation, including at catalogue exhaustion, and consume the existing attempt and page budgets. Existing authorization and review gates remain unchanged. This mechanism does not import untracked historical directories or revisit pages beyond the bounded candidate pool [E-SPEECH-184].

A separate community-attributed research registry tracks seven verified catalogue identities without modifying the frozen acquisition registries. Six leads derive from an informal volunteer-maintained regional directory and one from a work-specific performance review [@librivox-community-readers2027; @librivox-bindle-performance2027]. Exact retained English single-reader metadata is matched independently of the generic shortlist; observations include distinct projects, section counts and bounded examples, ranked by regional shortfall. The work-specific Cockney lead cannot transfer to unrelated readings by the same narrator. Recurring discovery publishes the digest-bound research report and the parent independently replays it. None of the leads establish confirmed accents, acquisition eligibility or training authorization [E-SPEECH-185].

Corpus research beyond LibriVox identified the IViE urban dialect catalogue as a candidate for research coverage of Liverpool, Newcastle and Belfast [@ivie-catalogue2027]. Its original results page reports 4,484 catalogue records; this does not establish independent usable audio, durations or synthesis consent. Because the corpus includes adolescent speakers and the original access notice restricts audio to academic research, a bounded local HTML audit emits aggregate variety, style and distinct catalogue speaker counts only. The audit pins the source bytes, checks the declared record count and rejects conflicting metadata; it does not expose recording links or participant identifiers or authorize acquisition or training. DECTE's application-gated Tyneside interview collection and National Museums NI's oral-history and dialect archives are additional research leads requiring separate access and permitted-use assessment [@decte-corpus2027; @nmni-sound2027]. No live corpus audit or audio acquisition was conducted [E-SPEECH-186].

The initial DECTE local importer preserves publisher-provided orthographic anchor intervals rather than inferring word or utterance times. The corpus documentation describes a 20-second alignment scheme adopted partly because conversational overlap complicates finer-grained annotation [@decte-alignment2027]. The implementation binds an individually provisioned TEI interview and operator-supplied corresponding recording by exact digests, verifies the documented orthographic representation and speaker references, retains closed intervals and marks mixed speakers and editorial interruptions. Unbounded transcript fragments receive no extrapolated times. WAV header duration provides a limited consistency check; MP3 duration and acoustic alignment remain unverified. Only self-contained XML is supported, without entity expansion. The output is private research evidence, not qualified isolated speech or synthesis-ready text; actual corpus files and permissions have not been obtained or qualified [E-SPEECH-187].

The DECTE interval-analysis adapter reuses the shared StemLab event, VAD-assisted ASR and anonymous diarization pathway on bounded native PCM16 WAV intervals. It replays the pinned TEI import, binds each acoustic observation to the unchanged source clock and keeps publisher text evidence separate from model word hypotheses and block-local anonymous clusters. Provisional word-bounded suggestions require 3–20 seconds, confidence of at least 0.65, a single detected cluster, and overlapping event scores of at least 0.65 for speech and at most 0.20 for music/singing; gaps of at least 250 ms split groups. These thresholds are engineering choices awaiting independent calibration. Native slice digests identify proposed regions without exporting audio or implying speaker isolation, verified alignment or training eligibility. Actual DECTE files, model inference and independent review remain outstanding [E-SPEECH-188].

DECTE native interval analysis now supports the shared DNSMOS quality context provider using the same pinned analysis input. Context-level estimates and insufficient-context status are retained without interpreting raw estimates as calibrated clip-local quality. A separate private review package replays the pinned publisher interval and acoustic proposal, retains the original native PCM16 slice and withholds machine/publisher transcript text from the listening package. Operator-attested independent word annotations must bind the package, use nonoverlapping original-frame coordinates and preserve a separate reference; replay then reports reference-normalized word error rate when words were annotated. The review decision remains provisional, and the receipt does not establish independently verified alignment, speaker identity, calibrated quality, consent, or held-out qualification. The workflow is not an automatic forced aligner [E-SPEECH-189].

The DECTE review workflow now has a host-configured authenticated local panel API for a single immutable native listening package. Each playback or waveform request reconstructs the pinned source proposal and verifies the retained PCM. The response exposes the original recording clock and bounded waveform, but withholds publisher and machine transcripts and model quality estimates during independent listening. Package-bound annotations are submitted through fixed operations, stored immutably and accepted on exact retries; the local receipt retains reference WER without exposing it through the submission response. The API does not implement reviewer role separation, a visual editor, multi-task scheduling or independent qualification. No deployment, actual review or interactive latency has been measured [E-SPEECH-190].

The independent DECTE panel now provides a visual native-clock listening workflow, with browser WAV digest verification, waveform seeking, original-frame word annotation and explicit independent-review confirmation. It retains the exact attempted annotation during ambiguous submission responses and accepts only a receipt matching its package, digest, decision and word count. Publisher/model transcript and quality estimates remain hidden until a separate later stage. An isolated synthetic component render exercised five interaction groups and produced a screenshot; this is not actual corpus review, deployment, held-out qualification or a full production build [E-SPEECH-191].

A discovery-state regression revealed that successful proposal acquisition could leave the displayed review state pending until the next metadata request deadline. The corrected transition records release immediately while preserving the cursor, committed ledger, existing deadline and any retained backlog; further network requests remain interval-gated. A frozen-clock synthetic regression covers catalogue exhaustion and continuation after completed review, with changed proposal evidence still blocking release. The CI diagnosis and validation limits are recorded in E-SPEECH-192.

The independent DECTE editor now retains host-local, package-bound incomplete draft revisions using compare-and-swap digests and a per-package OS-held lock for draft and submission operations. A complete independently attested annotation is persisted as an immutable submission intent before final review; reopening the authenticated workspace replays the source evidence and restores the draft, exact pending annotation or verified completed receipt. The client checks draft and annotation digests, preserves the blinded listening boundary and does not use browser storage. The workflow supports recovery only after host persistence, not unsaved browser edits or unauthorized access to the underlying corpus. The synthetic regression suite has been extended; no real independent review or production recovery performance has been measured [E-SPEECH-193].

The single-task blinded review workflow has been extended to a host-pinned queue of up to 256 separately configured recordings. Queue status is reconstructed from package-keyed draft, annotation and receipt files, while queue coverage ratios use publisher regional-lead provenance, interview IDs and publisher interval speaker-count bands. Priority favours interrupted submission recovery and saved drafts, then the least-reviewed groups. This metadata-only overview does not decode audio; opening an item performs the existing full source replay and media digest verification. The region field is not a verified accent label, and publisher speaker-count strata are not stable speaker identities. The queue is a fixed operator-provisioned manifest rather than an automatic corpus sampler [E-SPEECH-194].


### Post-listening quality and evidence review

The independent listening queue and the post-listening evidence workspace are separate trust stages. Before a committed human review receipt exists, the browser receives no ASR transcript or automated quality hypothesis. After completion, the quality workspace source-replays the pinned publisher TEI, native WAV, alignment manifest, analysis receipt, retained clip and annotation/review digests before revealing the model evidence. Human words and model words are compared using deterministic edit-distance alignment with native-clock timestamps; WER follows the existing token normalisation. This allows disagreements and timing differences to be inspected without treating ASR confidence as correctness.

The workspace presents native-channel RMS/peak, clipping and zero-frame fractions, exploratory spectral diagnostics, speech/music/singing scores, anonymous speaker-activity and overlap intervals, and optional P.835-style quality contexts with provider provenance. These remain distinct observations: spectral energy is not a bandwidth guarantee, event scores are not speech truth, block-local clusters are not participant identities, and uncalibrated P.835 outputs are not verified MOS. Overlap in the surrounding publisher interval is retained as context even where the selected initial listening proposal itself is a single-cluster interval.

A transparent follow-up heuristic prioritises uncertain human decisions, transcript disagreement, source-interval overlap, clipping, event-score cautions, ASR flags and missing perceptual estimates. It is a review-navigation aid, not a statistical confidence score, acceptance rule or training gate [E-SPEECH-195]. The current DECTE publisher alignment and review receipt explicitly withhold training eligibility and authorisation, while the analysis report is research-only and marks training_authorized=false; consequently, the TuneMoves handoff preview is blocked and no training export is produced. A future export requires separately verified source rights/permission, qualified alignment and speaker evidence, explicit corpus admission and a governed export contract. Actual synthesis training remains exclusively in TuneMoves.

Figure F-30 summarises the trust boundary between blind listening, post-listening analysis and a future separately authorised handoff:

~~~mermaid
flowchart LR
    A[Host-pinned review queue] --> B[Independent human listening]
    B --> C{Immutable review receipt?}
    C -- No --> B
    C -- Yes --> D[Replay and verify source evidence]
    D --> E[Human / StemLab word comparison]
    D --> F[Native acoustics and event scores]
    D --> G[Anonymous diarization and overlap]
    D --> H[Uncalibrated perceptual estimates]
    E --> I[Human follow-up prioritisation]
    F --> I
    G --> I
    H --> I
    I --> J[Contextual research evidence]
    J --> K{Separate rights and corpus admission?}
    K -- Not established --> L[No TuneMoves export]
    K -. Future authorised route .-> M[Governed TuneMoves handoff]
~~~

The current implementation stops at contextual research evidence. The dashed route is a future design boundary, not an implemented or authorised export.

## 9. Ethics, limitations and reproducibility

The [figure register](figures.md) records each graphic's stable ID, editable source, underlying measurements, plotting specification or schematic basis, evidence status and limitations. Planned empirical figures remain unpopulated until suitable recorded evidence exists. Figures and captions are maintained alongside the methods and results.

Public availability and research purpose do not eliminate recording, privacy, consent, training or redistribution obligations. Source and reviewer evidence must be checked for intended use; publication may require further review, minimised excerpts, permissions and institutional ethics consideration. No ethics approval, dataset release rights or participant consent is asserted by this draft. Risk of accent caricature, identity misuse, coverage gaps and biased filtering should be evaluated with regional contributors. Private identifiers, audio, transcripts and grant proofs are not published by default. Source metadata may itself be personal or sensitive and must be minimised for public reporting.

Engineering limitations include changing station pages, schedules versus actual airtime, dynamic content, overlapping speakers, varying source bandwidth, uncertain alias consistency and incomplete live validation. The existing local test environment has had DNS/checkout limitations. Confirm package compatibility and real capture/analysis qualification before empirical claims. The current repository is a reproducible source baseline, not proof that all functions have operated successfully in production.

Before submission, freeze repository revisions, benchmark manifests, environment records, data statements, experimental protocol and actual results; retain exclusions, failure cases and negative experiments. Publish permitted aggregate data and scripts, with a reasoned access statement for restricted corpora. Complete authorship, affiliations, funding, conflicts, ethics and data/code availability statements only when verified.

## 10. Conclusion

Gobshite's research hypothesis is that auditable conditioning, adaptive coverage and evidence-preserving selection can improve regional language modelling while keeping semantic fidelity and identity distinct from style. The current contribution is an evolving framework and initial engineering evidence, including a negative text-generation result. Future independent data collection and model evaluation are necessary to establish utility, generalisation and publication-ready conclusions.

## References

See [bibliographic register](references.md) for stable keys, bibliographic details, URLs and evidence scopes. Citation style will be converted to the target journal after selection. See [evidence register](evidence.md) for the distinction between reported measurements, inspected implementation, research leads and planned experiments.
