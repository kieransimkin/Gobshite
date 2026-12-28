# StemLab phonetic evidence for synthesis collection

Gobshite delegates phoneme modelling and pronunciation comparison to the
released `stemlab.speech_phones` API. It does not ship another CTC engine.
After the supporting StemLab release, install its optional `speech-phones`
extra and separately provision the pinned local checkpoint as described in
StemLab's speech-phones guide. Current released StemLab 1.18.2 lacks this API.
Keep the existing ASR/acoustic extras as required by the other providers.

The optional `phones` argument to `synthesis_acoustics.observe` shares the
same mono 16 kHz analysis copy as speech-event, diarization, DNSMOS and pitch
providers. Pass `phone_words` with source-clock ordered nonoverlapping word
hypotheses, each containing `start`, `end`, `variants`. Use explicit reviewed
pronunciation alternatives; unknown variants remain empty. The input is
bounded to 30 seconds by StemLab. The existing ASR adapter is still a separate
pass; automatic derivation of word windows and an audited dialect lexicon are
future work. Do not pass whole 40-second context blocks to the phone backend.

```python
from gobshite.synthesis_phones import PhoneProvider
from gobshite.synthesis_acoustics import observe

phones = PhoneProvider(model_path, expected_fingerprint=pinned_fingerprint,
                       transformers_version=pinned_transformers,
                       torch_version=pinned_torch, device="cpu")
# block is a native permissioned Block; these word windows are already bound
# to its source clock. Examples are not a default pronunciation dictionary.
result = observe(block, scratch_root=scratch_root, phones=phones,
                 phone_words=reviewed_word_windows)
```

The receipt retains native PCM and analysis WAV hashes, provider provenance,
original word windows, independent greedy phone hypotheses and all forced
variant scores and native-clock occupancy intervals. Native word windows map
inward to full analysis samples; shared phone interval boundaries use the
same rounding rule on return. The original native PCM remains unchanged.
Missing models or invalid receipts fail closed rather than claiming alignment.
A best forced hypothesis is not a verified regional pronunciation. Neither
this adapter nor its output constructs qualified `Turn`/`Quality` records,
updates training coverage counters, assigns accent/speaker identity, or admits
training material. Human-reviewed acoustic labels and held-out qualification
must come first. The tests use synthetic CTC emissions and do not establish
real-world phonetic accuracy.
