# Native-bandwidth speech-synthesis audio foundation

The new `gobshite.synthesis_audio` module is host-local library code. It does not
change the existing 16 kHz recognition recorder, start a daemon job, or enable
collection automatically. It accepts explicit operator-attested synthesis
collection and retention permission, separate from recording or transcription
permission; permission strings are not an independent verification of rights.
No speaker is assigned an identity or approved for voice synthesis.

## Data path and bounds

- `sample_native` reuses the existing documented-station and direct HTTPS
  stream checks and bounded `radio_capture.receive`. A single 10–90 second
  sample (at most 8 MiB compressed input) is decoded in a private owned
  temporary directory. The compressed file is removed after decoding, and
  the temporary decoded WAV is removed even on failure. There is no permanent
  broadcast archive. This is bounded spot sampling, not a continuous streaming
  decoder yet; callbacks run synchronously and no network access was tested.
- `decode_native` uses the same offline FFmpeg demuxer/protocol restrictions as
  the recognition recorder, but does not request `-ar` or `-ac`. It preserves
  decoded mono/stereo channels and 8–96 kHz sample rate, with PCM16 output.
  PCM16 is a deliberate representation choice, not bit-perfect preservation of
  higher bit-depth input or a claim that compressed radio audio is lossless.
  Encoded or resampled sources may still lack high-frequency content.
- `NativeBuffer` is a bounded, in-memory, frame-aligned PCM buffer with a
  90-second maximum capacity. Default windows have a 20-second disjoint core
  and up to two seconds of context on either side. Append contiguous chunks
  and drain `pop_ready()` until it returns `None`. Overflow and discontinuity
  fail closed; create a new session after a gap, reconnect or format change.
  A partial tail with no right context is not silently promoted. The sample
  reports its uncommitted tail frames. This clock is relative to decoded audio
  within the capture session, not an exact on-air clock.
- `analyse_block` writes native PCM to scratch, derives a separate mono 16 kHz
  copy with FFmpeg, checks its sample count against the exact rational source
  duration (one analysis-frame tolerance), and uses the existing local
  `stemlab_audio.analyse` and `timing_evidence` adapter. Word start/end seconds
  are mapped outward to integer native-frame boundaries; invalid timings are
  flagged, not silently clamped. Context and block-edge flags remain visible.
  This mapping is not proof of sample-accurate phonetic alignment or correction
  for codec priming or unqualified resampler delays. Model version, device,
  native PCM hash, analysis WAV hash and clocks are recorded; pinning the exact
  model snapshot for production qualification is still required. The ASR path
  does not claim diarization, phoneme alignment, speaker consent or training
  eligibility. Keep inference on an explicitly serialized local worker.
- `propose_native` maps externally supplied, independently qualified turn/word
  and exhaustive quality intervals from native coordinates into the existing
  selector, then back into the original clock. The high-bandwidth synthesis
  lane refuses sample rates below 24 kHz; it still requires the selector's
  independent measured bandwidth, speech, background, music, overlap and
  alignment gates. The complete candidate must belong to one core and avoid
  the outer 250 ms block edges. This conservative policy can lose utterances
  spanning cores; it does not trim them to make them fit. A later qualified
  overlap-aware interval scheduler may recover those utterances.
- `candidate_pcm` yields the unchanged interleaved PCM slice in memory, not
  a resampled or VAD-masked synthesis target. It is a slicing primitive, not
  an authorization check. The caller must retain the source/session and
  exact frame interval, detector/model provenance, consent and source rights,
  and perform separate human review and held-out exclusion before exporting.

The real detector and aligner implementations, shared-worker continuous
collection, synthesis-specific grants and durable corpus export are still
outstanding. Do not use this library to bulk persist unreviewed speech or
train individual voice replicas. It emits no training pairs.

## Validation

`python -m pytest tests/test_synthesis_audio.py tests/test_synthesis_selection.py`
checks bounded buffer context, exact stereo source slices, discontinuity and
overflow rejection, provisional 44.1 kHz native-clock word mapping, invalid
analysis duration, synthetic permissioned sampling and cleanup, and the
existing selector. When FFmpeg with an MP3 encoder is available, it also
exercises actual offline MP3 decoding at 44.1 kHz stereo and separate 16 kHz
mono conversion. Inference and stream reception use synthetic fixtures; these
checks do not qualify real ASR, diarization, phonetic or audio-quality models.
