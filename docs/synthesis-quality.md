# Local perceptual quality evidence for synthesis

The reusable DNSMOS P.835 backend lives in StemLab, not Gobshite. Install a
released `danceflow-stemlab[speech-quality]` providing the
`stemlab.speech_quality` API (1.18.2 does not contain it). Use independently
pinned trusted non-personalized P.835 weights and ONNX Runtime version per
StemLab's speech quality guide. No implicit downloads or fallback backend.

```python
from gobshite.synthesis_quality import DNSMOSQuality
from gobshite.synthesis_acoustics import observe

quality = DNSMOSQuality(model_path, model_sha256=approved_digest,
                        runtime_version=approved_runtime, threads=2)
report = observe(block, scratch_root=scratch, events=events,
                 diarizer=diarizer, pitch=True, quality=quality)
```

The optional provider shares the existing mono 16 kHz analysis copy with
StemLab event, pitch and diarization providers; each array consumer receives
an independent array. The receipt binds the analysis WAV and native PCM hashes,
clocks, overlapping 9.01-second contexts, raw and fitted speech/background/
overall estimates and provider provenance. Short blocks return explicit
`insufficient-context`, not a fabricated passing value. If omitted, quality
is null. Keep the original native PCM for candidate extraction. P.835 scores
are not noise levels in dB, probabilities, evidence of effective native
bandwidth, proof of speaker separation, or verified human ratings. The fitted
scores retain the reference model's values without clipping; no quality gate
is enabled. Qualification on independent radio examples and separate short
utterance validation remain necessary before supplying selector `Quality`
rows. This adapter creates no approved corpus or synthesis grants.
