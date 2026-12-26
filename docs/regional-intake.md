# Regional publisher intake and audio evidence

## What the catalogue is (and is not)

`GET /v1/geezers/intake/regional-sources?dialect=brighton-town-boy&kind=radio`
returns researched source leads; `.../regional-source-coverage` audits all 79
styles. `data/regional-source-catalogue.json` includes broadcast radio, local
news/TV, creator interviews, oral histories, linguistic archives, dictionaries
and pronunciation datasets. The `candidate_dialects` are search targets, **not
attribution**. Some entries are directory-only leads, inactive stations or
archives. `references`, `status`, `evidence`, `access` and `rights_note` explain
how to follow up. All are disabled and training rights are unverified. The
catalogue is not a list of authorised downloads or an assurance that a station
is currently broadcasting. Prefer local callers and unscripted interviews to
national network feeds, music, adverts or synthetic performances.

A speaker need not be in the bundled Certified Geezers list. Register a
reviewed local contributor alias through `POST /v1/geezers` and certify a
specific dialect using `POST /v1/geezers/{speaker}/certifications`. Review
actual speech and the context; do not assign a dialect merely from the town
or broadcaster. Use an alias where appropriate; avoid unnecessary personal
data, other speakers' conversations or identifying incidental details.

## Configure recurring intake

The REST daemon owns the scheduler, including its persistent watches, discovered
publication IDs, immutable segment plans and pair-job receipts. It starts with
the existing systemd REST service; no extra cron job or second model is required.
Every watch starts disabled. A local manifest can be polled from 300 to 86400
seconds; public RSS/Atom feeds have a minimum 900-second interval. Network
polling needs an operator-approved inventory outside the writable REST
workspace. The scheduler accepts exact public HTTPS links, with the documented
YouTube channel feed exception. It rejects private network destinations,
redirects, oversized feeds and unsafe XML. It retains public publication
references, not feed titles, text or media bytes. No scraping, arbitrary media
download, livestream recording or inference from the identity of a publisher.

Example host-only inventory (replace with a verified, permitted feed URL;
`example.org` is a placeholder):

```json
{
  "schema": "gobshite.regional-feeds.v1",
  "feeds": {
    "brighton-show": {
      "source_id": "radioreverb",
      "url": "https://example.org/approved-show.rss",
      "access_evidence": "Operator-verified published RSS feed and access terms"
    }
  }
}
```

Set `GOBSHITE_REGIONAL_FEEDS` to the absolute path of this private JSON file
in the REST service environment, e.g. a systemd user-service drop-in (`systemctl
--user edit gobshite.service`, `[Service]`, `Environment=GOBSHITE_REGIONAL_FEEDS=/absolute/private/feeds.json`),
then `systemctl --user daemon-reload` and restart the REST service. Never put
access tokens into feed URLs. For a verified YouTube channel, the inventory URL
can be `https://www.youtube.com/feeds/videos.xml?channel_id=UC...`, with the
actual stable 24-character channel ID. Entries are validated against that ID.
No feed is fetched until a watch is enabled.

With the REST token loaded from the private service configuration, use the
existing Python client:

```python
from gobshite.client import DaemonClient
c = DaemonClient()
r = c.geezer_request
p = '/intake/regional'
watch = r('POST', p + '/watches', data={
    'source_id': 'radioreverb',
    'access_evidence': 'Verified publisher feed and collection access terms',
    'feed_key': 'brighton-show',
    'manifest_path': 'regional/brighton-show.json',
    'interval_seconds': 3600,
    'auto_ingest': True,
})
r('POST', p + '/watches/' + watch['id'] + '/enable', data={'enabled': True})
print(r('GET', p + '/status'))
print(r('GET', p + '/episodes'))
```

Omit `manifest_path` and set `auto_ingest=False` for discovery only. Omit
`feed_key` for local-manifest-only intake. Use the source ID from the research
catalogue; the source-specific `source_key(source_id, episode_url)` helper
returns the deterministic registry identity for an episode. The `/episodes`
resource returns it too. Record a text-training grant for the **specific**
speaker and episode before adding attributed segments. A documented exception
is not a blanket right to redistribute training material. The existing text
export restrictions remain unchanged.

The local manifest is the hand-off from a permitted publisher/media connector
or a reviewed local archive export. Store it in the daemon workspace and update
it atomically while no job is reading it. One manifest can contain several
new episodes and several speakers, and gets consumed repeatedly without
reimporting the same segment. For example (illustrative identifiers):

```json
{
  "schema": "gobshite.regional-manifest.v1",
  "source_id": "radioreverb",
  "episodes": [{
    "url": "https://example.org/programme/episode-1",
    "published": "2026-12-25T12:00:00Z",
    "segments": [{
      "id": "turn-001",
      "speaker": "reviewed-local-alias",
      "dialect": "brighton-town-boy",
      "grant_id": "ACTUAL_TEXT_GRANT_ID",
      "era": "contemporary",
      "register": "street-pub",
      "material_kind": "interview",
      "context": "Local interview; specific topic and conversational setting",
      "speaker_confirmed": true,
      "attribution_evidence": "Reviewed single-speaker interval in source recording",
      "audio": {
        "path": "regional/episode-1.wav",
        "sha256": "ACTUAL_64_HEX_SHA256",
        "start_ms": 10000,
        "end_ms": 25000,
        "asr_model": "models/whisper-local",
        "device": "cpu",
        "clip_grant_id": "OPTIONAL_ACTUAL_AUDIO_RETENTION_GRANT"
      }
    }]
  }]
}
```

Instead of `audio`, supply a `transcript` field for already attributed text.
The audio must be hash-pinned 16-bit PCM WAV and a local StemLab-compatible
CTranslate2 model must be provisioned. Ranges are bounded to 120 seconds and
validated against the original sample clock. The pipeline verifies source
rights, attribution, hash and current watch state before processing; it checks
again before committing a pending sample. Changing a submitted segment does not
silently replace/replay the original: review the old sample and use a new
explicit segment identity for a correction.

One resource job at a time shares the ordinary daemon worker. Background
intake waits until interactive work is idle and defaults to 12 jobs/day,
including optional neutral-pair proposals. Jobs have stable idempotency keys;
failed or interrupted jobs are inspectable and are not silently retried.

```python
r('POST', p + '/settings', data={'auto_pairs': True, 'max_jobs_per_day': 12})
print(r('GET', p + '/plans'))
```

`auto_pairs` defaults to false. When enabled it proposes neutral counterparts
only for previously approved, currently eligible samples using the local
resident model configuration; it never approves a pair or starts training.
Review the sample, proposal, style scores and meaning before ordinary export.

## Audio clip library — retain evidence, not audio training

Recording permission is **separate from text-training permission**. A retention
grant is limited to an attributed speaker, dialect, source identity, exact WAV
SHA-256 and reviewed time range. It can be used without any text-training grant
for manual reference clips. Review that recording and retention are allowed,
including privacy, rights of other speakers and any applicable licence terms.
A clip is not a speaker identity model, voiceprint, voice-cloning example or
permission to generate synthetic speech. Audio is never included in training
exports by this library.

```python
# Replace the placeholders with an actual reviewed, permitted local recording.
from gobshite.regional_pipeline import source_key
from hashlib import sha256
from pathlib import Path
# This is an operator-owned path; the API uses a workspace-relative path.
recording = Path('/path/to/workspace/regional/episode-1.wav')
digest = sha256(recording.read_bytes()).hexdigest()
g = r('POST', '/clips/grants', data={
    'speaker': 'reviewed-local-alias',
    'dialect': 'brighton-town-boy',
    'source_key': source_key('radioreverb', 'https://example.org/programme/episode-1'),
    'source_reference': 'https://example.org/programme/episode-1',
    'sha256': digest,
    'start_ms': 10000, 'end_ms': 25000,
    'rights': 'licensed-for-retention',
    'evidence': 'Actual licence or documented basis for local reference retention',
    'reviewer': 'operator',
    'attribution_evidence': 'Reviewed speaker boundaries',
    'allow_retention': True,
})
job = c.submit('audio-clip-capture', {
    'grant_id': g['id'], 'audio': 'regional/episode-1.wav',
    'start_ms': 12000, 'end_ms': 15800,
    'label': 'comic-timing', 'note': 'Distinctive delivery for listening review',
})
c.wait(job['id'])
print(c.result(job['id']))
```

In a regional manifest's `audio` block, the optional `clip_grant_id` enables
automatic reference-clip suggestions after StemLab ASR. The existing
`geezer-transcribe` job also accepts it; `geezer-transcribe-turns` accepts a
separate optional ID in each reviewed turn. A linked clip requires the current
source text grant and certification too, and the sample's source-audio digest
must match. For evidence unrelated to text training use standalone capture.

The automatic selection matches complete high-confidence timed words against
the configured Gobshite lexicon (including variants); labels shared British
forms as leads, not uniquely regional facts; and considers within-speaker
word-duration outliers, repetitions and pauses. Severe ASR repetition,
language and clock flags suppress automatic capture. It records at most eight
non-overlapping clips per attributed segment with up to 200 ms of context on
each side, never crossing the approved boundaries. A duration outlier is not
proof of emphasis, accent or emotion. Manually label intonation, laughter,
pronunciation, rhythm, emphasis, comic timing and other vocal flourishes after
listening. Automatic pitch contours, laughter recognition and diarisation are
future StemLab integrations, not implemented by this patch.

Original PCM samples are preserved without resampling or normalization; every
clip has exact start/end source frames, sample rate, source and clip hashes,
source identity, speaker alias, dialect, label, notes, retention grant and
optional sample ID. Each is at most 12 seconds, pending listening review.
The private library `.gobshite/audio-clips/` has a 2,000-clip / 512 MiB retained
clip cap; automatic selection stops rather than removing other recordings.
Source files remain separate from these excerpts. No live stream capture.

| Resource (under `/v1/geezers`) | Function |
| --- | --- |
| `GET /clips?dialect=brighton-town-boy` | List/paginate metadata |
| `GET /clips/grants` | Review retention permissions |
| `POST /clips/grants` | Record exact audio retention permission |
| `GET /clips/{id}/audio` | Authenticated WAV bytes |
| `POST /clips/{id}/review` | Review with `expected_revision`, `status`, `reviewer`, `note` |
| `DELETE /clips/{id}` | Delete bytes and keep deduplication tombstone |
| `DELETE /clips/grants/{id}` | Revoke and purge affected bytes |
| `POST /clips/purge` | Explicit sweep of no-longer-eligible clips; empty JSON body |

The daemon checks eligibility on every retrieval, and periodically removes
expired/withdrawn linked evidence while running. Rejected clips are not playable;
review or delete them explicitly. Revocation and deletion prevent replay of
old clip identities. Backups, original source files, exported text and client
copies have their own retention responsibilities; a server-side purge cannot
erase those. Keep the daemon loopback-only and private. Do not expose clips
publicly or upload them to a hosted model automatically.

## Qualification and limits

Tests exercise real local WAV extraction, REST access control and download,
frame-exact PCM comparison, source hashes, review, deduplication, restart,
revocation/purge, RSS/Atom parsing and publisher-manifest scheduling. Automatic
capture tests use StemLab-format fixture word timings, not actual ASR weights.
No live station/feed, YouTube audio download, real transcription, authorised
training corpus or model training was run in the build environment. Automatic
publisher media acquisition and attribution still require supported, approved
connectors and reviewed time-range manifests. The research catalogue does not
activate collection by itself.
