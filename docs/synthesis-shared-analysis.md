# Shared speech-analysis pass

The host-local `synthesis_acoustics.observe` supports an optional `PinnedASR`
provider alongside the existing StemLab event, pitch, speaker-activity,
perceptual-quality and phone providers. It creates one mono 16 kHz analysis WAV
per block. ASR calls the existing StemLab adapter on that exact WAV; the legacy
`analyse_block` API still works separately. The synthesis target remains the
native waveform. The ASR snapshot is explicitly pinned and checked before and
after inference, with stderr progress. No model downloads, remote services,
automatic collection activation or new training admission are introduced.

```python
from gobshite.synthesis_shared import PinnedASR
from gobshite.synthesis_acoustics import observe

# Independently pin the digest returned by synthesis_shared.snapshot(model_path)
# during setup; do not calculate a fresh pin on trust for every production run.
asr = PinnedASR(model_path, device="cpu", expected_fingerprint=pinned_asr_digest)
result = observe(block, scratch_root=private_scratch, asr=asr,
                 phones=local_phone_provider,
                 lexicon="examples/regional-phone-lexicon.json")
```

Other providers are optional keyword arguments, unchanged. The new APIs in
StemLab still require a supporting official release. The ASR runtime is not
made resident by this change; model hashing may be costly. Keep all inference
on the serialized worker. Phone analysis is bounded to blocks of at most 30
seconds. The default 20-second core plus context fits this limit. Explicit
`phone_words` remains supported; do not supply it together with `lexicon`.

The automatic handoff uses source-bound ASR hypotheses, preserves the original
native-frame intervals, excludes block-edge, context-only and low-confidence
words, and refuses a flagged or overlapping word clock. It never derives
invented timings. Unknown words have no forced alternatives, but can retain
an unconstrained phone observation. The receipt records the lexicon SHA-256,
counts and request status. It does not make ASR timestamps independently
verified. No acoustic evidence is silently converted to `Turn` or `Quality`.

## Initial regional hypothesis lexicon

`examples/regional-phone-lexicon.json` is an illustrative, small five-word
seed inventory. Its citations support broad vowel variation in TRAP–BATH and
FOOT–STRUT, not the correctness of every full IPA sequence for an individual.
The full IPA strings are engineering hypotheses for comparison, not a copied
pronunciation dictionary or a labelled dialect corpus. The `a` versus `æ`
alternative is also a broad transcription choice, not a categorical region
label. Some phone vocabularies encode length/affricates differently; unsupported
variants remain unsupported rather than silently remapped. Extend with reviewed
local pronunciations and exact source attribution. All variants compete on
acoustic evidence, without using the presumed location to choose a winner.

Independent held-out listening and native-speaker evaluation remain required
before any pronunciation contributes to approved coverage. No speaker/accent
identity is inferred from individual words. The new tests cover synthetic
model calls, shared hashes, unknown and ambiguous word handling, pin checks
and scratch cleanup, not real model qualification.
