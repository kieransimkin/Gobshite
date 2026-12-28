# Native speech synthesis acoustic observations

This host-local library is the first real measurement layer for the native
synthesis collector. It does not enable capture, train a voice, or turn an
unqualified detector result into a synthesis `Quality` or `Turn`. No new
remote API or autonomous job is introduced.

## Setup

Use the existing optional dependencies rather than adding another ASR or
pitch engine. Install the released StemLab radio and acoustic extras in the
project environment, and an operator-installed FFmpeg:

```sh
uv sync --extra radio --extra acoustic
```

The waveform measurements require NumPy. These optional runtimes stay outside
Gobshite's dependency-free core. The pure clock/validation tests still run
without NumPy; numeric DSP and FFmpeg tests skip when their prerequisites are
not installed. Models must already be present locally. Use the existing
radio-speech configuration and the exact fingerprint from
`gobshite.radio_speech.load_config`. Never use unpinned weights or silently
fallback from CUDA to CPU. The caller remains responsible for permission,
shared-worker serialization, resource limits and reviewed qualification.

## API and evidence

```python
from gobshite.synthesis_acoustics import StemLabEventProvider, observe

# block is a permissioned synthesis_audio.Block on its original native clock.
# scratch_root is an existing private host-local directory. The model fingerprint
# is the independently pinned digest, not a digest computed on trust at runtime.
events = StemLabEventProvider(event_config, device="cpu",
                              expected_fingerprint=pinned_fingerprint)
observations = observe(block, scratch_root=scratch_root, events=events, pitch=True)
```

`native_measurements` produces complete, nonoverlapping native-frame windows
(500 ms default). It measures per-channel RMS/peak dBFS, DC offset, exact PCM16
rail-hit fraction across frames, digital-zero fraction, stereo correlation,
99%-energy frequency, and energy fraction at or above 8 kHz when available.
A silent/DC-only spectrum has no frequency estimate. Opposite-phase stereo
signals remain visible rather than disappearing through mono downmix. The
spectrum uses Hann-tapered, DC-removed 40 ms frames and FFT, not an inferred
sample-rate label. A rail hit is a clipping indicator, not proof of distortion;
zero samples are not equivalent to perceptual silence; spectral energy is not
proof of useful speech bandwidth. Noise or music can contain high frequencies,
and naturally voiced speech may have limited high-frequency energy. Do not
substitute these diagnostics for a calibrated bandwidth, SNR or quality model.

`observe` optionally derives one separate mono 16 kHz analysis copy, checks
its format and duration against the exact native clock (one analysis-frame
rounding tolerance), and shares it between the event and pitch providers. The
native waveform stays untouched. It records native PCM and analysis-WAV hashes,
source/core intervals and provider provenance. Scratch WAVs and intermediate
pitch results are removed even on failure. The existing ASR adapter remains
separate for now; the next integration should share its analysis copy as well.

The resident `StemLabEventProvider` uses `radio_speech.SpeechGate` and the
released `stemlab.speech_events` protocol. It rechecks the configured model
fingerprint before and after inference. Each complete nonoverlapping event
window retains independent raw Speech/Music/Singing sigmoid scores on the
native clock. These are not mutually exclusive or calibrated probabilities of
candidate contamination. Do not interpret speech score as MOS, infer a lack of
speaker overlap from a single Speech score, or average away short music events.

Optional pitch evidence reuses `vocal_flourishes.local_pitch` and its SwiftF0
16 ms confidence/validity checks. Native-frame observations preserve confident
F0 and voiced loudness, with unknown F0 represented as null. Validate the
analysis-WAV hash and provider metadata; no inferred accent, emotion, individual
identity or verified linguistic stress labels are emitted. The pitch backend
may have nonzero timing/analysis uncertainty; this is a source-clock mapping,
not phoneme alignment. The native waveform metrics, event and pitch streams
have distinct time resolutions and must retain their original intervals.

## Remaining qualification and integration

The output is provisional `gobshite.synthesis-acoustic-evidence.v1` evidence.
All calibrated-quality, diarization, independent-alignment and training flags
are false. Unknown evidence is null or unavailable, never replaced with a
passing score. Independent music/overlap contamination, background and speech
quality, effective speech bandwidth, safe boundaries and dialect-aware forced
alignment still need qualification. Use held-out reviewed native recordings,
including mixed speech/music, overtalk, codec low-pass, telephony upsampling,
noise and compression artifacts. Measure false acceptance and rejection by
reviewed accent, contamination duration, timing residuals and real-time factor.
Only after such qualification should a source-bound adapter construct the
selector's `Turn` and `Quality` records. Keep speaker/source consent and
independence, human review and synthesis export as separate gates.

## Local checks

```sh
python -m pytest tests/test_synthesis_acoustics.py tests/test_synthesis_audio.py tests/test_synthesis_selection.py
```

Tests cover real synthetic-signal DSP (including low/high tones, clipping,
silence and opposite-phase stereo), exact shared interval boundaries at 44.1
kHz, incomplete/nonfinite model results, pinned event configuration, mapping
pitch with missing F0, source mismatch, private scratch cleanup and actual
FFmpeg conversion when installed. The model interfaces use synthetic fixtures;
these are not live AST/SwiftF0/ASR model qualifications. Existing live radio
capture and training remain unchanged.
