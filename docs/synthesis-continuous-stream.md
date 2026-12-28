# Continuous native-bandwidth synthesis reception

Gobshite owns permissioned corpus collection; StemLab owns reusable analysis;
SonicMoves owns speech-synthesis training. This host-local **library entry
point** adds bounded continuous reception, not a daemon schedule, autonomous
review, or model-training process. Existing 16 kHz radio capture is unchanged.

## Setup and source permission

Install the explicit streaming extra in an isolated project environment:

```sh
uv sync --extra synthesis-stream
```

For shared speech analysis also install the relevant radio and acoustic extras
and provision the pinned model checkpoints and a released StemLab with the
required APIs. The decoder is PyAV, not a new acoustic inference engine. Its
API references are https://pyav.basswood.io/docs/15.0/api/_globals.html and
https://pyav.basswood.io/docs/develop/api/audio.html. The optional dependency
is not imported until a permitted collector is invoked.

Keep a private host-owned JSON grant outside the repository. It authorises
only temporary collection for one exact documented source, direct stream,
programme label (or null) and UTC window. The two evidence digests reference
actual privately retained collection and retention permission documentation.
A public station stream alone does not grant permission. This is an
operator-attested scope record, not a legal or speaker-consent verifier.

```json
{
  "schema": "gobshite.synthesis-stream-permission.v1",
  "source_id": "<catalogue ID>",
  "stream_reference": "https://example.invalid/direct-stream",
  "programme": "<explicit authorised programme or null>",
  "valid_from_utc": "<authorised start ISO8601 UTC>",
  "expires_utc": "<authorised expiry ISO8601 UTC>",
  "collection_evidence_sha256": "<actual SHA-256>",
  "retention_evidence_sha256": "<actual SHA-256>",
  "revoked": false
}
```

Use the exact JSON null value if programme is unspecified and explicitly
permitted. Review and independently pin `synthesis_qualification.digest` of
this grant; do not recompute a new trusted pin during each run. Replace the
file atomically with a revoked grant to stop further authorised reads. A
changed grant, expiry, or missing file stops reception; no automatic renewal.

```python
from gobshite.synthesis_stream import read_permission, stream_native
from threading import Event

stop = Event()
# A trusted host callback accepts only the exact current native block. Analyse
# it using the existing synthesis_acoustics.observe and discard unless the
# existing independent review, qualification and exact speaker grant permit
# Corpus.stage. Never archive every raw block. The callback owns any approved
# persistence and must revalidate rights before writing.
result = stream_native(
    source_id, direct_stream_url, programme=authorised_programme,
    permission_provider=lambda: read_permission(private_grant_path),
    permission_sha256=independently_pinned_grant_digest,
    on_block=local_analysis_and_review_callback,
    max_seconds=900, max_connections=3, max_blocks=100,
    max_bytes=256*1024**2, stop=stop,
)
```

`on_block(block, receipt, context)` runs synchronously with no queue or
background worker. This keeps memory bounded and serializes downstream model
work, but slow callbacks backpressure the receiver; a production scheduler
must qualify real-time throughput, detect stalls, and manage reconnects. A
callback failure propagates instead of being misclassified as a network error.
Do not retain raw audio in callbacks or logs. The run is bounded (maximum
one hour, 20 connections, 500 complete windows, 1 GiB compressed input), with
capped reconnect backoff and cancellation checks. The existing pinned HTTPS
connection has a 10-second socket timeout; the run deadline is cooperative,
not a hard interrupt of DNS, a blocked native decoder, or arbitrary callback.

## Native clock and context

Reuse the existing public-only pinned HTTPS direct stream opener (no
redirects, playlists, credential URLs or ICY interleaved metadata). The
compressed bytes pass directly through a bounded file-like reader; no raw
broadcast WAV or compressed archive is written. PyAV is restricted to a
single MP3/AAC/Ogg audio stream and external IO is refused. Each decoded
frame supplies its own sample rate, channel layout, sample count and PTS when
available. Only the decoded sample representation is converted to interleaved
PCM16; no target sample rate or channel count is imposed. Mono and stereo at
8–96 kHz are supported; unknown layouts and malformed frames fail explicitly.
Conversion must preserve frame count. Incompatible source formats are not
silently converted or joined.

The native ring buffer retains at most 90 seconds, with default 20-second
disjoint cores and two seconds of surrounding context. On a new connection,
format change, timestamp availability change or PTS jump exceeding two native
frames, discard the unfinished core, allocate a new anonymous decoded clock,
and never join it to the previous epoch. If PTS is unavailable, the receiver
can establish only contiguity of returned decoded frames, not prove absence of
source/network gaps. Compressed broadcasts are not lossless originals; neither
PTS nor receipt time proves exact on-air time or codec priming. No final partial
core is promoted. Tail counts are expressed in seconds across sample rates.

Every complete block receives a `gobshite.synthesis-stream-block.v1` receipt
with exact native PCM digest and source clock, publisher/catalogue/source URL,
programme, regional/studio leads, connection/epoch identity and reason, local
receipt time, input codec, decoder identity, grant digest, and the compressed
prefix digest and byte count **read up to that point** (including decoder
read-ahead, not a compressed representation of the exact block). The receipt
never invents a final capture-WAV hash. `context_from_stream` validates the
source binding and builds the existing corpus context schema; use the receipt
canonical digest as the exact capture receipt identity for any later grant.
Additional clip-scoped content and reviewed annotations remain separate.

The listener emits local counts and elapsed heartbeats, not speech, URLs,
permission evidence or upstream exception text. No registry writes, automatic
speaker consent, approval, export or model training are introduced. Real
broadcast use requires active rights and qualification. The next integration
is a bounded worker/scheduler and pending review workflow, with retention
purge and complete held-out reuse audit enforcement.

## Validation

Run `python -m pytest tests/test_synthesis_stream.py` and the existing native
capture, qualification and corpus tests. The core tests exercise a synthetic
local byte stream, exact overlapping context slices, format/timestamp resets,
permission changes, cancellation, byte/window limits, reconnects, callback
failure, and receipt integrity. The optional real MP3 test encodes a generated
tone using local FFmpeg and decodes it using installed PyAV. It skips when
PyAV/FFmpeg is absent; it does not establish real broadcast reliability.
