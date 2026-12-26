# Certified Geezer public-source intake (M10–M11)

Gobshite discovers **publicly released professional material** on approved
official profiles. This is a publication/corpus workflow, not monitoring a
person's private activity. No DMs, private accounts, followers, commenters,
location tracking, access-control bypass, automatic speaker recognition or
voice cloning. Official artist/management accounts may contain posts by other
writers or performers: the account alone does not establish authorship.

## Public material and training rights

Publicly accessible does not mean public domain. Discovery, access, storing a
copy, research training and distributing a model/dataset can have different
requirements. Review the applicable copyright, platform terms, data protection,
retention and purpose restrictions; do not assume public visibility is itself
permission. In the UK, see the government's [March 2026 copyright and AI
report](https://www.gov.uk/government/publications/report-and-impact-assessment-on-copyright-and-artificial-intelligence/report-on-copyright-and-artificial-intelligence)
and the ICO's [lawfulness, fairness and transparency guidance](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/data-protection-principles/a-guide-to-the-data-protection-principles/lawfulness-fairness-and-transparency).

No individual grant is needed merely to list a verified public publication's
URL and identifier via an approved access route. Before actual transcript
intake, the existing M9 certification and source-specific rights grant are
required. Rights may be `consented`, `licensed-for-training`, `public-domain`, or
`documented-exception`. For the last option, evidence must document the actual
applicable jurisdiction, legal exception, purpose, lawful access, terms and
any limitations. An operator records that evidence; Gobshite is not a legal
adjudicator. Exception rows retain that distinct rights label, are eligible for
reviewed speech research exports, and **do not enter the normal paired SFT
export**. The ordinary paired pipeline remains licence/permission based until
separate purpose-restricted research training is implemented. A grant may
expire or be revoked; export and audit recheck the live grant. Exported files
and trained models must be dealt with separately if a right changes.

## 1. Profile register

`GET /v1/geezers/intake/profiles` lists bundled research leads and linked
ownership evidence: 85 references across 31 nominees, 58 with exact profile
URLs and IDs, 27 platform-only leads. 29 nominees have at least one exact
link. `GET /v1/geezers/intake/profile-coverage` reports all 116 nominations,
including 85 with no account leads. Query `speaker=arrdee` or `speaker=danny-dyer`.
This is intentionally a partial starter catalogue, not a live verification of
all 116 nominations. An official artist channel, professional page and personal
account are distinct. The Billy Connolly record deliberately lists Facebook only
until its exact official page is resolved. Sources are in
`src/gobshite/data/geezer-social-profiles.json`; no accounts are enabled by default.

## 2. Register and enable a publication watch

All endpoints use the daemon's existing operator token and loopback REST
interface. Example using the Python client (only run after confirming official
account ownership, public status, and applicable platform access terms):

```python
from gobshite.client import DaemonClient
c = DaemonClient()
req = c.geezer_request
watch = req('POST', '/intake/watches', data={
    'speaker': 'arrdee', 'platform': 'youtube',
    'account_id': 'UCGhq7056PIHrRluYXYelJfg',
    'profile_url': 'https://www.youtube.com/channel/UCGhq7056PIHrRluYXYelJfg',
    'official_public': True,
    'ownership_evidence': '<reviewed evidence of official account>',
    'access_basis': '<reviewed evidence that this access route is permitted>',
    'mode': 'youtube-feed', 'interval_seconds': 900,
})
req('POST', '/intake/watches/'+watch['id']+'/enable', data={'enabled': True})
print(req('GET', '/intake/items', query={'speaker':'arrdee'}))
```

The native YouTube adapter polls only the fixed public channel Atom feed using
its stable channel ID. It checks matching feed/entry IDs and returns publication
references only. See [YouTube's Atom feed documentation](https://developers.google.com/youtube/data/guides/push_notifications).
No arbitrary fetch URLs, login, redirects, downloads, captions access or full
archive guarantee. Feeds typically provide recent uploads, not all community
posts, historical videos, deleted items or every public post. Availability and
platform terms must be checked; native live access is not yet qualified.

A separate bounded thread checks due watches while the daemon runs. Watches,
last scan result, next due time and seen item IDs persist in the existing
private SQLite registry. Failed scans wait until the next cadence (minimum
five minutes, maximum daily), and disabling stops new discovery and intake.
The daemon remains local-first: no watches are enabled by initial setup.

`POST /intake/watches/{id}/poll` with `{}` polls one enabled watch if due.
`GET /intake/watches` shows last status; `POST .../enable` with
`{"enabled":false}` pauses it. Metadata from previously discovered posts
remains until operator retention/erasure handling; absence from a finite feed
is not evidence of deletion or withdrawal.

## 3. Other networks via approved connectors

For Instagram, Facebook, TikTok and Threads, use `mode='manifest'`
and `manifest_path='intake/publications.json'`. YouTube, Bluesky and X also support this mode.
A separately authorised platform API/export adapter writes a workspace JSON
manifest, atomically, in this exact format:

```json
{
  "account_id": "fixture-public-account",
  "items": [
    {"id":"post-1", "url":"https://www.instagram.com/p/example/",
     "published":"2026-01-01T12:00:00Z", "public":true}
  ]
}
```

Account ID must equal the registered watch; all entries must be explicitly
public and on the selected platform. Max 500 entries/512 KiB; no captions,
private account exports, comments, location or tracking query fields.
Manifest publishers must verify each item's owner, platform access and public
status; the daemon cannot independently verify external manifest assertions.
Do not use browser/session scraping or evade platform limits.

### Native Bluesky and X discovery (M11)

Bluesky uses `mode='bluesky-api'`, `platform='bluesky'`, the verified stable
`did:plc:...` account ID and corresponding `https://bsky.app/profile/<DID>`.
Resolve and independently verify the DID before enabling. The fixed public
AppView `app.bsky.feed.getAuthorFeed` endpoint returns a bounded recent feed;
we filter by author DID and skip replies, reposts, quotes and restricted items.
See [Bluesky developer documentation](https://docs.bsky.app/docs/api/app-bsky-feed-get-author-feed).

X uses `mode='x-api'`, `platform='x'`, a verified numeric user ID and
`https://x.com/i/user/<ID>`. Provision `GOBSHITE_X_BEARER_TOKEN` through the
host's protected service environment and explicitly set
`GOBSHITE_X_ALLOW_BILLED_DISCOVERY=1` only after reviewing the API's terms,
credentials, costs and account budget. X watches have a minimum hourly cadence;
protected/withheld accounts, nonauthor posts, reposts, replies, quotes and
restricted items are excluded. See [X timeline API](https://docs.x.com/x-api/users/get-posts).
No token is accepted in a REST request or retained in watch records. Turning
on an X watch can incur API charges. Use explicit host-level spending limits
where available. Neither native adapter downloads text/media or authorises
training. Both have bounded offline fixtures; live access has not been tested.

A catalogue handle or channel link is a lead, not a verified stable DID or
numeric ID. Do not bulk-enable the catalogue. Resolve platform identity and
review ownership, access, terms and purpose separately. A feed is a bounded
recent view, not a complete archive or a deletion detector.

## 4. Import speech or an authored public text post

The discovered `id` is a stable per-speaker, per-platform publication key.
Use it as `source_key` when recording the M9 source rights grant. The relevant
speaker must also be certified for the selected dialect. Import the reviewed
speaker's own words, not host speech, quoted text, captions by staff, lyrics
by others or dialogue attributed merely because the account uploaded it.
`material_kind='social-post'` distinguishes authored text from interviews,
conversation, performances and reconstructions.

```python
sample = req('POST', '/intake/items/'+item_id+'/segments', data={
    'grant_id': grant_id, 'dialect':'brighton-town-boy',
    'segment_id':'00m10s-00m30s', 'era':'contemporary', 'register':'street-pub',
    'material_kind':'interview', 'speaker_confirmed':True,
    'attribution_evidence':'<reviewed speaker and time interval evidence>',
    'transcript':'<authorised segment text>',
})
```

Automated connectors can send `POST /intake/segments/import` with
`{"segments":[...]}`: include `item_id` and the same per-segment fields in each
row (1–100 rows, bounded by the service request limit). The response reports
per-row accepted or blocked outcomes without echoing transcripts. Stable
segment IDs and the registry fingerprint make exact repeats idempotent;
conflicting edits are rejected rather than overwritten. Each accepted segment
remains pending. Use the existing review and export endpoints for quality,
privacy, provenance and neutral meaning-equivalent pairs. Explicitly identify
performed vs natural speech, and never assume celebrity speech represents an
entire regional community.

## 5. Optional local ASR

Install `python -m pip install -e ".[asr]"` on the host. This now uses
`danceflow-stemlab[speech]>=1.18.1,<2` and its
[`stemlab.speech.isolate_and_transcribe` interface](https://github.com/kieransimkin/stemlab/blob/1ceb6dc38f859429ec3b97fda06933fa52aed021/src/stemlab/speech.py).
Supply a reviewed, complete local [CTranslate2 Whisper model](https://github.com/SYSTRAN/faster-whisper)
(including `model.bin`, `config.json`, `tokenizer.json`). Place authorised
16-bit PCM mono/stereo WAV in the workspace and identify the target speaker's
range yourself or obtain a reviewed transcript/timecode. The native job queue
serialises ASR with other model operations, unloads the resident rewrite model,
and checks rights and certification before and after transcription. No model
IDs, implicit model downloads, hosted ASR calls, voice biometrics or automatic
attribution. The actual WAV slice is hashed in the source context. Example:

```python
job = c.submit('geezer-transcribe', {
    'item_id': item_id, 'grant_id': grant_id,
    'audio': 'intake/authorised.wav', 'asr_model': 'models/whisper-small',
    'start_ms': 10000, 'end_ms': 30000, 'device':'cpu', 'vad_mode':'speech',
    'dialect':'brighton-town-boy', 'segment_id':'00m10s-00m30s',
    'era':'contemporary', 'register':'street-pub', 'material_kind':'interview',
    'speaker_confirmed':True, 'attribution_evidence':'<reviewed speaker/timecode>',
}, idempotency_key='publication-segment-stable-key')
c.wait(job['id'])
print(c.result(job['id']))
```

Each slice is at most 120 seconds. Input files are supplied by the operator;
there is no automatic media downloader. ASR may normalise slang or make errors,
so review against the authorised recording. The generated transcript is kept
in the private registry, not echoed in ordinary job results. Tests use actual
WAV cropping and an injected StemLab-compatible analyser; installation of the
current optional package, pretrained ASR and GPU performance remain unqualified.
StemLab owns VAD, audio normalisation, ASR, word timing and repetition analysis;
Gobshite only crops the operator-attributed input and translates native times
to the source recording clock. `vad_mode='speech'` preserves the clock while
masking non-speech; `full` retains all samples for unusual or musical inputs.
The private sample's `audio_analysis` includes source frame bounds, sample rate,
crop SHA-256, StemLab version, word probabilities and timing/repetition flags.
These are estimated ASR timestamps, not verified forced alignment or speaker
identification. Review the original audio before approval.

## 6. Linguistic enrichment

`GET /intake/suggestions?dialect=east-end-cockney` returns frequent 2–4-word
collocation leads found in approved, currently eligible natural-speech or
social-post samples across at least two different speakers. These are not
statistical evidence of regional distinctiveness, and never auto-add lexicon
entries. Review against other dialects, historical sources and rights before
promoting to the existing lexicon and SFT/DPO workflows. Natural speech alone
is not paired rewrite training data. Existing registry export and audit
continue to govern usage.

## 7. Reverse speech-to-rewrite pairs (M11)

The local model proposes a faithful neutral equivalent of reviewed speech and
scores the ten existing style techniques independently. The authentic transcript
is kept verbatim as the future target. The model must return the exact JSON
schema, and numerical, structural and other existing validation checks run
before saving a proposal. This is not evidence of semantic equivalence.

```python
ready = req('GET', '/intake/pair-queue', query={'dialect':'east-end-cockney'})
refs = [{'id': row['id'], 'revision': row['revision']} for row in ready['samples']]
if refs:
    job = c.submit('geezer-propose-pairs', {
        'samples': refs,
        'model': {'device':'cpu', 'download':False},
    })
    c.wait(job['id'])
    print(c.result(job['id']))
    proposals = req('GET', '/intake/pair-proposals', query={'sample_id':refs[0]['id']})
```

Configure a suitable cached local instruction model first. Each job accepts
1–32 sample/revision references and has per-row outcomes; a finished job with
`created=0` may contain only blocked or already-existing rows. A local model is
reused, and downloads and hosted processing are prohibited for these jobs.
The queue can be paginated via `next_after`; only reviewed, currently eligible
speech with ordinary paired-training rights is considered. Exception-only
research rows are excluded. The original transcript is not echoed in job history.
Proposals are private, revision-specific and pending human review. Use the
existing `/samples/{id}/review` endpoint to explicitly review and, if appropriate,
accept or correct the proposed neutral counterpart and style, with documented
neutral-text rights. Export then produces the existing **pending** SFT candidates
for corpus review. No automatic promotion, training or invention of rights.
Changing a sample revision or revoking rights invalidates proposal access;
erasing the sample removes proposals. Existing downstream exports must still be
audited. Identical sample/revision/recipe requests are idempotent.

## Qualification boundaries

Offline fixture feed, manifest, live localhost REST, persistence, idempotency,
source-rights gating, WAV crop and fake recogniser tests are included. No live
public profile polling, actual transcript collection, actual ASR or model
training has been enabled by this patch. No celebrity endorsement implied.

## M12

See [approved media and connectors](geezer-media.md) for the four additional
permission-scoped social adapters, media acquisition receipts, explicit
speaker-turn batching and StemLab integration.
