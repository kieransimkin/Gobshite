# Regional speech-synthesis collection design

## Objective

**Project boundary:** Gobshite owns collection, candidate qualification, human
review and corpus export. StemLab owns reusable audio analysis. SonicMoves
owns actual speech-synthesis model training, checkpoints and inference; neither
Gobshite nor StemLab should run synthesis training. See
[held-out candidate qualification and the SonicMoves handoff](synthesis-qualification.md).

Collect natural, diverse, properly permissioned regional speech for a general
multi-speaker, accent-conditioned synthesis model. Keep this corpus distinct
from recognition, accent classification, style transfer and the reference-only
vocal-flourish library. A source grant for capture, analysis, transcription or
text training does not imply permission for synthetic-voice training. Require
explicit synthesis/retention rights and appropriately documented speaker consent;
keep pseudonymous stable speaker IDs and never infer identity from voice similarity.
Do not use this pipeline for impersonating individual radio presenters.

## Research basis

- Emilia-Pipe (He et al., 2025), https://arxiv.org/abs/2501.15907 and
  https://github.com/open-mmlab/Amphion/blob/main/preprocessors/Emilia/README.md:
  separation, diarization, VAD, ASR and filtering of 3–30-second natural speech.
- VCTK 0.92 (Yamagishi et al., 2019), https://doi.org/10.7488/ds/2645:
  diverse accents, consistent recording setup and greedy contextual/phonetic
  coverage. Useful as an independent benchmark, subject to source terms.
- LibriTTS-R (Koizumi et al., 2023), https://arxiv.org/abs/2305.18802:
  restoration can improve synthesis audio; compare original and restored clips.
- HiFiTTS-2 (Langman et al., 2025), https://arxiv.org/abs/2506.04152:
  preserve bandwidth and detailed utterance metadata.
- DNSMOS P.835, https://arxiv.org/abs/2110.01763: separate speech, background
  and overall perceptual quality estimates; calibrate on radio recordings.
- TTSOps, https://arxiv.org/abs/2506.15614: evaluate-in-the-loop selection and
  restoration policies based on downstream synthesis performance.

These papers motivate the architecture; the numerical gates below are initial
engineering hypotheses, not validated published thresholds.

## Streaming design

1. Check source-specific synthesis/retention authorization before decoding for
   collection. Use a bounded volatile ring buffer, e.g. 90 seconds of native
   decoded PCM, never an indiscriminate permanent broadcast archive. Keep sample
   rate, bit depth, codec, channels, discontinuities and original sample clock.
2. Decode once at native sample rate. Existing Gobshite radio capture/monitor
   produces mono 16 kHz PCM; do not change that contract silently. Branch a
   native-quality stream for synthesis (prefer genuine >=24 kHz source sample
   rate, preserve 44.1/48 kHz if available), and derive a separate 16 kHz analysis
   copy for the existing StemLab speech/VAD/ASR and accent adapters. Do not
   upsample 16 kHz material and call it high bandwidth. Track exact rational
   mappings between analysis and source frames, including codec delays.
3. Use cheap VAD, silence/dropout, clipping, bandwidth, music and noise gates.
   Keep a rolling right context of roughly 1–2 seconds to see phrase endings.
   Evaluate overlapping analysis blocks; discard incomplete words at boundaries
   and deduplicate committed intervals by source/session and exact frame range.
   Reset all state on stream discontinuities. Cheap processing stays on CPU;
   expensive inference runs on the shared daemon worker with explicit resource
   limits and no implicit model downloads.
4. Apply qualified local speaker diarization and overlap detection. One speaker
   per ordinary utterance; no unverified identity assignment. Start with
   anonymous session-local clusters, later associate with a reviewed consented
   speaker ID. Reject overlapped voices and ambiguous speaker boundaries.
5. Use StemLab speech regions, word timings and pitch evidence; add a separate
   qualified local forced aligner (including dialect-aware phone inventory) and
   speech-quality/bandwidth/music detectors. Preserve actual observed phones,
   accent-specific variation and confidence; dictionary pronunciations are only
   coverage proxies and must be stored separately. Use the existing vocal
   flourish library for candidate sighs, laughter and interjections, keeping
   nonlexical events out of ordinary TTS text pairs unless explicitly annotated.
6. Build a boundary graph from safe speaker turns, word timings, pauses and
   linguistic/clause endings. Prefer 3–12-second complete phrases, allowing
   longer examples up to 20 seconds and separate 0.5–3-second specialist clips.
   Initial pause boundaries: >=250 ms, or >=100 ms plus qualified clause-end
   evidence. Keep up to 100 ms of pre-roll and 150 ms of post-roll, only inside
   confirmed quiet margins. Never concatenate isolated words across turns or
   use VAD-zeroed audio as a synthesis target. The prototype enumerates feasible
   intervals, then greedily selects nonoverlapping candidates; a future weighted
   interval/coverage solver can improve the global optimum.
7. Reject missing evidence. Proposed gates for high-quality lane: mean ASR
   confidence >=0.90, min word confidence >=0.65, independent alignment check,
   calibrated speech quality >=0.65, background cleanliness >=0.70, overlap and
   music risk <=0.05, clipped fraction <=0.001, estimated usable bandwidth
   >=8 kHz. Quality summaries must cover the full candidate and account for
   transient overlap and artifacts, not sparse point samples. The bandwidth
   floor is only a preliminary screen; prefer true wideband and calibrate by
   lane. Silence, RMS and pitch diagnostics should distinguish natural breaths
   and pauses from recording defects. These defaults must not be used as
   training eligibility without held-out detector qualification.
8. Score candidate value using acoustic quality, coverage novelty, duration
   fit and speaker balance. Extend with independently verified dialect, prosody,
   phonetic/lexical context, speaking style, source and environment diversity.
   Discount repeat phrases, fingerprints, syndicated broadcasts and near
   duplicate clips. Cap per speaker/show and reserve scarce dialect categories.
   Do not use accent classifier confidence as a quality multiplier: this would
   preferentially collect stereotypical or exaggerated accent examples.
9. Export exact source-frame slices losslessly, retaining original PCM or FLAC
   plus a manifest with source and slice SHA-256, source clock, speaker cluster,
   split, permission IDs, actual sample rate/bandwidth, detector versions,
   scores, ASR hypothesis, aligned transcript and annotations. Optional cleanup
   is a distinct derived artifact; never overwrite the original. Preserve
   natural prosody and compare restoration against original on listening tests.
10. Use an explicit pending synthesis-review queue. Human review checks exact
    transcript (including disfluencies), complete boundaries, clean voice,
    attribution, consent and split. Revalidate rights on export. Only approved
    records enter synthesis training. Hold out independent speakers, programmes
    and near-duplicate groups before selection; do not train on evaluation audio.

## Ranking and feedback

For each candidate, quality Q is calibrated speech and background quality;
novelty N is the mean of 1/(1+count) for unique observed phone n-grams of length
1–3. Unknown phone spans are not bridged into invented n-grams. The initial
selector uses 0.55 Q + 0.25 N + 0.10 duration-fit + 0.10 speaker-balance.
Diminishing returns update after each selected clip. This is a heuristic, not a
probability. Enforce total seconds, no overlapping source ranges and per-speaker
budgets. Keep separate persistent coverage counters for approved dialects,
consented speaker IDs, phonetic contexts, prosodic categories and lexical items.
Track effective hours, speakers, source diversity, coverage gains per retained
minute, rejection reasons, RTF, storage use, and human review backlog.

Qualify detector thresholds on reviewed representative clips, including accents
that recognition models handle poorly. Measure accepted-boundary precision,
contamination, transcript WER and phone alignment, rejection disparity by
reviewed dialect, speaker/source independence and real-time factor. Compare
training on random vs quality-only vs coverage-optimised subsets at equal hours.
Evaluate synthesis using blind native-speaker ratings of accent naturalness,
intelligibility, prosody and unwanted artifacts; ASR WER and independent accent
classification are secondary metrics. Keep untouched holdouts and tune weights
only on validation. Check for unintended memorisation of speaker identity.

## Implementation status

`gobshite.synthesis_selection` is a dependency-light, pure candidate selector
and ranking prototype, with synthetic unit tests. It consumes precomputed
frame/word/turn/quality evidence and outputs candidates only.
`gobshite.synthesis_audio` now provides bounded native-rate stream sampling,
context-overlapping PCM buffers, a separate 16 kHz StemLab analysis copy,
provisional word timing mapped to native frames and exact native PCM slices
from externally supplied qualified turn/quality evidence. See
[native audio implementation and limitations](synthesis-native-audio.md).
Continuous daemon integration, real detector qualification, independent
alignment, explicit synthesis rights and persistent corpus export remain
subsequent milestones. Existing 16 kHz radio capture and ASR are unchanged.
