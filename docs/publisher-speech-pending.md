# Pinned publisher speech pending intake

Publisher-original LibriVox dialect recordings (speech-only Aesop readings) and
OpenSLR SLR83 Midlands female recordings can be registered as **pending only**
after a bounded source acquisition and actual native StemLab speech-event
screen. The local validator checks retained source bytes, publisher metadata
and acquisition records, prepared 16 kHz mono PCM, actual score receipts and
the pending/held result. It does not open any network connection or infer audio.
It does not qualify the detector, confirm regional accents, grant capture or
training rights, or activate a daemon job. A YouTube reference is separate
discovery provenance; no audio is downloaded from YouTube by this command.

For an existing private cohort, run:

```sh
uv run python -m gobshite.publisher_speech_pending librivox /absolute/private/cohort \
  --fingerprint EXACT_NATIVE_AST_SHA256 --registry /absolute/private/cohort/registry.json
uv run python -m gobshite.publisher_speech_pending slr83 /absolute/private/archive/pending-cohort-v1 \
  --combined-index /absolute/private/line_index_all.csv --fingerprint EXACT_NATIVE_AST_SHA256 \
  --registry /absolute/private/archive/pending-cohort-v1/registry.json
```

Omit `--registry` for read-only verification. Registry creation is exclusive,
never overwrites, stays inside the private cohort and retains pending/held
states; stdout is an aggregate only. The file names and source evidence
schemas are checked against the published source-specific contracts in the
module. A registry is local review evidence, not an approved synthesis
dataset. The validator checks existing receipts, not independent reproduction
of the decoder or classifier; preserve original authorizations and human
review requirements before any reuse. Sources:
[LibriVox public-domain policy](https://librivox.org/pages/public-domain/),
[LibriVox music rules](https://wiki.librivox.org/index.php/Music_&_Sound_Effects_Rules),
[OpenSLR 83](https://www.openslr.org/83/) (CC BY-SA 4.0, attribution/share-alike
requirements apply). Do not infer speaker identity or geographic origin from
a publisher label.
