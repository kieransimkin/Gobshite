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

## 9. Ethics, limitations and reproducibility

The [figure register](figures.md) records each graphic's stable ID, editable source, underlying measurements, plotting specification or schematic basis, evidence status and limitations. Planned empirical figures remain unpopulated until suitable recorded evidence exists. Figures and captions are maintained alongside the methods and results.

Public availability and research purpose do not eliminate recording, privacy, consent, training or redistribution obligations. Source and reviewer evidence must be checked for intended use; publication may require further review, minimised excerpts, permissions and institutional ethics consideration. No ethics approval, dataset release rights or participant consent is asserted by this draft. Risk of accent caricature, identity misuse, coverage gaps and biased filtering should be evaluated with regional contributors. Private identifiers, audio, transcripts and grant proofs are not published by default. Source metadata may itself be personal or sensitive and must be minimised for public reporting.

Engineering limitations include changing station pages, schedules versus actual airtime, dynamic content, overlapping speakers, varying source bandwidth, uncertain alias consistency and incomplete live validation. The existing local test environment has had DNS/checkout limitations. Confirm package compatibility and real capture/analysis qualification before empirical claims. The current repository is a reproducible source baseline, not proof that all functions have operated successfully in production.

Before submission, freeze repository revisions, benchmark manifests, environment records, data statements, experimental protocol and actual results; retain exclusions, failure cases and negative experiments. Publish permitted aggregate data and scripts, with a reasoned access statement for restricted corpora. Complete authorship, affiliations, funding, conflicts, ethics and data/code availability statements only when verified.

## 10. Conclusion

Gobshite's research hypothesis is that auditable conditioning, adaptive coverage and evidence-preserving selection can improve regional language modelling while keeping semantic fidelity and identity distinct from style. The current contribution is an evolving framework and initial engineering evidence, including a negative text-generation result. Future independent data collection and model evaluation are necessary to establish utility, generalisation and publication-ready conclusions.

## References

See [bibliographic register](references.md) for stable keys, bibliographic details, URLs and evidence scopes. Citation style will be converted to the target journal after selection. See [evidence register](evidence.md) for the distinction between reported measurements, inspected implementation, research leads and planned experiments.
