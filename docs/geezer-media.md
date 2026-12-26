# M12: Approved media and social connectors

This is an opt-in, local daemon feature. It discovers **publication metadata**,
not private activity, comments, private accounts, or post bodies. An identified
profile is only a research lead until the operator verifies its ownership and
public status. API availability does not authorise a training use; configure
only accounts/access methods permitted for the particular application. No
credentials, recorded speech, or automatic approvals are bundled.

## Native publication connectors

All watches begin disabled. Use the existing `POST /v1/geezers/intake/watches`
resource and its explicit `ownership_evidence`, `access_basis` and
`official_public` fields. The four added modes require at least 3600 seconds
between polls and host-side explicit `GOBSHITE_<PLATFORM>_ALLOW_DISCOVERY=1`.
Use stable platform IDs, not just display names. The new `account_handle` field
is required for Instagram, Threads and TikTok; it is not used for Facebook.

| Mode | Identity and canonical profile | Host-only configuration |
| --- | --- | --- |
| `facebook-api` | numeric Page ID, `https://www.facebook.com/<id>` | `GOBSHITE_FACEBOOK_ACCESS_TOKEN`; approved published Page read access |
| `instagram-api` | numeric IG ID, `https://www.instagram.com/<handle>/` | `GOBSHITE_INSTAGRAM_ACCESS_TOKEN`, `GOBSHITE_INSTAGRAM_BUSINESS_ID` (the caller's linked professional account); approved Business Discovery |
| `threads-api` | stable author ID, `https://www.threads.com/@<handle>` | `GOBSHITE_THREADS_ACCESS_TOKEN`; approved public profile discovery |
| `tiktok-api` | app-scoped open ID, `https://www.tiktok.com/@<handle>` | `GOBSHITE_TIKTOK_ACCESS_TOKEN_<UPPERCASE_SHA256_OF_OPEN_ID>`; creator-authorised scopes |

For Facebook/Instagram use `GOBSHITE_META_GRAPH_VERSION` to select a supported
Graph version (default `v24.0`). TikTok needs `user.info.basic`,
`user.info.profile` and `video.list` to verify the account binding and list public
videos. Its Display API is not an arbitrary-account crawler. Threads requires
`threads_basic`, `threads_profile_discovery` and the appropriate advanced access
for the selected account; if stable owner IDs are unavailable the connector
fails closed. Instagram Business Discovery supports eligible public professional
accounts only. Facebook requires a suitable Page access grant and published
public visibility fields. In all cases platform permissions and use restrictions
apply independently of the training-rights grant. Use the manifest adapter
where a native API cannot establish public visibility or stable identity.

These connectors request one bounded recent page (up to 25 items, 20 for
TikTok). No historical pagination, quota bypass, private fallback, redirects,
credential refresh or remote media URL retention. Facebook excludes shares and
non-public posts; Threads excludes quotes and reposts; TikTok excludes material
flagged AI-generated or missing the requested flag. Instagram media remains
publication-level metadata, not a verified authored caption or spoken turn.
Some supported API fields/permissions may differ by app version; missing fields
are rejected/skipped, not fabricated. Fixtures exercise these contracts; none
of these APIs have been called with live credentials.

References (review the current terms and permissions before enabling):

- [Facebook Page Published Posts](https://developers.facebook.com/docs/graph-api/reference/page/published_posts)
- [Instagram Business Discovery (IGUser)](https://developers.facebook.com/docs/graph-api/reference/shadow-ig-user)
- [Meta Threads API](https://www.postman.com/meta/threads/documentation/dht3nzz/threads-api)
- [TikTok Display API](https://developers.tiktok.com/docs/en/display-api-get-started/)
- [TikTok public video list](https://developers.tiktok.com/docs/en/tiktok-api-v2-video-list)

## Approved media acquisition

First identify a specific discovered `item_id` and create an active source
permission grant. A host operator then provisions a **trusted local inventory**
outside the daemon workspace, via the absolute `GOBSHITE_MEDIA_INVENTORY` path.
The inventory binds an exact local WAV export or direct permitted HTTPS WAV to a
publication ID, byte count, SHA-256, and documented access evidence. A caller
cannot provide a URL, absolute local path or inventory file in a REST request.

```json
{
  "schema": "gobshite.approved-media.v1",
  "assets": {
    "reviewed-interview": {
      "item_id": "social-REPLACE_WITH_DISCOVERED_ID",
      "sha256": "REPLACE_WITH_64_LOWERCASE_HEX_CHARACTERS",
      "bytes": 320044,
      "locator": {"path": "/operator/approved/recording.wav"},
      "access_evidence": "Describe authorised export and permitted use"
    }
  }
}
```

Alternatively use `"locator": {"https_url": "https://approved-publisher.example/recording.wav"}`
for a directly downloadable authorised WAV with known size/hash. This is not a
YouTube/Instagram/TikTok downloader: obtain a permitted WAV export or direct
publisher media link first. Never put secrets in access-evidence text. The
inventory may contain expiring links and must remain host-private. HTTP is
rejected; HTTPS checks public unicast DNS addresses, pins the connection IP,
verifies the TLS hostname, refuses redirects and compressed transfers. File
acquisition is bounded to 128 MiB, with a nominal two-minute transfer deadline
and socket timeout. A checksum mismatch or invalid PCM16 mono/stereo WAV fails
without publishing the staged file. Audio decoding to other formats is not yet
included: prepare PCM16 WAV with an approved export or upstream audio tool.

Submit a durable job:

```python
from gobshite.client import DaemonClient
c = DaemonClient()
job = c.submit('geezer-acquire-media', {
    'asset_key': 'reviewed-interview',
    'item_id': item_id,
    'grant_id': grant_id,
})
c.wait(job['id'])
receipt = c.result(job['id'])['value']
```

Assets reside in the private service state, not the public workspace file API.
The receipt includes source ID, hash, size and source-clock WAV metadata, not the
inventory locator. Identical acquisition is idempotent. `GET
/v1/geezers/intake/media?item_id=...` lists receipts. `DELETE
/v1/geezers/intake/media/{id}` removes cached bytes and retains a tombstone; it
requires an idle queue. Revocation blocks future processing but does not erase
previously saved transcript samples, exports or weights; use the registry's
sample deletion/audit flow and remove stale artifacts as appropriate. External
host edits remain outside the daemon security boundary.

## Reviewed speaker-turn transcription

Supply exact ordered non-overlapping time ranges where a reviewer has identified
the registered speaker, not ranges based solely on the uploader's identity.
No biometric recognition, diarisation or automatic attribution is implemented.
StemLab's existing `isolate_and_transcribe` speech interface supplies VAD,
transcription, word timestamps and confidence diagnostics. The entire batch is
validated against the current rights, certification and source duration before
ASR. Each crop is independent and limited to 120 seconds; at most 32 turns and
ten minutes of audio per job. The resident text model is unloaded before ASR.

```python
job = c.submit('geezer-transcribe-turns', {
    'asset_id': receipt['id'],
    'asr_model': 'models/local-whisper',
    'device': 'cpu',
    'dialect': 'east-end-cockney',
    'era': 'contemporary',
    'register': 'street-pub',
    'material_kind': 'interview',
    'turns': [
        {'start_ms': 2500, 'end_ms': 8000, 'speaker_confirmed': True,
         'attribution_evidence': 'Reviewed target-speaker turn; no other voice'},
        {'start_ms': 12000, 'end_ms': 17500, 'speaker_confirmed': True,
         'attribution_evidence': 'Reviewed second target-speaker turn'},
    ],
})
```

Check `result['value']['results']` for individual outcomes (a completed job may
contain blocked turns). Source sample IDs are stable by asset hash and time
range; repeated exact ingestion is deduplicated. ASR can run again on a repeat
job. The final evidence retains the original source asset hash, crop hash,
original sample offsets and absolute word timings. Low confidence, suspicious
repetitions and timing errors are review flags, not dialect features. Review
pending transcript accuracy before feeding approved speech to
`geezer-propose-pairs`. A reviewed neutral equivalent is still needed for SFT.

Install the existing `.[asr]` extra and provision a local CTranslate2 model. This
patch has real local WAV and live localhost REST integration tests with fixture
ASR output; no pretrained ASR, speaker separation, live platform polling or
large-scale corpus collection is qualified here.

## Research coverage

The catalogue now has 90 profile references across 36 nominations, including
62 exact handle/channel links across 33 nominations. Exact means an identified
URL, not independently verified ownership or stable ID. The coverage endpoint
also includes nomination kind and notes for conflicting, retired, archival and
publisher-controlled sources. Historical writers and archive recordings should
be researched via suitable licensed archives rather than invented social
accounts. Stephen Fry's own [contact page](https://www.stephenfry.com/contact/)
explicitly identifies discontinued social accounts. Kathy Burke's publisher
archive includes episodes hosted by another speaker, so per-turn attribution is
particularly important. The outstanding nominations remain research leads, not
an assertion that a public profile does not exist.
