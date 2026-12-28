# Anonymous speaker-activity and overlap evidence

Gobshite's native synthesis collector can now request optional local diarization
alongside the existing StemLab speech-event and pitch observations. The shared
StemLab speech-diarization API owns the sherpa-onnx offline
segmentation and embedding/clustering backend and clock partitioning. Gobshite
only binds its output to the native source receipt.
It is a candidate backend, not a qualified radio detector or a speaker identity
system. No enrolled voice, persistent embedding or cross-recording match is
retained; cluster names are valid only within the exact analyzed block.

## Host setup

Keep this dependency outside the core runtime. StemLab 1.18.2 does not contain
this API. Once a new official release is verified, update Gobshite's dependency
floor and opt-in extra to consume `danceflow-stemlab[speech-diarization]` along
with the existing `radio` and `acoustic` extras. Do not use an unreleased
checkout as a deployment dependency. The runtime version must be pinned in the adapter configuration. Supply trusted,
separately obtained single-file ONNX models (no external tensor sidecars): a
compatible pyannote segmentation model and a compatible 16 kHz speaker
embedding model. Verify their licences and suitability for the intended use.
Use an independently recorded SHA-256 for each file. The library neither
fetches models nor enables a remote API, radio capture or training. The
operator must serialize all expensive model work on the existing job worker.

```python
from gobshite.synthesis_diarization import SherpaDiarizer
from gobshite.synthesis_acoustics import observe

# Explicit, previously authorized local models. Use real paths and digests.
diarizer = SherpaDiarizer(
    segmentation_path, embedding_path,
    segmentation_sha256=pinned_segmentation_digest,
    embedding_sha256=pinned_embedding_digest,
    runtime_version="1.13.6", threads=2, cluster_threshold=0.5,
)
report = observe(block, scratch_root=private_scratch, events=events,
                 pitch=True, diarizer=diarizer)
```

`observe` uses the existing separate mono 16 kHz analysis copy; neither this
copy nor the predicted intervals replace the original high-bandwidth PCM.
Event and diarization providers receive independent arrays from the same
analysis WAV. The resident backend uses explicit CPU inference, bounded
thread count and automatic speaker-count clustering. Duration-on/off filters
are set to zero rather than deliberately smoothing over short activity/gaps.
The model files are hashed before and after loading and inference; exact
runtime version and configuration are recorded. This does not certify the
backend or its model outputs. Keep trusted model files immutable while running.

## Evidence and interpretation

The adapter validates finite, bounded model timestamps and integer cluster
numbers. It maps time intervals outward to the original decoded sample clock,
then constructs a full disjoint partition of the block. Each interval reports
zero, one or multiple active anonymous clusters. Overlapping segments of the
same cluster do not inflate the number of speakers. Distinct clusters in the
same interval give `overlap-detected`; gaps are `no-activity-detected`, NOT
verified silence. Outward rounding is conservative near shared boundaries.
Invalid/out-of-range intervals fail rather than being clamped or dropped.

The report binds the original PCM hash, source clock, analysis WAV hash,
analysis frame count and model provenance. `activity_frames` provides exact
partition counts, not calibrated probabilities. The `diarization_verified`,
`speaker_identity_verified` and `training_eligible` flags remain false.
Cluster numbers must not be used as stable speaker IDs for consent, corpus
splitting or cross-block diversity. An absence of detected overlap is not
proof that an utterance contains only one speaker. No direct conversion into
selector `Turn` or `Quality` is provided until qualification and independent
phonetic alignment are available.

## Qualification plan

Use reviewed, permissioned representative blocks with reference speaker
activity (anonymous labels) and overlap intervals. Stratify by studio/phone
quality, number of speakers, background music, crosstalk, accents and short
interjections. Evaluate missed/false overlap duration, overlap precision/recall,
speaker-count errors, diarization error rate with overlap included, and boundary
error; record real-time factor and memory use on Jayne and Dragon. Keep tuning
and test speakers/sources independent. Compare raw native audio with the mono
analysis path to detect stereo downmix losses. Use the results to choose
clustering thresholds and conservative boundary margins. Do not use raw model
scores or this prototype as an approval decision. Speaker attribution and
synthesis rights still require separate human review.

The tests exercise mocked local model interfaces, exact 44.1 kHz clock mapping,
coverage/overlap accounting, unknown gaps, invalid evidence, pinned file hashes,
input isolation between providers, and cleanup on failure. The existing acoustic
and native-audio tests also exercise real DSP and FFmpeg conversion. The actual
sherpa-onnx model runtime and radio accuracy have not been tested here.

## References

- sherpa-onnx offline Python example:
  https://github.com/k2-fsa/sherpa-onnx/blob/master/python-api-examples/offline-speaker-diarization.py
- Supported model families and setup:
  https://k2-fsa.github.io/sherpa/onnx/speaker-diarization/models.html
- Candidate runtime release files:
  https://pypi.org/project/sherpa-onnx/1.13.6/

These links describe the interface and candidate models, not a qualification of
Gobshite's wrapper or the referenced release on the user's hardware.
