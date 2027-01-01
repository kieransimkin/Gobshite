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
Every watch starts disabled. Discovery-only feeds adapt to measured yield: after four consecutive successful polls with no new episodes or eligible segments, the interval doubles, up to eight times the configured cadence or 24 hours, whichever is lower. New material resets the interval; manifest watches always retain their configured successful polling cadence. Watch records expose successful_polls, empty_polls (capped at 12), episodes_found and segments_found (newly ready or changed eligible segment observations, not unique training examples). Counters survive restarts. Re-enabling resets the quiet streak without erasing totals. Failed polls retry automatically with persistent exponential backoff (twice the configured interval after the first failure, capped at 24 hours). A successful poll or explicit enable/disable resets the failure counter. Watch records expose consecutive_failures and next_due; only exception classes are retained. New watches default to 900 seconds (15 minutes); the scheduler checks up to four due watches per cycle in due-time order. Existing watches and persisted job caps are preserved. A local manifest can be polled from 300 to 86400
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
    'interval_seconds': 900,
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
intake waits until interactive work is idle and defaults to 48 jobs/day for newly initialized workspaces,
including optional neutral-pair proposals. Jobs have stable idempotency keys;
failed or interrupted jobs are inspectable and are not silently retried.

```python
r('POST', p + '/settings', data={'auto_pairs': True, 'max_jobs_per_day': 48})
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
erase those. Keep the daemon private (loopback by default). Do not expose clips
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

## Optional acoustic vocal-flourish analysis (M14)

Install the existing StemLab pitch backend explicitly, in the daemon's venv:

```sh
python -m pip install -e '.[acoustic]'
```

Gobshite calls `stemlab.analysis.evidence.runner.analyze_path` with
`EvidenceConfig(models=('swift_f0',), target='master', device='cpu',
allow_downloads=False, timeout_seconds=120, continue_on_error=False)`. No extra
ASR or pitch model implementation is added. The optional SwiftF0 package
includes its model; verify the installed StemLab/SwiftF0 runtime before enabling
continuous analysis. Trusted host StemLab worker inventory still applies. No
request-controlled worker executable, external model path or download flag.

Use the authenticated native client to enable automatic analysis of permitted
regional and Geezer transcription ranges (off by default; persists on restart):

```python
from gobshite.client import DaemonClient
client = DaemonClient()
client.geezer_request('POST', '/clips/settings', data={'auto_acoustic': True})
```

`GET /v1/geezers/clips/settings` reports the current policy. Automatic analysis
requires a valid independent retention grant covering the entire supplied,
attributed turn and an existing linked transcript sample; there is no expansion
of its range. If the acoustic backend is missing or fails, the ASR result and
eligible lexical clips remain usable and `acoustic_status: blocked` reports the
failure class. It is not an implicit second model, hosted service or fallback.

For a previously acquired **workspace WAV**, even without text training rights,
submit the queued job `audio-clip-analyse`:

```python
job = client.submit('audio-clip-analyse', {
    'grant_id': 'YOUR_EXISTING_AUDIO_RETENTION_GRANT_ID',
    'audio': 'recordings/approved-local.wav',
    'start_ms': 1000,
    'end_ms': 12000,
    # 'sample_id': 'OPTIONAL_LINKED_TRANSCRIPT_SAMPLE_ID',
})
client.wait(job['id'])
print(client.result(job['id'])['value'])
```

The existing clip-grant rules, source SHA-256 and certification are checked
before inference and again before storing clips. This job analyses at most 120
seconds of mono/stereo PCM16 at a time. The supplied file must be in the public
workspace (not an arbitrary path into private daemon state). With a linked
sample, the analysis must stay inside its recorded source-frame range; only
that sample's stored word timing is used, never timing supplied by an API
request. Without a sample, reference-only pitch/emphasis suggestions are
possible, but no word-gap or transcript analysis is claimed.

| Candidate | Initial deterministic heuristic |
| --- | --- |
| Pitch rise / fall | Robust start-to-end median shift of at least 5 semitones across a 0.8 or 1.6 s voiced window |
| Pitch excursion | Median pitch at least 5 semitones above or below the turn median, with limited spread |
| Dynamic emphasis | Median backend level at least 6 dB above the same turn's median |
| Untranscribed voicing | At least 350 ms confident F0 inside a gap between reliable timed words, excluding word-boundary margins |

Frames must have confidence at least 0.85 and plausible speech F0. Low coverage,
large gaps and unreliable/missing ASR alignment suppress dependent suggestions.
Pitch and level are relative within the turn, not across speakers/recording
conditions. These provisional thresholds are not validated acoustic event
classifiers. Non-verbal voicing is **not** certified laughter, emotion, stress,
accent, or speaker identity; listen and review. The detector deliberately does
not store voice embeddings, label identities or infer protected traits.

The queued job preserves exact source clock indices, original PCM clip bytes,
model/backend versions and hashes, event spans and measured values. Candidate
clips have bounded context; overlapping distinct observations can share a
passage. Lexical candidates keep priority and total automatic capture remains
bounded to eight clips per turn, the existing library cap and retention policy.
Duplicate exact-range pending clips may gain new observations and a revision;
reviewed clips are not silently changed. Intermediate cropped audio and native
pitch reports are temporary and are removed after the job. The retained clips
remain reference-only and never enter training automatically.

Qualification: tests use StemLab-format synthetic F0/level frames and actual
PCM WAV copying, including missing backend, bad timing and revoked grants.
No real StemLab/SwiftF0 inference or live source collection was performed in the
local build environment. Production thresholds and noise/music rejection need
listening qualification on permitted regional audio.

### Targeted source expansion

The catalogue adds 19 source leads for historically underrepresented areas, including Cambridge Radio, Chester's Dee Radio, Derby Sound, Soar Sound, Hull's 107FM, local oral history projects and university dialect archives. Two exact YouTube channel references appear in the doctor setup preview; other live leads require approved feed discovery. The research planner now separates archive-only sources from recurring publishers. All new entries remain disabled and training rights unverified. Public pages were researched, not live-feed tested or ingested.


### Licensed corpus indexing: OpenSLR 83

The local `corpus-import-slr83` command imports the published master CSV
as a research inventory without audio downloads or ASR. The original
corpus has 17,877 utterances from 120 volunteers, with six broad accent
categories. The documented three columns are script ID, utterance ID,
and transcription. See https://www.openslr.org/83/ and the corpus paper
https://aclanthology.org/2020.lrec-1.804/. The publisher states CC BY-SA
4.0; retain attribution, licence and the original data. Review any
additional rights relevant to the intended reuse.

On Jayne, explicitly obtain the index and licence:

```sh
mkdir -p "$HOME/gobshite-corpora/slr83"
curl --fail --location --output "$HOME/gobshite-corpora/slr83/line_index_all.csv" https://www.openslr.org/resources/83/line_index_all.csv
curl --fail --location --output "$HOME/gobshite-corpora/slr83/LICENSE" https://www.openslr.org/resources/83/LICENSE
uv run --no-sync gobshite corpus-import-slr83 "$HOME/gobshite-corpora/slr83/line_index_all.csv" "$HOME/gobshite-corpora/slr83/evidence.jsonl" --acknowledge-license
```

Read the licence before the final command. A new evidence file preserves
exact transcripts, pseudonymous speaker identifiers, broad region labels,
source URL, attribution, index SHA-256 and shared script IDs. Repeated
utterance IDs are deduplicated and conflicting records rejected. No existing
output is overwritten. Script identity must be respected in any later
split to prevent leakage between repetitions of the same line.

These are **scripted read utterances**, not verified spontaneous dialect
or style-transfer pairs. Broad regional categories do not certify
fine-grained dialect targets. Every row remains pending research evidence,
not eligible for training. Audio acquisition, speaker review and any
downstream linguistic pair construction are separate work. The original
EdAcc release is a conversational ASR benchmark; reserve its official
validation/test splits rather than treating them as training examples.
No real corpus file was imported or runtime-tested during this change.


### Spontaneous Scots: Common Voice 6.0 (December 2026)

The [publisher dataset card](https://mozilladatacollective.com/datasets/cmxnwsjs700gt06mnszhj6lnc)
reports 715 clips, 680 validated, with 418 train, 154 dev, 108 test and
35 unassigned. This is spontaneous response material rather than read
scripts. The CC0 release has additional terms: no speaker identification,
voice imitation, rehosting or resharing. The declared uses include ASR,
language learning and heritage revitalisation. Do not infer permission
for Gobshite style-transfer training from the licence alone.

Obtain the archive yourself through the publisher page after reviewing
its conditions. Locate the supplied TSV containing the documented
`split` and `transcription` columns. Do not unpack untrusted archives
into the checkout or daemon workspace. Keep original and derived material
private on Jayne. Then:

```sh
uv run --no-sync gobshite corpus-import-scots /path/to/index.tsv "$HOME/gobshite-corpora/scots6-evidence" --acknowledge-license
```

Replace the TSV path with the actual extracted file. The output directory
must not already exist. The importer reads one local index, retains only
train-assigned transcripts with positive validation votes, and records
the source index hash, official split, prompt group, duration and quality
tags. It discards demographics and raw client identifiers, using only
corpus-local pseudonymous groups. It does not copy holdout transcripts,
audio, or unassigned records, and rejects conflicting duplicate IDs.
A separate local expression-leads file counts exact token-sequence
matches for a small initial list of Scots lexical candidates, across
clips and pseudonymous speaker groups. Counts are not proof of a
particular lexical sense or fine-grained dialect. Both outputs remain
research-only; no automatic lexicon activation, SFT admission, source
permission, or dissemination. The initial term list is not exhaustive.
No real release archive has been downloaded or tested in this change.


### Discover recurring expressions and grammatical constructions

The first live Scots import on Jayne reported 418 train clips, 14 pseudonymous
speaker groups, 26,304,120 ms of speech (approximately 7.3 hours), and 25
seed expression matches. It imported no official holdout transcripts and
created no training pairs. Run the new local discovery stage on that existing
evidence file, without repeating the corpus import:

```sh
uv run --no-sync gobshite corpus-analyse ~/gobshite-corpora/scots6-evidence/evidence.jsonl ~/gobshite-corpora/scots6-analysis
```

The new output directory must not exist. The command inventories contiguous
one- to four-word sequences within sentences, excludes exact expressions
already in the seed vocabulary or bundled lexicon, and ranks new candidates
by recurrence, speaker dispersion, and multiword association. It records
distinct clips, pseudonymous speaker counts, prompt counts and maximum
single-speaker concentration. The defaults require at least two speaker
groups and three clips; adjust with `--min-speakers`, `--min-clips`, or
`--max-leads` (default 200). It also detects hypothesized modal and auxiliary
negation, negative particles, second-person plurals, reflexives,
demonstratives, infinitival forms and discourse tags.

`discovered-expressions.jsonl`, `grammar-leads.jsonl` and `summary.jsonl`
are private local research outputs. A frequent sequence might be ordinary
English, a named entity or a repeated prompt topic. Association is not
evidence of regional distinctiveness without a suitable comparison corpus.
A grammar match may have an alternative interpretation. Review context and
meaning before asserting linguistic facts. No dialect, neutral counterpart
or training permission is inferred from the results. The analyser requires
the existing Scots train-only evidence format and rejects mixed index
versions and holdout rows; it cannot independently authenticate a manually
edited evidence file. Preserve the original imported file and source index.

### Neutral-counterpart work for permissioned registry samples

The existing daemon automatically proposes neutral counterparts for approved
registry speech with active training permission and certified attribution
when regional auto-pairs is enabled. Inspect the eligible queue or request
one local model proposal explicitly:

```sh
uv run --no-sync gobshite training neutral-work
uv run --no-sync gobshite training neutral-work --dialect scouse
uv run --no-sync gobshite training neutral-work --submit
uv run --no-sync gobshite training neutral-work --sample SAMPLE_ID
```

The last command requires a real registry sample ID, not a corpus utterance
ID. The preview is read-only; explicit submission uses the same
sample-revision idempotency identity as the regional scheduler. The proposal
generator rechecks registry permission and sample revision at execution.
Model output is pending human review, not approved. The command does not
bypass permissions, register a Scots speaker or submit restricted corpus
transcripts to a model. It returns no work when no eligible registry sample
exists. The daemon and its training-intake bridge continue to require the
existing manual approval stages. No local model generation or real corpus
analysis was run during this code change.


### Contrastive lexical and grammatical analysis

Compare the existing local Scots spontaneous evidence with the OpenSLR 83
read-speech inventory:

```sh
uv run --no-sync gobshite corpus-contrast ~/gobshite-corpora/scots6-evidence/evidence.jsonl ~/gobshite-corpora/slr83/evidence.jsonl ~/gobshite-corpora/scots6-contrast
```

The command needs both previously imported inventories; it does not download
or reimport them. Choose a fresh output directory. It verifies that the target
is Scots train-only research evidence, that reference rows use the OpenSLR
83 scripted evidence schema and that each inventory has a consistent index
hash. Hashes are receipts, not independent authentication of edited data.

The reference includes all six published accent categories and collapses
identical normalized script texts across recordings, speakers and script
identifiers. Distinct transcriptions of a script remain separate normalized
texts. Count repeated sequences in the target and reference using the same
tokenization and sentence boundaries. Compute counts per million
order-specific n-gram opportunities and a finite add-half-smoothed log2 rate
ratio; zero reference matches are explicitly recorded. Grammar counts use
word-token exposure. The recurrence-ranked candidate pool is capped at 2000,
then reordered by contrastive effect size. Defaults require three target
clips and two speaker groups. No significance tests or speaker classification
are performed.

Output files:

- `contrastive-expressions.jsonl`: newly discovered expressions ranked by
  relative frequency, with counts, speaker and prompt dispersion.
- `known-expression-contrast.jsonl`: comparison for the original seed terms.
- `grammar-contrast.jsonl`: comparative frequencies of grammar hypotheses.
- `summary.jsonl`: input hashes, exposure, thresholds and reference coverage.

This comparison is **spontaneous Scots versus deduplicated scripted English
read speech**, not a matched Standard British English conversational control.
Topic, register, orthography and transcription conventions are confounded.
High contrast does not establish meaning, exclusivity or dialect authenticity.
A matched spontaneous comparison corpus with suitable permitted research
use, speaker/prompt stratification and independent linguistic review remain
next steps. Keep all reports private and do not automatically activate
expressions or train a model from them. No actual Jayne analysis or test
execution was performed in this code change.


### Spontaneous English reference and balanced comparisons

The [Common Voice Spontaneous Speech 6.0 English release](https://mozilladatacollective.com/datasets/cmxnwwbq500f707o0fs87uskh)
reports 6,210 clips, including 1,628 validated train clips, 583 dev and
398 test clips; the remainder are unassigned. It is about 541 MB.
It is global English, not an established Standard British English corpus.
As with Scots, respect the publisher's CC0 and additional use restrictions:
no speaker identification, voice imitation, or redistribution. The
importer retains only train-assigned positive-vote transcripts and keeps
the reference local and ineligible for style-transfer training.

Download the archive through the publisher after reviewing its terms,
extract it outside the checkout, and locate the actual English TSV. Then:

```sh
uv run --no-sync gobshite corpus-import-english /path/to/english.tsv ~/gobshite-corpora/english6-evidence --acknowledge-license
uv run --no-sync gobshite corpus-contrast ~/gobshite-corpora/scots6-evidence/evidence.jsonl ~/gobshite-corpora/english6-evidence/evidence.jsonl ~/gobshite-corpora/scots6-spontaneous-contrast --reference-kind spontaneous
```

Choose new output directories. The existing scripted contrast remains the
default. The spontaneous comparison adds speaker-balanced and prompt-balanced
frequencies per million opportunities for each candidate and grammar pattern.
A group with exposure but no matches contributes zero; groups without the
relevant phrase-order exposure are excluded. Each included group receives
equal weight rather than weighting by its recording length. Speaker and
prompt groups are independently balanced, not matched across corpora.
No raw identifiers, speaker-level frequencies or excerpts are emitted in
the comparison reports. No claims of regional exclusivity or statistical
significance are made, and no training examples are created. Topic,
transcription and geographical differences remain. A verified British
conversational control and matched prompt topics remain future work.
No real English archive or live comparison was executed for this change.


## Local radio monitoring and studio verification

Radio Browser (https://www.radio-browser.info/, API documentation:
https://docs.radio-browser.info/) supplies candidate station UUIDs, resolved
stream addresses, format and reported health. Directory tags are not proof
of local production. The bundled radio-studios.json records 15 local studio
leads with published addresses, references, review date and production notes.
A studio address does not establish the origin of a specific programme,
current stream availability, speaker accent or recording rights. RadioReverb
is not on the confirmed-premises list because its recent move requires a new
address check. Prefer independently produced local discussion and interviews;
exclude networked shows and programmes whose origin or eligibility is unclear.

On Jayne:

```sh
uv run --no-sync gobshite radio-sources --confirmed-studios
uv run --no-sync gobshite radio-discover --dialect scouse --confirmed-studios
uv run --no-sync gobshite radio-discover --name "Erewash Sound" --confirmed-studios
ffmpeg -version
```

Radio Browser queries are explicit, metadata-only requests. Results with exact
normalized catalogue name matches carry the studio evidence. Searches without
a specific name are bounded to twelve catalogue queries; use a dialect or
individual station name to cover the remainder. Directory entries without a
confirmed direct HTTPS MP3/AAC/Ogg URL may require further stream verification.
No recording starts on discovery. Radio Browser is not an access or recording
licence. Check station and contributor permissions and local programme
provenance first.

For a single permitted test capture:

```sh
read -r -p "Verified direct HTTPS stream: " STREAM
read -r -p "Recording and retention permission evidence: " PERMISSION
uv run --no-sync gobshite radio-capture florrie-radio "$STREAM" "$HOME/gobshite-corpora/radio/florrie-$(date -u +%Y%m%dT%H%M%SZ)" --seconds 60 --permission-evidence "$PERMISSION"
```

The capture writes a mono 16 kHz PCM WAV and a hash-pinned receipt to a new
private directory. Review the contents and discard music, adverts and unwanted
material. Do not interpret a capture as permission to train.

Continuous monitoring is a foreground, operator-started prototype. It requires
a documented local studio matched to the requested dialect, explicit
programme-origin and recording/retention evidence, FFmpeg on PATH and a
separately installed, qualified local scoring executable. For example, once
a real scorer is available:

```sh
read -r -p "Verified local programme production evidence: " PRODUCTION
read -r -p "Absolute path to qualified local scorer executable: " SCORER
uv run --no-sync gobshite radio-monitor florrie-radio "$STREAM" "$HOME/gobshite-corpora/radio/florrie-monitor-$(date -u +%Y%m%dT%H%M%SZ)" --dialect scouse --scorer "$SCORER" --permission-evidence "$PERMISSION" --local-production-evidence "$PRODUCTION" --seconds 30 --speech-threshold 0.9 --accent-threshold 0.85 --max-clips 100
```

The executable receives two arguments, a local WAV path and target dialect.
It must return one JSON object on stdout with dialect, speech_score,
accent_score, model_id and model_revision. Scores must be finite numbers
between zero and one. These are selection scores; calibrate thresholds on
held-out local speech with music, other accents and uncertain cases included.
There is no bundled qualified accent classifier yet. Do not substitute a
station label, ASR language label, random score or dummy scorer.

The monitor consumes a continuous direct stream, decodes mono PCM, and
evaluates non-overlapping windows. It uses a bounded two-window queue and
drops windows if analysis cannot keep up. Failed scoring stops retention.
The prototype reconnects with bounded backoff on stream errors; it does not
archive the full broadcast. Retained clips have score and model provenance,
local receive timestamps (not exact on-air times), station evidence and
hash-pinned receipts; every clip is pending review and ineligible for training.
Scratch audio is temporary. Stop with Ctrl+C. The current invocation stops
at the configured retained-clip cap; no daemon persistence, multi-station
orchestration, programme schedule enforcement, diarization, verified VAD,
or automatic transcription/training integration is provided yet.
Actual live capture, stream compatibility, acoustic qualification, long-run
stability and CI have not been tested in this change.


### Built-in qualified acoustic scoring

The radio monitor can also load two operator-provisioned local Transformers
audio-classification models once and reuse them across all incoming windows.
No model download, remote code, pickle weights, speaker identification,
station metadata or transcript text is used for scoring. CPU and CUDA are
explicit options. The existing external scorer interface remains available;
it is not independently qualified by this new built-in path.

For speech/music detection, investigate the AudioSet AST model
https://huggingface.co/MIT/ast-finetuned-audioset-10-10-0.4593 . The speech
model must expose Speech, Music and Singing labels; inference uses sigmoid
for its multi-label logits. The accent model must be a compatible mutually
exclusive audio classifier with genuine regional class labels and
safetensors weights. For example, the published UK/Ireland YAMNet classifier
https://huggingface.co/fbadine/uk_ireland_accent_classification distinguishes
six broad regions and uses a different runtime; it is NOT a drop-in model
for this backend, and Northern English cannot be substituted for Scouse or
Geordie. There is no provisioned or qualified fine-grained model yet.
A separate supervised regional classifier training pipeline and suitable
permissioned regional speech are still required.

Create a private JSON configuration using actual absolute snapshot paths,
immutable revisions, and actual class labels in the model config. Example
shape (placeholders are deliberately not runnable):

```json
{
  "schema": "gobshite.radio-acoustic.v1",
  "speech": {
    "path": "/absolute/local/audioset-ast-snapshot",
    "model_id": "MIT/ast-finetuned-audioset-10-10-0.4593",
    "revision": "ACTUAL_IMMUTABLE_REVISION"
  },
  "accent": {
    "path": "/absolute/local/reviewed-regional-accent-model",
    "model_id": "local-regional-classifier",
    "revision": "ACTUAL_IMMUTABLE_REVISION"
  },
  "dialects": {"scouse": "scouse"},
  "window_seconds": 5,
  "speech_event_threshold": 0.5,
  "music_event_threshold": 0.25
}
```

The backend scores all samples of a mono 16 kHz PCM WAV (3–120 seconds)
using evenly divided acoustic windows. Clean speech must pass the event
threshold and fall below both music and singing thresholds. The aggregate
speech score is the fraction of audio duration in clean windows. The
accent score is the lower-quartile target-class softmax value over clean
windows, or zero without clean speech. It is a conservative selection
score, not a calibrated probability of regional identity. Background
speech or music can still be misclassified. No identity embedding or
speaker-specific classification is exposed or saved.

Test an already permitted local sample:

```sh
uv run --no-sync gobshite radio-acoustic-score /path/to/acoustic.json /path/to/sample.wav --dialect scouse --device cpu
```

Before retention using the built-in backend, create a separate manually
reviewed evaluation manifest. Its schema is
gobshite.radio-eval-manifest.v1, with dialect, independence_evidence
(operator evidence that cases and speakers were not used to train or tune
the models), and cases. Each case has audio (relative WAV path inside the
manifest directory), sha256 (actual file hash), label (target, other-accent
or non-speech), group (pseudonymous independent speaker/session grouping)
and rights_evidence. Include difficult neighbouring accents, mixed audio,
music, adverts and silence among the negatives; do not use station location
as a ground-truth label. Use actual independent, rights-reviewed audio.
Minimum 30 windows and ten groups per label, unique audio hashes, and
disjoint group IDs across labels are required. These checks cannot
independently authenticate the operator's annotations or training history.

```sh
uv run --no-sync gobshite radio-acoustic-qualify /path/to/acoustic.json /path/to/eval.json /path/to/new-qualification.json --dialect scouse --device cpu
```

The predeclared retention thresholds default to speech .90 and accent .85.
Qualification requires precision >= .90, target recall >= .60, false accept
rates <= .05 for both competing accents and non-speech, plus corresponding
equal-group-weighted recall and false-accept floors. These are provisional
engineering thresholds measured on the supplied set, not population
accuracy estimates. Do not tune on the final held-out set. Exit 2 indicates
the gate failed. The receipt binds the complete config, hashed model files,
runtime versions, device, dialect, thresholds and evaluation manifest hash.
The monitor recomputes the reported metrics before starting. The receipt is
an operator-owned local record, not a cryptographic certification.

Once a passing receipt exists, replace the external --scorer option in
radio-monitor with:

```sh
--acoustic-config /path/to/acoustic.json --qualification /path/to/new-qualification.json --device cpu
```

Use the exact same thresholds as qualification. The models remain resident
and no raw rejected audio is kept by the monitor. Retained clips are still
pending research review; recording permissions, programme origin, source
attribution and training permissions remain separate. No real acoustic
checkpoint, corpus qualification, live inference or deployment test has
been completed by this change.


### Train a local regional accent classifier

The offline `accent-plan` and `accent-train` commands implement supervised
classification with a frozen WavLM speech backbone and a fresh classification
head. WavLM Base Plus is a candidate foundation:
https://huggingface.co/microsoft/wavlm-base-plus . The runtime requires an
explicit, reviewed local safetensors snapshot; do not assume every upstream
revision includes safetensors. A conversion revision is listed at
https://huggingface.co/microsoft/wavlm-base-plus/commit/98fd61b9c652129c839c0a25a05987d8f59256a4 .
Review the model provenance and licence before downloading or converting.
No automatic downloads or pickle loading are performed.

Prepare a private manifest next to the actual reviewed 16 kHz mono PCM16
WAVs (3–10 seconds, clean speech). Schema example, deliberately incomplete:

```json
{
  "schema": "gobshite.accent-training.v1",
  "labels": ["scouse", "other-accent"],
  "independence_evidence": "Describe the actual disjoint speaker and source groups.",
  "cases": [
    {
      "audio": "clips/sample.wav",
      "sha256": "ACTUAL_SHA256",
      "label": "scouse",
      "split": "train",
      "speaker_group": "reviewed-pseudonymous-group",
      "source_group": "reviewed-programme-group",
      "reviewer": "actual reviewer",
      "attribution_evidence": "Actual reviewed evidence of the accent and clean speech.",
      "rights_evidence": "Actual permission to train an acoustic accent classifier.",
      "allow_training": true
    }
  ]
}
```

Use a stable pseudonymous grouping convention across all splits and future
qualification; do not infer groups via speaker identification. Each class
(including other-accent) needs at least 20 training clips from 5 speaker
groups and 10 development clips from 3 groups. Include genuinely competing
accents, not merely silence. A speaker or source group may not cross splits;
duplicate or altered WAV bytes are rejected. These minimums are software
preflight floors, not a sufficient corpus for reliable accent recognition.
Broad scripted labels, station locations, restricted research datasets and
unreviewed radio scores must not be silently treated as training labels.

```sh
uv run --no-sync gobshite accent-plan /path/to/manifest.json
uv run --no-sync gobshite accent-train /path/to/manifest.json /path/to/wavlm-snapshot /path/to/new-accent-run --base-id microsoft/wavlm-base-plus --revision ACTUAL_REVISION --device cuda
```

Use CPU on Jayne if desired, CUDA on Dragon if the local runtime is
available. Training extracts frozen, pooled features once in memory,
then fits the standard WavLM sequence-classification head. Each class and
each speaker within a class gets equal total weight. No audio embeddings
are written or published. Defaults are ten epochs and a 0.001 learning
rate, not tuned values. The saved standard Transformers model is reloaded
and evaluated through normal waveform inference. A differing prediction
or invalid score fails the run. The result file records model and data
hashes, coverage, learning history, confusion counts and both pooled and
speaker-balanced development recall. The model object in that result
can populate the existing acoustic config accent field. No automatic
promotion follows.

For Gobshite-trained models, the separate final radio qualification
checks the local training receipt and rejects exact audio hashes or stable
group aliases reused from train/dev. This is not proof of independence
if labels or aliases are incorrect, or the same audio was edited.
Preserve the model and training-result.jsonl together. Final qualification
still needs genuinely independent target, other-accent and non-speech
windows. No actual checkpoint or acoustic fit was executed in this change.


### Regional acoustic corpus bootstrap and reviewed audio preparation

Source research (check the current terms before acquiring or using any data):

- [British Common Voice Scripted Speech 26.0](https://mozilladatacollective.com/datasets/cmrt6zrob000zmm07yqwjlpwi):
  a 6.97 GB derivative with 215,340 validated recordings, approximately
  293 hours, and official speaker-disjoint train/dev/test splits. The
  dataset card reports 2,628 Liverpool English tags, 204 Yorkshire tags,
  16 Glaswegian tags, 10 Geordie tags and 7 Mancunian tags across all
  splits. These are tag counts, not independent speaker counts; some tags
  co-occur. The CC0 release prohibits speaker identification and rehosting;
  intended use is ASR. Review suitability and terms for acoustic classification
  separately. No raw speaker IDs or arbitrary demographic tags are needed.
- [OpenSLR 83](https://www.openslr.org/83/): CC BY-SA 4.0, 31 hours from
  120 speakers; six broad self-reported accent groups, not local accent
  ground truth. Useful for reviewed competing-accent material or separate
  coarse-class experiments, not automatic city labels.
- [IViE](https://www.phon.ox.ac.uk/files/apps/IViE/download1.php): urban
  dialect speech, including conversational material, with non-commercial
  terms and registration. Some recordings involve adolescents. Check
  permissions and adult-only suitability before collection; do not use
  unreviewed material or assume general training rights.
- [DECTE](https://catalogue.yorvoice.york.ac.uk/catalogue/ZNIQNNBI):
  Tyneside interview archive, investigate access conditions and scoped rights.
- [VCTK 0.92](https://doi.org/10.7488/ds/2645): 110 speakers and mostly
  read material; review publisher licence, actual speaker metadata and
  group coverage rather than infer specific accents from birthplace.

Obtain the British Common Voice archive yourself after checking its terms.
Locate the extracted directory containing train.tsv, dev.tsv, test.tsv and
clips/. The metadata-only inventory does not require decoding audio:

```sh
uv run --no-sync gobshite accent-corpus-cv /path/to/extracted/en ~/gobshite-corpora/british-cv26-review --acknowledge-terms
```

The command checks official speaker separation using corpus-local
pseudonymous group keys. It exports no holdout rows or transcripts, and
considers only a conservative whitelist of exact regional tags.
Conflicting narrow labels or unrecognised additional tags are excluded
and counted, including potentially valuable but ambiguous Liverpool/
Lancashire co-tags. Each candidate retains its official train/dev split
and relative audio locator. The default cap is eight deterministic review
leads per speaker per candidate label. These are private metadata leads,
not acoustic labels or training permission. Audio may be missing or
unsuitable; the inventory does not independently confirm it.

After reviewing actual permitted recordings (from corpus archives or
authorised radio clips), create an operator-authored preparation manifest
next to the source files, following the training manifest example above
with these differences:

- schema: gobshite.accent-preparation.v1
- audio and sha256 identify the original local WAV/MP3/FLAC/Ogg recording.
- add start_ms and end_ms for a reviewed, clean, single-speaker
  3–10-second interval, and clean_speech_confirmed: true.
- allow_training: true requires an actual reviewed acoustic-classifier
  training basis. Preserve speaker/source groups and official splits.

Then use the existing FFmpeg installation:

```sh
uv run --no-sync gobshite accent-prepare /path/to/reviewed.json ~/gobshite-corpora/accent-prepared
uv run --no-sync gobshite accent-plan ~/gobshite-corpora/accent-prepared/manifest.json
```

Preparation verifies source hashes, disallows overlapping reviewed ranges
and cross-split source hashes/groups, normalises to mono PCM16 16 kHz,
checks actual duration and reuses the trainer's coverage and duplicate
validation. Output is a trainer-ready manifest plus transformation
receipts. No automatic review, source permission, split reassignment,
training or radio qualification follows. Preparation is generic: the
operator must ensure official source split membership and stable review
groups; it does not authenticate arbitrary manual manifest claims against
the corpus metadata. Keep the output private. The code change includes
fixture tests, not a live corpus import or training run.


#### Recover ambiguous Common Voice review leads

The first live British CV26 audit found 215,340 official rows and 3,543
publisher speaker groups, but just 79 unambiguous bounded review leads
and no recognised regional development rows. 2,753 train rows had
ambiguous tags; 2,634 were counted against both Liverpool/Scouse and
Lancashire candidates. Their actual distinct speaker coverage remains
unknown until the updated scan runs.

Use a fresh output directory, retaining the first audit:

```sh
uv run --no-sync gobshite accent-corpus-cv "$CVROOT" ~/gobshite-corpora/british-cv26-review-v2 --acknowledge-terms --include-ambiguous
```

The summary now includes ambiguous_coverage (distinct speaker groups,
additional groups beyond unambiguous leads, and selected review leads per
candidate), and ambiguous_combinations (aggregate exact recognised
candidate combinations, unknown-tag flag, clip and group counts).
With --include-ambiguous, a separate ambiguous-review-leads.jsonl
preserves competing candidate labels without assigning any label.
Selection is deterministic and round-robin across speaker groups,
with the existing per-speaker cap applied across ambiguous candidates.
No original unknown tag text, transcript or test locator is emitted.
Ambiguous counts across candidates may refer to the same clips and
must not be summed as independent evidence. Official train/dev/test
membership remains unchanged. These are review-only leads, not training
examples. No regional dev coverage means an independent, permitted
development corpus is still required; do not move official holdouts
or relabel recordings by location. The updated scan has not been run
against the live archive.


### Bootstrap initial regional speech from local radio

The fine-grained classifier needs reviewed positive and competing-accent
audio before it can qualify. The `radio-bootstrap` command is a separate
operator-started spot sampler for this cold-start problem, not a replacement
for the qualified continuous monitor. It requires a confirmed studio
catalogue entry for the target, an actual locally produced programme,
and recording and retention permission. Directory entries are not
permission. Select adult speech programmes and verify the actual programme
and contributor permissions.

First resolve a direct stream with the existing Radio Browser discovery:

```sh
uv run --no-sync gobshite radio-discover --dialect scouse --confirmed-studios
```

Create a private JSON plan using the actual verified stream URL and the
specific programme's authorised time interval. Example schema (the
example URL, times and evidence text are placeholders, not permission):

```json
{
  "schema": "gobshite.radio-bootstrap.v1",
  "source_id": "florrie-radio",
  "dialect": "scouse",
  "stream_url": "https://example.org/stream.mp3",
  "programme": "Actual local speech programme",
  "local_production_evidence": "Actual broadcaster evidence for this programme",
  "permission_evidence": "Actual permission to record and retain these samples",
  "starts_at": "2027-01-01T12:00:00Z",
  "ends_at": "2027-01-01T13:00:00Z",
  "seconds": 20,
  "interval_seconds": 60,
  "max_clips": 12
}
```

Run during the authorised programme window, with FFmpeg installed:

```sh
uv run --no-sync gobshite radio-bootstrap "$HOME/gobshite-corpora/radio-plan.json" "$HOME/gobshite-corpora/radio/florrie-$(date -u +%Y%m%dT%H%M%SZ)"
```

The programme window may be at most four hours, with 10–30 second samples,
a 60–1800 second gap between attempts and at most 20 attempts per session.
The sampler stops on plan changes or after three failed captures. It does
not start outside the window. Captures are staged temporarily; receipts
outside the authorised time range are discarded. Network delays can affect
capture timing, and actual programme contents and live-stream delay still
need review. This is bounded foreground sampling, not round-the-clock
monitoring, voice identification, speech filtering or accent scoring.
Ctrl+C stops the session. Each retained clip has an immutable capture
receipt and a bootstrap provenance sidecar. Delete unwanted, non-speech
or unrelated samples from your local review store.

### Review radio samples and create training preparation manifests

Create a private editable review file from a single capture session or
a directory of sessions (at most two directory levels):

```sh
uv run --no-sync gobshite radio-review-init "$HOME/gobshite-corpora/radio" "$HOME/gobshite-corpora/radio/review.json"
```

The generated JSON lists verified audio paths, durations, receipt hashes,
source references and requested accent search targets. All decisions are
pending, labels unset, and training permission false. Listen to the actual
audio locally. For each suitable single-speaker clip, edit decision to
approved, set the reviewed label (including other-accent for negatives),
train/dev split, stable pseudonymous speaker_group, source_group, start_ms
and end_ms for a 3–10 second clean interval, reviewer, attribution_evidence
and rights_evidence, and explicitly confirm clean_speech_confirmed and
allow_training. Reuse consistent group aliases across sessions and splits;
never infer speaker identity from the audio. Reject uncertain clips,
music, adverts, overlapping speakers and unwanted content. The top-level
independence_evidence must describe actual speaker and source separation.
An approval is not automatic permission; use the actual training basis.

```sh
uv run --no-sync gobshite radio-review-export "$HOME/gobshite-corpora/radio" "$HOME/gobshite-corpora/radio/review.json" "$HOME/gobshite-corpora/radio/preparation.json"
uv run --no-sync gobshite accent-prepare "$HOME/gobshite-corpora/radio/preparation.json" "$HOME/gobshite-corpora/radio-prepared"
```

The exporter accepts only approved intervals, requires both a target and
other-accent examples, rechecks audio and receipt hashes, validates reviewed
ranges and invokes the existing preparation validator. It never changes the
original capture or initiates training. Partial datasets may export but the
full trainer coverage check still applies at preparation time. Outputs
must be new files directly inside the review root; the review file itself
is operator-editable and not a signed attestation. Qualified monitor
receipts can also enter this review workflow. This does not independently
authenticate the stated speaker grouping, rights or programme attribution.
Fixture tests are included; no live capture, training, or CI execution has
been performed in this change.


### Speech-filtered bootstrap and persistent multi-station sampling

A speech-only AudioSet AST gate can now discard samples dominated by music,
singing or non-speech without a fine-grained accent classifier. It scores
every part of the candidate WAV and retains only samples with sufficient
clean-speech coverage. A positive score is not proof of a single speaker,
regional accent or training permission. The default example thresholds
are unqualified engineering settings, not measured radio performance.

The upstream
[MIT AST model](https://huggingface.co/MIT/ast-finetuned-audioset-10-10-0.4593)
publishes a BSD-3-Clause safetensors checkpoint at revision
f826b80d28226b62986cc218e5cec390b1096902 (approximately 346 MB).
Review its model card and licence, then explicitly download only the
required files if suitable:

```sh
uv run --no-sync python -c 'from huggingface_hub import snapshot_download; print(snapshot_download("MIT/ast-finetuned-audioset-10-10-0.4593", revision="f826b80d28226b62986cc218e5cec390b1096902", allow_patterns=["config.json","preprocessor_config.json","model.safetensors"]))'
```

Create a private directory for your schedule and put the approved programme
plan JSON files described above in it. Save a speech.json configuration
there, replacing path with the actual absolute snapshot path returned by
the download:

```json
{
  "schema": "gobshite.radio-speech.v1",
  "path": "/absolute/path/to/local/AST/snapshot",
  "model_id": "MIT/ast-finetuned-audioset-10-10-0.4593",
  "revision": "f826b80d28226b62986cc218e5cec390b1096902",
  "window_seconds": 5,
  "speech_event_threshold": 0.5,
  "music_event_threshold": 0.25,
  "min_clean_fraction": 0.8
}
```

Test the model on an already permitted WAV using
radio-speech-score CONFIG WAV. Use radio-bootstrap PLAN OUTPUT
--speech-config CONFIG to filter a single session. Both require the local
model and FFmpeg, where applicable; neither downloads models automatically.

The scheduler uses a separate local process and a persistent SQLite ledger,
rather than blocking the interactive REST model worker. It loads the speech
model once, chooses among due approved programme windows, gives less-sampled
dialect targets priority, spaces connections to each station, and records
an attempt before connecting. It enforces per-plan attempt limits and a
global UTC-day cap, stops attempting a plan after three failures, and does
not replay an interrupted reservation. A rejected sample consumes budget
but its temporary audio is discarded. Every retained sample remains
unclassified and pending review.

Example commands, after creating actual authorised plans:

```sh
cd ~/Gobshite
uv run --no-sync gobshite radio-schedule-init "$HOME/radio-plans/schedule.json" "$HOME/radio-plans/speech.json" "$HOME/radio-plans/florrie.json" "$HOME/radio-plans/nova.json" --daily-limit 24
uv run --no-sync gobshite radio-schedule "$HOME/radio-plans/schedule.json" "$HOME/gobshite-corpora/radio-scheduler" --once
uv run --no-sync gobshite radio-schedule-status "$HOME/gobshite-corpora/radio-scheduler"
```

The inventory builder pins the reviewed plan and config hashes without
starting capture. Omit --once to keep the worker running, checking for due
plans every 15 seconds after each attempt. No automatic station discovery,
permission, recurring programme authorisation or start-up service is
installed. Programme windows expire; review new plans and restart with
a fresh inventory while retaining the existing state directory. An idle
worker does not record. Configuration edits require restart. A process
crash may leave a running reservation; stop all scheduler instances,
inspect their output, then explicitly use radio-schedule-recover STATE
--confirm-stopped to mark it interrupted (still counts against budget).
Do not recover while another worker is active.

The review root is STATE/captures. Existing radio-review-init and
radio-review-export commands work on that root. Keep capture files,
plans and receipts private; inspect and remove unwanted material.
No real stream, model inference, long-running service or training
qualification was exercised during this implementation.


### Shared StemLab speech classification

Both radio-speech-score (including scheduled bootstrap) and qualified
radio-acoustic-score now use stemlab.speech_events.SpeechEventClassifier
for AudioSet AST speech, music and singing evidence. The old JSON
configuration and local checkpoint remain usable. The independent
regional accent classifier stays in Gobshite, consuming the same
source-clock windows. There is no private AST fallback.

**Release dependency:** use official StemLab 1.18.2 or newer within
the supported major version. The `radio` extra includes both `speech-events`
and `speech` for the shared classifier and local ASR. On Jayne, for the full
research/training setup:

```sh
cd ~/Gobshite && git pull --ff-only
uv sync --extra local --extra train --extra asr --extra acoustic --extra hosted --extra radio
```

The updated acoustic qualification protocol binds StemLab's runtime
version in addition to the existing model and runtime evidence.
Regenerate qualification receipts; old receipts are not silently
accepted. The speech-only gate still produces pending review evidence,
not confirmed speech, accent or training rights. No actual inference
or released package verification has been performed in this change.


### Transcribe retained radio samples with StemLab

The local radio-transcribe command reuses Gobshite's existing StemLab
speech adapter and source-clock timing validator. It does not implement
a separate ASR model. It works with the released StemLab 1.18.1 speech
API independently of the newer speech-events release.

First generate a radio-review-init inventory as described above. Choose
only clips whose recording, transcription and local transcript retention
are permitted. Create a private transcription plan with the actual clip
paths and hashes from that inventory:

```json
{
  "schema": "gobshite.radio-transcription-plan.v1",
  "model": {
    "path": "/absolute/path/to/local/whisper-ct2-model",
    "model_id": "actual-model-id",
    "revision": "ACTUAL_IMMUTABLE_REVISION"
  },
  "device": "cpu",
  "vad_mode": "speech",
  "clips": [
    {
      "clip": "attempt-00000001/clip-0001",
      "audio_sha256": "ACTUAL_AUDIO_HASH",
      "receipt_sha256": "ACTUAL_CAPTURE_RECEIPT_HASH",
      "bootstrap_sha256": "ACTUAL_BOOTSTRAP_SIDECAR_HASH",
      "transcription_permission_evidence": "Actual permission to transcribe and retain this recording locally."
    }
  ]
}
```

Use null for bootstrap_sha256 on qualified monitor receipts without a
bootstrap sidecar. Supply a complete local CTranslate2 snapshot with
regular files, not links. The model and all capture hashes are checked,
and no model download occurs. Use CPU or CUDA explicitly. VAD mode speech
is the default example; full is an explicit alternative for material
where the speech mask is unsuitable. The existing adapter uses English
recognition and repetition-safe decoding.

```sh
uv run --no-sync gobshite radio-transcribe "$HOME/gobshite-corpora/radio-scheduler/captures" "$HOME/radio-plans/transcribe.json" "$HOME/gobshite-corpora/radio-transcripts" --limit 20
```

The output must be separate from the capture root and model snapshot.
Each successful clip yields a private JSON receipt containing the original
audio and capture binding, transcript, observed word intervals and confidence,
StemLab release, model fingerprint and quality flags. No temporary audio or
other ASR artifacts are retained after analysis. Repeat the same command
with the same plan and output to process another bounded batch; matching
receipt identities are skipped. Failed clips can be retried. Edited plans
produce different receipt identities. No exact on-air timing is inferred.

Transcripts are pending review, not authoritative dialect spellings,
speaker attribution or training pairs. Listen against the original audio,
especially when ASR normalises colloquial pronunciation. The existing
radio review and explicit training permission gates remain unchanged.
This is a resumable batch command, not an automatically started service.
No live radio ASR or model download was executed for this change.

### Held-out transcription evaluation

Create a separate, permissioned evaluation-only transcription plan with at least
30 clips and 10 independent speaker/source groups. Have a human listen and write
references before inspecting predictions; do not use these cases for fitting or
prompt selection. Store the private reference manifest outside the captures and
receipts. Its shape is:

```json
{
  "schema": "gobshite.radio-transcript-reference.v1",
  "plan_sha256": "<SHA-256 of the exact transcription plan>",
  "independence_evidence": "Describe how speakers and source groups were held out.",
  "cases": [
    {
      "audio_sha256": "<audio hash from the plan>",
      "reference": "A human-reviewed transcription of the whole clip.",
      "group": "speaker-or-source-group-01",
      "rights_evidence": "Record the actual permission for local evaluation."
    }
  ]
}
```

Include exactly one reference for every plan clip. Run `radio-transcribe` until
all receipts exist, then use:

```sh
uv run --no-sync gobshite radio-transcript-evaluate CAPTURE_ROOT PLAN_JSON RECEIPT_DIR REFERENCE_JSON NEW_REPORT_JSON --max-wer 0.25
```

The threshold is an example to choose before evaluation; it is not an established
accuracy standard. The command reports micro WER and equally group-weighted WER
using Unicode casefolding and punctuation-insensitive word tokens, without mapping
regional spellings to standard forms. It also reports segment timing presence,
word confidence counts and receipt quality flags, not timestamp accuracy. Missing
receipts, fewer than 30 scored clips/10 groups, mixed/fixture/unsupported StemLab
versions or either WER exceeding the threshold produce a non-passing report (exit
2). Invalid or tampered input fails instead of writing a report. Use a fresh report
filename for each evaluation. The summary contains counts and hashes, not reference
or hypothesis text. A pass describes only the operator-attested held-out set and
recorded runtime; it cannot establish regional authenticity or authorize training.

### Human-reviewed radio transcript intake

Use a **separate training-candidate plan**, never the held-out evaluation plan.
The following local-only commands bind the original ASR receipt and exact
source/model hashes. Supply each held-out plan with a repeated `--heldout-plan`
option; exact overlapping audio is refused even if it was renamed or put in
another plan. The operator must also attest speaker/source-group independence;
byte hashes cannot detect the same speaker or re-encoded recordings.

```sh
uv run --no-sync gobshite radio-transcript-review-init CAPTURE_ROOT TRAIN_PLAN RECEIPTS NEW_REVIEW_JSON --heldout-plan EVAL_PLAN
```

The manifest contains pending cases with immutable ASR text and receipt identity.
Listen to the entire clip. For approved rows fill in `corrected_transcript`,
`speaker`, `dialect`, `era`, `year` (or null), `register`, `material_kind`
(`conversation` or `interview`), `reviewer`, `attribution_evidence`,
`review_note`, `grant_id`, and set `whole_clip_confirmed` true and `decision`
to `approved`. Set the top-level `independence_evidence` to your documented
basis for separating this material from held-out speakers/source groups.
Leave ambiguous, multi-speaker, uncertain or unlicensed clips pending or rejected.
Do not edit the original ASR transcript, identities, or source key.

Each approved clip needs an existing registry certification for its confirmed
speaker/dialect and an active training grant for its exact `radio-<audio_sha256>`
source key; a station name or permission to listen/transcribe is insufficient.
Do not create a grant unless the source-specific rights are actually established.
Use the existing certified-contributor registry to create/manage certifications
and grants. No research-exception-only grant is accepted by this intake path.

```sh
uv run --no-sync gobshite radio-transcript-review-import CAPTURE_ROOT TRAIN_PLAN RECEIPTS REVIEW_JSON WORKSPACE/.gobshite/geezers.sqlite --heldout-plan EVAL_PLAN
```

Import validates all approved rows before registry writes and rechecks source
and receipt identity immediately before each write. At most 100 approved rows
per import; repeated identical rows are idempotent through the registry. A
partially interrupted import is not rolled back; resolve the error and rerun
unchanged rows. Original ASR word timestamps are not copied onto corrected text.
The registry records the receipt hash and human-review audit hash, then requires
its own normal attribution/rights/privacy approval and neutral-counterpart review.
Existing continuous learning intake applies only after those reviews. No command
here starts training or marks the source training-eligible. Progress and heartbeat
messages go to stderr; keep the review, receipts and registry private.

### Refresh a private radio transcript review queue

As more receipts finish in the **same pinned plan**, create a fresh successor
manifest without discarding previous decisions or corrections:

```sh
uv run --no-sync gobshite radio-transcript-review-refresh CAPTURE_ROOT TRAIN_PLAN RECEIPTS REVIEW_JSON NEXT_REVIEW_JSON --heldout-plan EVAL_PLAN
```

Repeat for each bounded ASR batch, using the most recent human-edited manifest
as input. The old file is never overwritten; do not refresh while editing it.
The command preserves all previous editable fields and independence evidence,
adds only newly completed receipts as pending, reports missing and decision
counts, and rejects any missing or changed previous receipt, mismatched model,
plan or held-out set, or changed prior evidence. A changed plan requires a new
review initialization; this command does not migrate decisions across plans.
Use the successor manifest with the normal import command. Its approval labels
are review decisions, not registry approval or training permission.

After actual registry approval, use the existing `gobshite training neutral-work`
queue and opt-in local automatic neutral-pair proposals described above. The
existing training intake transfers fully reviewed pairs to the pending journal;
refresh does not perform model inference, make proposals, or start training.

### Opt-in collection daemon review discovery

Create a private host-controlled JSON inventory using absolute paths (example
paths below must be replaced with the actual private local paths). Create the
receipt directory before enabling discovery. Set `review` to null until the
first human review manifest exists, then point it to the latest edited or
refreshed manifest. This monitor is off unless explicitly configured.

```json
{
  "schema": "gobshite.radio-review-queue-inventory.v1",
  "interval_seconds": 900,
  "plans": [
    {
      "id": "training-a",
      "root": "/home/operator/radio/captures",
      "plan": "/home/operator/radio-plans/train-a.json",
      "receipts": "/home/operator/radio/transcripts",
      "heldout": ["/home/operator/radio-plans/eval.json"],
      "review": null
    }
  ]
}
```

Set `GOBSHITE_RADIO_REVIEW_QUEUE` in the daemon's environment to the absolute
inventory path before starting the daemon (for a systemd user service, use its
private EnvironmentFile or a service drop-in and restart through the normal
service procedure). Example for a foreground Linux shell:

```sh
export GOBSHITE_RADIO_REVIEW_QUEUE="$HOME/radio-plans/review-queue.json"
uv run --no-sync gobshite serve --workspace "$HOME/Gobshite"
```

The daemon uses one dedicated read-only discovery worker, separate from feed
polling and model jobs. The minimum delay between scan cycles is 15 minutes
(allowed 900–86400 seconds), with at most eight explicit pinned plans. It reads
the inventory again each cycle. Every scan uses the manual review validator,
including held-out exclusion, current capture hashes, model fingerprint, exact
receipt identity and immutable previous decisions. Expect disk-intensive hashing;
no model weights are loaded, no network/model calls are made, and no review
manifest, capture, transcript or registry is changed.

Inspect the local counts-only snapshot (not a remote REST resource):

```sh
cat "$HOME/Gobshite/.gobshite/radio-review-queue.json"
```

It contains scan status, current phase, elapsed time, last-update timestamp,
next poll and per-plan counts for planned/completed/missing receipts, pending,
approved and rejected human review rows, new receipts and preserved rows.
`pending` includes newly discovered receipts not yet in a manifest. Follow
`next_action` using manual `radio-transcript-review-init` or `-refresh`, review,
and import commands. Approval counts are manifest decisions, not registry
approval, and may include previously imported clips. Plans can overlap each
other; counts are per-plan, not a deduplicated global corpus total. A failed
plan reports only the exception class; invalid inventory or an unwritable
status file is logged without replacing the prior snapshot. Check timestamps
for freshness. A daemon crash can leave a `scanning` snapshot; the next start
runs a new scan, not a replay of any import. Shutdown requests cancel at scan
phase boundaries; a current blocking file read may need to finish first.
Heartbeats occur every ten seconds while scanning. Disabling the environment
setting and restarting stops discovery; the last snapshot remains on disk.
No discovery result approves, imports, proposes a pair or starts training.

### Host-opt-in scheduled transcription

Enable bounded ASR only after recording, transcription and transcript retention
permission has been established for **every clip** in the existing plan. The
schedule accepts a single immutable plan per workspace; it does not discover
permissions or automatically create a plan. Use a local model snapshot and an
existing private receipt directory separate from captures, models and daemon
state. Keep the inventory outside `.gobshite`. Run `uv sync --extra radio` first.

Compute the exact plan hash and model fingerprint on the execution host (this
reads and hashes the local model files; it does not load weights):

```sh
uv run --no-sync python -c 'from pathlib import Path; from gobshite.geezer_media import file_hash; from gobshite.radio_acoustic import read_json; from gobshite.radio_transcription import model_files, model_fingerprint; import sys; p=Path(sys.argv[1]); c=read_json(p,limit=4*1024*1024); print(file_hash(p)); print(model_fingerprint(c,model_files(Path(c["model"]["path"]))))' /absolute/train-plan.json
```

Create a private schedule JSON file with actual absolute paths and the two hashes:

```json
{
  "schema": "gobshite.radio-asr-schedule.v1",
  "root": "/absolute/captures",
  "plan": "/absolute/train-plan.json",
  "receipts": "/absolute/transcripts",
  "plan_sha256": "<actual plan hash>",
  "model_fingerprint": "<actual model fingerprint>",
  "interval_seconds": 900,
  "batch_limit": 2,
  "timeout_seconds": 900,
  "min_free_bytes": 2147483648
}
```

Set `GOBSHITE_RADIO_ASR_SCHEDULE` to that absolute inventory filename in the
host service environment and restart the daemon. No remote API operation is
added. The daemon takes at most 1–5 clips per idle-worker batch, 15 minutes to
24 hours apart after completion; queued jobs already present take priority.
New ordinary jobs wait for the current batch, just as for other model work.
The resident model is unloaded, and an isolated child holds the same worker
lease as other resource-intensive jobs. Do not run manual ASR or another
workspace's GPU jobs concurrently. A local disk-space floor is checked before
launch and before each attempted clip (not a hard quota on temporary files).

Read `.gobshite/radio-asr-schedule.json` locally for the persistent reservation,
next due time, elapsed time, counts, disk free bytes, optional psutil CPU/RAM
and optional NVIDIA GPU telemetry from `nvidia-smi`. Missing telemetry is null,
not zero. NVIDIA metrics are host-wide, not a per-process VRAM attribution or
GPU admission guarantee. The device is pinned by the original plan. Heartbeats
are emitted every ten seconds while the child is active. The child requires a
released StemLab 1.18.2+ within major 1, no hosted fallback, and local weights;
only counts are retained from the child, not raw model output. Timeout (60–3600
seconds) stops only the owned child and blocks further scheduled attempts.

Valid completed receipts are reused. A failed clip or interrupted reservation
blocks further automatic batches; completion also stops this immutable schedule.
To recover or change a plan, first stop the daemon and confirm the worker has
exited. Inspect the receipts and resolve the error, then move the status file
to a new private archive filename before restarting with the reviewed inventory.

To discover newly permissioned recordings and generate immutable successor plans,
see [incremental radio ASR plan preparation](radio-plan-builder.md).

Do not remove worker locks or delete existing receipts. A timed-out or interrupted
child can leave scratch artifacts, which require local inspection. The scheduler
never approves speakers, imports data, or trains models; use the existing review
queue and human approval process. The actual radio ASR model and resource limits
must still be qualified on the execution host.


## Street interview discovery and native YouTube audio acquisition

The Billy Moore and Charles Veitch channel IDs are registered as research-only
publisher leads. The ordinary doctor/feed setup can discover their publications
after the operator approves public metadata access; no media is acquired by
enabling a feed. Their filming location is not an interviewee's accent label.

For a specific public non-live video with documented permission for download
and local retention, provision a recent trusted yt-dlp installation (including
locally installed YouTube JavaScript support where required), FFmpeg and
FFprobe. For example, use `uv tool install "yt-dlp[default]"` on the host;
install a supported JavaScript runtime separately if required. The acquisition
adapter does not install tools, fetch remote execution components, access
cookies or credentials, or bypass unavailable media. See the official
[yt-dlp README](https://github.com/yt-dlp/yt-dlp/blob/master/README.md).

Write a private, canonical absolute plan file, with a real approved video ID,
stable channel ID, expiry and SHA-256 of the documented download/retention
permission. This is an operator attestation, not an independent rights check.

```json
{
  "schema": "gobshite.youtube-audio-plan.v1",
  "video_id": "REPLACE_ID!",
  "channel_id": "UCu5UrSeeXBxjh6ik7Y2SUPA",
  "access_evidence_sha256": "REPLACE_WITH_ACTUAL_64_HEX_DIGEST",
  "expires_utc": "REPLACE_WITH_FUTURE_UTC_TIME",
  "max_duration_seconds": 3600,
  "max_encoded_bytes": 134217728,
  "allow_download": true
}
```

The placeholders are deliberately invalid until replaced. Run locally on the
collection host, not through an arbitrary-URL REST endpoint:

```sh
uv run python -m gobshite.youtube_audio --plan /private/video-plan.json \
  --plan-sha256 PLAN_CANONICAL_DIGEST --output /private/new-video-bundle
```

The command rechecks the plan and expiry during bounded tool execution,
preflights the exact public video and channel, downloads one direct HTTPS
audio-only format with yt-dlp, and rechecks the metadata. It retains the
original encoded audio, a PCM16 WAV decoded at the source's native rate and
channel count, and a private receipt linking the hashes, title, channel,
upload date, duration and launcher fingerprints. The scratch polling cap is
a soft in-flight bound; final encoded and decoded byte limits are strict.
Transient full metadata is removed. Native rates outside 24–96 kHz,
non-mono/stereo sources, live/private videos and changed selections are
rejected rather than converted or relabelled. No playlist expansion, login,
browser cookies or automatic training. Rejected acquisitions clean up their
new private directory. Keep the original and evidence private; the decoded
WAV may exceed the existing approved-media store's 128 MiB limit, so prepare
reviewed smaller native ranges before handing them to that store.

### Speaker-origin evidence

Use StemLab's locally produced diarization/transcript evidence to construct a
pinned source-clock turn inventory for the same WAV. The initial adapter
accepts ordered, non-overlapping anonymous cluster turns; it does not run
diarization or ASR itself, and no cluster is a persistent person identity.

```json
{
  "schema": "gobshite.street-interview-turns.v1",
  "receipt_sha256": "ACTUAL_ACQUISITION_RECEIPT_DIGEST",
  "wav_sha256": "ACTUAL_WAV_SHA256",
  "turns": [
    {"cluster": "cluster-host", "start_ms": 0, "end_ms": 1500, "text": "Where are you from?"},
    {"cluster": "cluster-guest", "start_ms": 1800, "end_ms": 2600, "text": "Liverpool."}
  ]
}
```

These are synthetic examples. Run the private origin-lead report:

```sh
uv run python -m gobshite.street_interviews \
  --receipt /private/new-video-bundle/receipt.json --receipt-sha256 RECEIPT_DIGEST \
  --turns /private/turns.json --turns-sha256 TURN_INVENTORY_DIGEST \
  --output /private/origin-leads.json
```

The report distinguishes a title-derived filming-location lead from explicit
first-person origin, birthplace, upbringing or residence statements. An
exact short place-name answer to a recognised origin question in the preceding
different-cluster turn (within five seconds) is also a lead. The initial
conservative locality vocabulary is not comprehensive. The report preserves
the question/answer source intervals, anonymous cluster and pinned transcript
inventory so reviewers can listen to the evidence. Unknown, ambiguous,
overlapping or distant exchanges must not be guessed. Self-report is stronger
context than a title but does not prove accent, identity, consent or training
eligibility. Verify adult voluntary participation and permission, exclude
incidental speakers, distress and coercive encounters, and review the actual
speech before certifying a dialect. The host-only commands do not automatically
download watched videos or import turn inventories into the training queue.


### Direct StemLab bridge for downloaded videos

The host-only bridge now automates the preparation of anonymous turn inventories
from a verified YouTube acquisition bundle. Provision the same local pinned
ASR and diarization models used by the scheduled speech-analysis worker.
Create a private configuration containing the existing `analysis.asr` and
`analysis.diarizer` settings (including their existing model fingerprints
and runtime version), plus:

```json
{
  "schema": "gobshite.youtube-stemlab-origin-config.v1",
  "device": "cpu",
  "asr": {"model": "/private/models/asr", "expected_fingerprint": "ACTUAL_ASR_SHA256"},
  "diarizer": {
    "segmentation": "/private/models/segmentation.onnx",
    "embedding": "/private/models/embedding.onnx",
    "segmentation_sha256": "ACTUAL_SEGMENTATION_SHA256",
    "embedding_sha256": "ACTUAL_EMBEDDING_SHA256",
    "runtime_version": "ACTUAL_RUNTIME_VERSION"
  }
}
```

Run with the exact acquisition receipt, still-active download/retention plan,
and pinned local analysis config:

```sh
uv run python -m gobshite.youtube_stemlab \
  --directory /private/video-bundle --receipt-sha256 RECEIPT_DIGEST \
  --plan /private/video-plan.json --plan-sha256 PLAN_DIGEST \
  --config /private/stemlab-config.json --config-sha256 CONFIG_DIGEST \
  --scratch /private/scratch --output /private/origin-analysis
```

All paths must be canonical and protected inputs, scratch and new outputs
must be separate. This processes at most thirty 20-second owned native cores
per invocation (with up to two seconds of context on each side), including
a short final core. If the manifest contains a non-null next_block, pass that
value as `--first-block` and use a different output directory. Original audio
and PCM hashes are rechecked, along with the permission expiry and config
pin. StemLab operates on separate analysis copies; the native WAV remains
unchanged.

Word-level timestamps are checked against the source clock and the shared
analysis input. Only in-core words at confidence >=0.8, away from block edges,
with continuous single-cluster diarization are used. Flagged ASR and unsafe
words break conversational chains. Groups are split at a speaker change or
a gap exceeding 750 ms. Each window has its own anonymous speaker labels;
the bridge does not match people across windows, even when the underlying
diarizer happens to reuse a label. This intentionally misses questions and
answers spanning core boundaries; review may recover them independently.
Every emitted chain includes its pinned turn inventory and review-only
origin leads. The exact observations, source frames, file digests, title
location lead and analysis config pin are retained privately. No auto
certification, training admission, person identification or media acquisition.

The isolated core grouping tests passed 10/10 with synthetic evidence.
Live model inference, complete repository integration, scheduled execution,
and actual reviewer validation remain outstanding. See E-SPEECH-047.


### Scheduled YouTube collection

Set `GOBSHITE_YOUTUBE_COLLECTION` in the existing daemon service to the
absolute path of an operator-owned private inventory, outside the workspace.
The inventory uses the same individually approved video plans and pinned
StemLab configurations as the local commands. This does not enable automatic
media acquisition from every feed entry; select and approve video plans first.

```json
{
  "schema": "gobshite.youtube-collection.v1",
  "scratch": "/private/youtube-scratch",
  "max_storage_bytes": 8589934592,
  "min_free_bytes": 1073741824,
  "interval_seconds": 60,
  "videos": [{
    "video_id": "REPLACE_ID!",
    "plan": "/private/video-plan.json",
    "plan_sha256": "ACTUAL_PLAN_DIGEST",
    "config": "/private/stemlab-config.json",
    "config_sha256": "ACTUAL_CONFIG_DIGEST"
  }]
}
```

Use actual approved video IDs and canonical JSON digests. The existing
serialized idle worker picks at most one acquisition or one 20-second
analysis core per scheduler tick, after ordinary queued jobs and the
existing radio/synthesis schedules. The current round-robin cursor and
poll cadence are in memory; per-video committed progress persists in
`.gobshite/youtube-collection/<video_id>/status.json` across restarts.
The same video cannot have multiple inventory entries or silently change
its bound plan/config. Each committed analysis manifest and block file is
verified before more work is scheduled. The acquisition adapter and
analysis bridge also recheck permission and input evidence. Shutdown is
checked during acquisition polling and at analysis boundaries; an ongoing
native inference call is not forcibly interrupted.

The private spool retains the acquired audio and per-core evidence; it is
not available through workspace file APIs. The scheduler counts all files
in the spool, including prior inventories and incomplete work, reserves
conservative worst-case bytes before a new operation and checks free disk
space, including scratch space for analysis. This is logical file-byte
accounting, not a filesystem quota; tool scratch growth is polled and other
processes may change available space. A budget shortage defers work rather
than deleting retained recordings. No automatic retention renewal or
deletion: manage expired permissions and retained source media explicitly.

A durable running reservation precedes any operation. If interrupted,
blocked or inconsistent, inspect the retained status and evidence locally;
the scheduler will not replay it automatically. Do not overwrite evidence
or reset the cursor to bypass a changed binding. After fully committed
operations, a daemon restart resumes the next unprocessed core without
another download. Inspect status files locally; no new REST control surface
is provided. The inventory is reread at the next tick; an in-flight
operation remains bound to its own permission/config files.

Regression tests use synthetic local audio and injected model outputs.
The isolated filesystem verification tests passed 9/9; full daemon and
repository tests and real YouTube/StemLab processing remain unverified.
See E-SPEECH-048.


### Street-interview discovery worklist

The existing enabled regional YouTube feed watches now retain the latest
bounded title snapshot for channel-validated creator-interview entries.
Other feed consumers retain their previous metadata contract. No titles
are imported from local attributed manifests into this discovery table.
The migration is additive; existing publication references are retained
and titles for older episodes become available if those entries appear
again in a monitored feed. At most 10,000 title rows are retained.

Request the authenticated read-only worklist:

```text
GET /v1/geezers/intake/regional/street-interviews?limit=50
```

The worklist scans at most 2,000 recent title entries from enabled watches,
reports truncation, deduplicates by video ID and omits videos already in
the approved collection inventory or private collection spool. A
conservative place-name prefix is a candidate filming location only.
Unrecognised titles remain discoverable.

For coverage-aware ordering, set `GOBSHITE_YOUTUBE_PRIORITY` to an absolute
private JSON file outside the workspace containing:

```json
{
  "schema": "gobshite.street-interview-priority.v1",
  "coverage": "/private/current-research-coverage.json",
  "coverage_sha256": "ACTUAL_CANONICAL_REPORT_DIGEST",
  "observed_utc": "ACTUAL_UTC_SNAPSHOT_TIME",
  "target_seconds": {"north-west": 3600, "scotland": 3600, "yorkshire": 3600}
}
```

The target values are examples, not empirically justified thresholds.
Use a complete research corpus coverage snapshot with a single qualification
and its actual generation time. The priority configuration is read on
request. A missing, stale (over seven days old), future-dated, invalid
or incomplete snapshot falls back to location and publication-date
ordering; no missing count becomes zero. Relative shortfall is
max(0, 1 - approved_seconds / target_seconds). Positive measured
shortfalls rank ahead of located but unmeasured leads, then covered
locations, then unknown titles. Within a tier the most recent
publication takes precedence after the shortfall score. These are
geographic search buckets, not speaker identities or accent labels.
The report authorises neither downloads nor training. Explicit video
plans remain necessary for scheduled acquisition.

Five isolated ranking/coverage tests passed; feed persistence and REST
regressions are included but not yet executed in a full checkout.
See E-SPEECH-049.


### Automatic approved-corpus feedback

When the host already runs `GOBSHITE_SYNTHESIS_COLLECTION_PLAN` with its
research corpus binding, the street-interview worklist automatically consumes
the existing atomic private collection-coverage report. There is no additional
corpus scan, model invocation or database write on the REST request thread.
The report must match the current collection plan digest and qualification,
include profile and target provenance, contain complete unmixed approved
coverage, and be no more than seven days old. Missing, stale, incomplete or
invalid feedback leaves the affected priorities unknown. Older controller
reports without the new profile digest require a normal controller refresh.

The default discovery heuristic is 3,600 seconds of approved speech per
geographic region. It is separate from pending-buffer targets and is not a
validated scientific sampling target. Regions absent from the measured corpus
report stay unknown. Changes in approvals and revocations affect ordering
after the next successful controller refresh, not immediately when a corpus
row changes. An explicitly configured `GOBSHITE_YOUTUBE_PRIORITY` snapshot
overrides the automatic source; invalid explicit snapshots do not silently
fall back. The worklist identifies the coverage source and retains the digest
of the exact aggregate report used for its priorities.

The isolated filesystem and ranking exercise passed 17/17 tests using
synthetic aggregate reports and substituted loader/title helpers. No actual
corpus refresh, full daemon integration or real collection yield was measured.
See E-SPEECH-050.


### Expanded interview leads and conversational origin grammar

The catalogue adds Easy English (Brighton and other cities), The Central
Club (South Wales), TalkNorwichCity (Norfolk football discussions and
interviews) and Belfast Live (local-news vox pops). These are verified
public channel identifiers and research-only discovery leads, not confirmed
speaker origins or permissions. Existing feed setup can include their
channel feeds. The usual metadata approval and explicit video plans apply.

Origin reports now identify the `bounded-conversational-origin-v2`
extractor policy. Examples include "Originally, I'm from Liverpool",
"I was born and bred in Dundee" (birthplace and upbringing), and
"Leeds, but I live in Manchester now" after an appropriate origin question.
The parser accepts at most three complete coordinated clauses with an
explicit first-person subject after the first clause. All clauses must
match the bounded grammar. Only a short answer inherits the role and
interval of the immediately preceding different-cluster open question.
The full utterance interval remains the review evidence for every claim.
A question such as "I'm from Hull?" is not treated as an affirmation.
Ambiguous or unrecognised utterances stay unresolved. This deliberately
does not infer origins from relatives, quoted statements, a filming
location or a leading yes/no question. Prior reports retain their
original digests; do not rewrite them.

The isolated grammar exercise passed 25/25 using normalized synthetic
inputs and a reduced place index. Full receipt/turn integration and
catalogue tests have been added but not run against a complete checkout.
See E-SPEECH-051.


### Origin-guided native speaker candidates

New analysis block records contain a `speaker_candidates` object. This
prioritises complete 3–20 second turns with confident in-core ASR words
and continuous single-cluster activity across the entire native frame
interval, including the gaps between words. The same whole-turn check
also rejects contaminated origin utterances before origin extraction.
Candidates inherit origin claims only from the same anonymous cluster in
the same uninterrupted analysis chain. Rounded millisecond times are
mapped back to unique exact ASR word-frame boundaries; ambiguous mappings
are rejected. No waveform is resampled or copied to a new clip store.

Origin and upbringing evidence rank ahead of birthplace and residence.
Multiple distinct strongest places remain visible as contextual ambiguity,
not a choice of dialect. Unambiguous candidates rank first; within an
evidence tier, ordinary turns rank before the origin-claim utterance, and
longer turns rank before shorter turns. Each proposal retains exact native
frames, PCM and block hashes, turn and origin-report digests and the
supporting claims. These are review leads, not acoustic qualification,
speaker identification, consent, training eligibility or a verified accent.
Claims and candidates do not cross analysis chains or block boundaries.
Older analysis records remain unchanged; the new field is additive and
present only in newly generated records.

Isolated candidate tests using synthetic PCM passed 11/11. Full bridge
regressions for intervening speakers and claim propagation were added
but not executed in a complete checkout. See E-SPEECH-052.


### Automatic candidate-local acoustic evidence

New YouTube analysis blocks include a `candidate_acoustics` record alongside
the speaker proposals. Every proposed range is reconstructed from its exact
native PCM frames and hash, then measured independently using the existing
native waveform and spectral diagnostics. Do not reuse whole-core metrics
as clip-local measurements. At most six disjoint candidates can fit inside
a 20-second owned core; no additional native audio is retained by this step.

Where models have been provisioned, add the following to the pinned
YouTube StemLab analysis configuration:

```json
{
  "candidate_analysis": {
    "quality": {
      "model_path": "/private/models/dnsmos.onnx",
      "model_sha256": "ACTUAL_MODEL_DIGEST",
      "runtime_version": "ACTUAL_ONNXRUNTIME_VERSION"
    },
    "accent": {
      "config": "/private/radio-acoustic.json",
      "expected_fingerprint": "ACTUAL_ACOUSTIC_SCORER_FINGERPRINT"
    }
  }
}
```

Either provisioned model entry may be supplied independently; absent entries
produce explicit not-configured statuses. The waveform diagnostics always
run. The quality adapter is the existing pinned StemLab DNSMOS P.835
adapter; insufficient model context remains an explicit non-estimate.
The accent adapter is the existing radio acoustic scorer (StemLab speech
event screening and a local pinned accent model). Only an exact supported
dialect label associated with a single strongest origin/upbringing/birthplace
lead is queried. Ambiguous, unsupported and residence-only evidence is
not scored against an inferred regional label. This is a targeted
hypothesis score, not independent accent verification. No qualification
threshold is assumed. The classifier operates on a temporary 16 kHz mono
analysis copy; original stereo/native PCM and evidence are unchanged.
Both adapters retain model and source provenance. Each candidate remains
pending review, with acoustic_qualified and training_authorized false.

The daemon invokes this step in its existing bounded analysis operation.
Models load lazily once per analysis invocation when candidates exist;
this can increase runtime and memory usage. No model downloads or remote
inference are performed. The existing output and scratch budgets still
apply. Adding model configuration changes its pin: use the new config
for new approved video inventories and do not silently rebind already
committed or blocked video records.

Twelve isolated synthetic contract tests passed, including real FFmpeg
conversion of a 24 kHz stereo candidate to 16 kHz mono and checking that
temporary files are cleaned. Upstream model and observation objects were
substituted. Full repository, shared waveform and model provisioning
integration tests remain unexecuted; no real quality or accent inference
was measured. See E-SPEECH-053.


### Native YouTube review and pending corpus handoff

The host-only `gobshite.youtube_corpus_review` module supports three
operations on a committed scheduled candidate. All operations re-open the
pinned collection status, acquisition bundle, native block, candidate proposal
and candidate acoustic evidence. Select a candidate by the canonical digest
of its row in `speaker_candidates.rows` (in the committed block JSON) and
supply the canonical digest of the current `status.json`. Use the original
approved acquisition plan and StemLab config. Older analysis blocks without
candidate-local evidence are not eligible for this handoff.

```sh
uv run python -m gobshite.youtube_corpus_review prepare \
  --directory /workspace/.gobshite/youtube-collection/VIDEO_ID \
  --plan /private/video-plan.json --config /private/stemlab-config.json \
  --status-sha256 STATUS_DIGEST --block-index 0 \
  --candidate-sha256 CANDIDATE_DIGEST --output /private/new-review-bundle
```

This produces a native-rate `candidate.wav` listening copy and private
`review-evidence.json`. It preserves the acquisition receipt, origin claim
source-clock intervals, publisher title, exact PCM range, and model evidence
without describing a claim outside the candidate as a clip-local annotation.
It does not decide whether the speaker has the claimed accent. Copy only
approved recordings into protected storage with appropriate retention rights.

For full analysis, provision a canonical JSON configuration with schema
`gobshite.youtube-candidate-full-analysis.v1`, device, event_config,
event_config_sha256, event_model_fingerprint and the exact existing full
`analysis` provider settings from the synthesis discovery configuration
(ASR, diarizer, quality, phones, lexicon and runtime pins). The radio grant
and schedule are not reused as YouTube permissions. Stop the workspace
daemon before running this manual resource-intensive operation; it acquires
the daemon and worker leases to avoid concurrent inference.

```sh
uv run python -m gobshite.youtube_corpus_review analyse \
  --directory /workspace/.gobshite/youtube-collection/VIDEO_ID \
  --plan /private/video-plan.json --config /private/stemlab-config.json \
  --status-sha256 STATUS_DIGEST --block-index 0 \
  --candidate-sha256 CANDIDATE_DIGEST \
  --full-config /private/full-analysis.json --full-config-sha256 FULL_CONFIG_DIGEST \
  --scratch /private/scratch --output /private/candidate-observation.json
```

This runs the existing shared full acoustic analysis providers on the exact
candidate PCM, including speech/music, diarization, phonetic and pitch
observations. This is model evidence, not independently reviewed alignment.
Use the ordinary reviewed extraction contract to author the review JSON
against that observation, including independent alignment/quality evidence,
source-clock turns, reviewed word/phone intervals and quality intervals.
Do not convert raw model hypotheses into reviewed facts.

An operator must separately establish an existing research-corpus grant for
the exact candidate PCM hash, actual acquisition receipt digest and reviewed
source group/speaker, with documented research basis and consent. Use a
passing independent qualification report for the extraction pipeline, not a
targeted accent score. The original video PCM, parent block PCM, candidate
PCM and source group are checked against held-out qualification evidence.

```sh
uv run python -m gobshite.youtube_corpus_review stage \
  --directory /workspace/.gobshite/youtube-collection/VIDEO_ID \
  --plan /private/video-plan.json --config /private/stemlab-config.json \
  --status-sha256 STATUS_DIGEST --block-index 0 --candidate-sha256 CANDIDATE_DIGEST \
  --corpus /private/research.sqlite --observation /private/candidate-observation.json \
  --observation-sha256 OBSERVATION_DIGEST --review /private/independent-review.json \
  --review-sha256 REVIEW_DIGEST --pipeline-sha256 PIPELINE_DIGEST \
  --qualification /private/qualification.json --qualification-sha256 QUALIFICATION_DIGEST \
  --group-sha256 GROUP_DIGEST --grant-id EXISTING_GRANT_ID
```

All placeholders are intentional. The local command delegates to the
existing research corpus pending-stage API. It neither creates grants nor
approves, exports or trains on the resulting clips. Final human review,
current grant checks and SonicMoves export/revalidation remain mandatory.
The original collection artifacts stay unchanged. If collection advances
during a handoff, obtain a fresh committed status pin and verify the same
candidate again; do not edit old evidence. Keep output, scratch and research
registry outside the daemon workspace, source bundle and protected inputs.
The full-analysis output is atomic/no-clobber.

Twelve isolated context/path/delegation tests passed; the repository also
contains a synthetic committed-acquisition-to-pending integration test, not
yet executed in a complete checkout. No real model inference, reviewed
participant clips or corpus admissions were measured. See E-SPEECH-054.


### Scheduled review preparation and exact decoded source positions

Add a `full_analysis` binding to the existing approved YouTube collection
inventory when the full StemLab analysis models are provisioned:

```json
"full_analysis": {
  "config": "/private/full-analysis.json",
  "config_sha256": "ACTUAL_FULL_CONFIG_DIGEST"
}
```

The configuration is the same pinned full-analysis document used by the
manual review command. It remains outside the workspace and scratch.
The serialized daemon worker alternates opportunities for one review
preparation and ordinary collection. It scans one video's committed block
per review opportunity and ranks that block's candidates by unambiguous
origin context, evidence tier, ordinary speech and duration. No models
are loaded if there is no eligible candidate. Review artifacts are stored
under the private state tree
`.gobshite/youtube-collection/review-queue/<stable-item-id>/`:
`candidate.wav`, `review-evidence.json`, `observation.json` and
`status.json`. The listening copy is native PCM. It counts against the
same logical storage budget; preparation reserves worst-case storage and
checks scratch/free space. A running or blocked reservation is never
silently retried, and a changed analysis pin cannot replace an existing
candidate review. Stop checks run at model-analysis boundaries.

Inspect the private worklist with:

```sh
uv run python -m gobshite.youtube_review_queue \
  --state /workspace/.gobshite --inventory /private/youtube-collection.json --limit 50
```

The worklist scans at most 128 item directories and budgets 256 MiB of
review asset bytes (source-progress verification is additional I/O).
It reports truncation and sorts the verified subset. It omits expired
plans and inactive inventories, verifies source and asset bindings,
and returns the current source status digest, candidate digest, block
index, observation digest and source position, not transcript text.
Open the local private item files for independent listening and alignment/
quality review, then use the existing pending-stage command and active
grant. This is a preparation queue, not a human-decision journal; completing
a review or staging a clip does not yet remove its preparation record.
There is no new remote API or automated approval.

The receipt for newly acquired videos now retains FFprobe's audio stream
time base, start PTS, start time and duration (plus container start and
duration). Unknown timing is represented by null, including in old
receipts that lack these fields. Exact clip timestamps are stored as
rational native frames/sample rate on the full decoded WAV clock, with
floor/ceiling millisecond bounds. The review record provides an approximate
whole-second YouTube seek URL. A separate final-clip-source-position claim
is produced for the actual retained range at pending staging, so review
trimming cannot leave a misleading start/end timestamp. Original candidate
positions remain intact. These fields do **not** establish exact original
video playback alignment: audio-only container timestamps, codec delay,
edits and presentation clock offsets may differ from the decoded clock.
The original-video offset remains null and alignment verification false.
No prior immutable acquisition or corpus record is rewritten.

The isolated source-clock and reservation tests passed 28/28, including
real FFprobe of synthetic Opus/WebM and AAC/M4A audio. Full daemon and
committed-candidate integration tests remain unexecuted. See E-SPEECH-055.


### Auditing local audio presentation timestamps

For an existing permitted acquisition, the new local audit can verify how
the retained native PCM samples map to the FFmpeg audio presentation clock,
without downloading anything again:

```sh
uv run python -m gobshite.youtube_presentation_clock \
  --directory /workspace/.gobshite/youtube-collection/VIDEO_ID/acquisition \
  --plan /private/video-plan.json --plan-sha256 PLAN_DIGEST \
  --receipt-sha256 RECEIPT_DIGEST \
  --scratch /private/scratch --output /private/presentation-map.json
```

Use canonical paths to private storage outside the daemon workspace and
an active original acquisition plan. The command verifies the original
acquisition bundle, re-decodes the retained encoded audio locally with
FFmpeg using copyts, signed 16-bit packed PCM and a 1/sample-rate filter
time base, and hashes the re-decoded PCM with SHA-256. Every logged
decoded frame must also agree with the corresponding retained WAV
samples, using the filter's Adler-32 checksum and sample count. It checks
the acquisition bundle and permission again before publishing a new
single-document report. The temporary decoder log and hash are deleted.
The original acquisition and corpus records are not changed.

Contiguous native frames with a constant presentation offset are grouped
into exact integer-sample-clock segments. The `project` helper accepts
a pinned report and receipt plus a native half-open frame range and
returns rational presentation intervals. A clip crossing a discontinuity
returns multiple intervals, not a fictitious continuous offset. Unknown
PTS, changed PCM, malformed frames or excessive discontinuities are
rejected. The log polling cap is a soft in-flight bound; the audit also
limits the number of retained map segments.

This verifies the local decoded audio presentation clock on the chosen
FFmpeg runtime, **not** the original YouTube playback clock. Decoder
timestamp rescaling, codec priming, discontinuities and differences between
the independently delivered audio and video streams prevent us from
asserting that these are exact player seek times. The original playback
alignment flag remains false. The audit is currently an explicit host
command, not automatically scheduled or attached to review/export records.

Synthetic 48 kHz Opus/WebM and AAC/M4A fixtures both began at decoded
presentation sample zero, despite different encoded start timestamps.
A separate synthetic PCM/Matroska fixture with a nominal 250 ms gap
produced three constant-offset segments. Sixteen isolated regression
tests passed using real FFmpeg decoding; no YouTube media or playback
alignment was measured. See E-SPEECH-056.


### Automatic presentation timing lineage

New acquisitions automatically attempt the local presentation-clock audit
before committing their receipt, using the same pinned FFmpeg launcher
as the original decode. The audit verifies full PCM SHA-256 both for
the re-decode and while reading the retained WAV frame ranges. Its map
is embedded in the acquisition receipt with its own digest and a binding
to the receipt before the audit field is added, avoiding circular hashes.
The scheduler includes the audit's maximum temporary log size in its
acquisition storage reservation. No additional network download occurs.

An unsupported or failed local audit is recorded as unavailable with a
bounded error class, rather than guessed timestamps; cancelled or
unauthorised work still aborts. Acquisition media are rehashed before
commit. On reopening a new receipt, the embedded timing map or failure
binding is validated. Older receipts without this field remain readable.

Candidate review records and the final retained corpus context now
include local_presentation in the existing source-position claim where
the acquisition contains audit evidence. Verified runs are compact
integer triples [native_start, native_end_exclusive, presentation_start]
on the native sample-rate clock; divide presentation sample counts by
sample_rate for rational seconds. The final clip intersects these runs
with the retained PCM range, including any discontinuities. More than
512 runs in a clip produce an explicit range-limit status with the map
digest; no continuous time range is invented. A failed audit remains
unavailable after trimming. Original proposal boundaries remain intact.
The existing SonicMoves context export carries the final source-position
claim without changing prior immutable exports. This is local audio
presentation timing, not verified original YouTube player alignment;
the original-video alignment flag remains false.

Thirty isolated tests passed using real FFmpeg for synthetic media,
including agreement between directly projected and trimmed timing
ranges. Full acquisition, daemon and export integration tests were
added or updated but have not been executed in a complete checkout.
See E-SPEECH-057.


### Persistent review decisions and web control panel

The host review worklist now accepts `--after ITEM_ID`. Follow the
returned next_after value until null; each bounded page is ranked
within its verified subset. Restart listing to discover newly added
IDs before the previous cursor. Terminal dispositions are omitted.
The prepared_sha256 field binds the exact prepared status.

Submit an explicitly authorised local decision using
`--decision /private/decision.json --decision-sha256 DIGEST` in place
of list options. The JSON contains item, prepared_pin, action,
evidence_pin, and either reason (dismiss) or stage_inputs (stage).
Staging inputs contain corpus, review, review_sha256, pipeline_sha256,
qualification, qualification_sha256, group_sha256 and grant_id.
All inputs are host-local; these CLI paths must not be accepted
directly from a web browser. Staging reuses the prepared observation,
checks current source permission and delegates to ordinary pending
research corpus admission. Dismissal preserves the audio.

The private SQLite disposition journal reserves an immutable intent
before the separate corpus transaction. Identical retries return the
historical receipt after success. An uncertain failure can only be
retried with identical inputs; inspect the retained intent and corpus
before any manual reconciliation. A successful empty stage leaves
the item open. A disposition does not approve, export or train.
No storage reclamation or automatic revocation is performed.

The graphical interface will be a Next.js control panel, not Tkinter.
See [the architecture plan](nextjs-review-control-panel.md). No
frontend or authenticated HTTP endpoints are implemented in this
increment. Twelve isolated SQLite regression tests passed using the
exact journal module and a substituted corpus operation. See
E-SPEECH-058.


### Initial Next.js review panel

The separate control-panel application provides a local authenticated
read-only queue and evidence inspector, native waveform and authorized
listening audio. It reuses the existing committed review queue and
Python validation, with no remote shell, filesystem browsing, grants
or training actions. See [setup and qualification](nextjs-review-control-panel.md).
The Node-side contract suite passed 16/16; frontend runtime and full
Python integration remain unverified. See E-SPEECH-059.


### Broader street-interview discovery (1 January 2027)

The existing enabled YouTube metadata watches and origin-analysis bridge
now share an expanded vocabulary of 152 place names (previously 87)
across all 12 geographic discovery buckets. No new setting is needed.
In addition to a delimited place prefix, the bounded title parser accepts
explicit interview, vox-pop, walking and conversation-location patterns,
including speaking to or asking people in a named place. This recovers
metadata leads in the style of Easy English's Brighton interviews that
previously lacked a usable geographic prefix. Known multi-place lists,
conflicting explicit locations, football match names, unsupported
continuations, and explicitly speculative or negative activities abstain.
This is a conservative lexical heuristic, not a general geocoder;
ambiguous names, sarcasm, other languages and arbitrary phrasing remain
limitations. A place in a title never certifies the recording location,
speaker origin, dialect or consent.

The expanded vocabulary also supports the existing complete-clause
self-reported origin grammar. The new report identifies
bounded-conversational-origin-v3 and bounded-filming-location-v2.
Existing immutable origin/acquisition reports are not rewritten.
Worklist ranking automatically applies the existing approved-duration
shortfalls to recognized new locality leads; unknown locations remain
discoverable, and existing exclusions and video deduplication remain.
No change to the collection planner's authorization or recording gates.

The Magpie Channel TV (Newcastle-focused fan interviews) and John Sinclair
TV (travelling football interviews) are additional publisher-verified
metadata leads, not licensed training sources. Both are available through
the existing feed setup preview; no watch is enabled or video plan
created automatically. A match title, a team affiliation or a publisher
location is not a speaker origin. Prioritize voluntary adult
conversations; exclude crowd/incidental speech, distress and unsafe
acquisition conditions. The new leads increase catalogue opportunity,
not measured audio yield or independent-speaker diversity.

38 isolated Python cases passed using the exact copied parser and
worklist ranking slices and the new test file. The full feed-setup
regression and actual publisher feed/acquisition execution remain
unverified. See E-SPEECH-085.


### Bounded historical YouTube catalogue discovery

RSS watches expose only a recent publication window. The existing regional
daemon now automatically schedules metadata-only channel catalogue refreshes
after ordinary feed polling and model-job scheduling, when the host has
explicitly extended a creator-interview feed's metadata permission. In the
existing private `GOBSHITE_REGIONAL_FEEDS` inventory, add
`"archive_metadata": true` to each already approved, exact YouTube channel
feed entry for which the operator authorizes historical listing. No new
environment variable or separate worker is required. Older inventory
entries remain RSS-only. Removing the field, setting it false, disabling
the watch or removing its approval hides the corresponding historical
snapshot from the worklist. This permission is not download, recording,
retention of media, or training permission.

Each scan uses the installed trusted yt-dlp against the exact channel's
`/videos` tab with flat-playlist, simulate and skip-download, selecting
up to 500 positions per scan. No login, cookies, plugin directories, remote components,
per-video metadata extraction or media downloads. One scan attempt globally
per 15 minutes and one attempt per watch per day are reserved durably in
the existing private SQLite registry. The subprocess deadline is 120 seconds,
the temporary JSON budget is 8 MiB (soft in-flight limit, strict final
JSON size), and raw temporary data are removed. No new model is loaded.
The scheduler rechecks current host approval, catalogue channel binding,
watch state and shutdown during acquisition and before committing. Failed
refreshes retain the last successful metadata snapshot and retry no sooner
than the normal daily cadence. An interrupted reservation consumes its
attempt window. Status exposes counts of stored archive metadata and scan
outcomes; no raw downloader output is retained.

The separate historical table stores only exact video IDs, bound channel,
bounded title, catalogue position and observation time, capped at 10,000
rows. Successful scans atomically insert new video IDs and refresh previously
observed IDs for the same watch; failure or quota exhaustion does not destroy
previous leads unless the successful transaction rebalances capacity. The
10,000-row global cap is shared across approved channel IDs. When candidate
rows exceed it, selection interleaves distinct video IDs across channels,
then redundant watch observations, then inactive observations using spare
capacity. Within each channel the selector interleaves title-derived location
buckets, with unknown last and previously stored IDs first within a bucket.
At capacity the cursor still advances; the worker reports omitted scan leads
in `capacity_skipped` and displaced stored metadata in `capacity_evicted`,
and records `ok:capacity` for either. These counts can overlap when a
previously stored ID is present in the current scan and displaced. The cap
and selection are atomic. No recordings or approved corpus entries are removed. A changed channel clears obsolete watch observations. Explicitly
unavailable, live, private, wrong-channel and malformed entries are
excluded. Missing entry-level uploader or availability fields remain
unverified; membership in the exact channel tab does not establish actual
video ownership or public availability. The existing single-video plan
and acquisition preflight must still verify these independently.
The flat listing's publication date is deliberately null rather than
inventing a timestamp from scan time or using approximate upload dates.

The existing authenticated street-interview worklist merges dated RSS and
undated historical metadata, ranks up to 2,000 RSS observations and the complete bounded historical
inventory (up to 10,000 rows) before selecting the requested worklist size,
and deduplicates by video ID (dated RSS wins). The existing locality and approved-duration
coverage priority tiers remain primary; dated entries precede undated
entries within the same score. Existing collection inventory/spool
exclusions still apply. Historical rows include `metadata_source:
"channel-catalogue"` and `catalogue_position`. A persisted channel-bound cursor rotates through listing positions 1–5000, with a stride of 450 and 50-position overlap. The cursor advances only after a successful transaction, wraps after a short page or the maximum position, and restarts at position 1 on channel change. A deeper empty listing retains the preceding snapshot and resets the cursor. Observations are cumulative within the shared storage cap; a missing ID in a later window does not establish removal, continued public availability, or current ownership. The observation timestamp records the last accepted listing appearance, not a publication date. Explicit per-video eligibility must be rechecked before acquisition. Moving catalogue positions and partial listings can cause omissions or repeated observations, so this is not exhaustive or exact chronological pagination. Actual collection yield remains unmeasured.

50 isolated Python tests passed (12 catalogue tests and 38 title/coverage
regressions). No live yt-dlp catalogue call or full daemon integration was
executed here; see E-SPEECH-086. The source interfaces and flat-listing
limitations are documented in the yt-dlp project README and extractor
implementation.

Deeper windows require explicit increasing integer upstream playlist indices within the requested range; first-window entries may fall back to ordinal positions. The bounded worklist interleaves watch/depth bands so older leads can reach ranking. Successful transactions record the last requested window and traversal reset counts separately from the existing channel-bound cursor. The newer shared coverage-aware capacity policy replaces the parallel proposal's fixed 2,000-per-watch cap and oldest-first eviction. The combined branch has not been run locally.

Rotation regression fixtures cover window bounds, absolute listing positions, restart, retry, empty-page wrap and channel binding. Full execution was unavailable in this development environment; see E-SPEECH-087. The preceding test counts refer to the original implementation, not the rotation change.

Cumulative discovery regression fixtures cover distinct IDs across windows, refreshed duplicate observations, cap handling, obsolete channel rows, and priority ranking past the former 2,000-observation limit. They were not executed locally (checkout DNS failure). See E-SPEECH-088. That implementation used first-come capacity; the subsequent fair selector supersedes it.

Fair capacity selection is enabled automatically for existing approved watches; no new configuration or media access. It balances publisher channels and geographic title leads, not measured dialect or speaker diversity. Small caps can favor lexically earlier channel/bucket IDs; older observations win ties and can remain stale. New channel or geographic bucket leads can displace lower-priority metadata only on successful scans under capacity pressure. Five isolated exact-blob policy tests passed; full SQLite/daemon integration and real yield are unverified. See E-SPEECH-089.

### Coverage-weighted historical capacity

When a successful metadata scan would exceed the shared cap, the capacity selector now reads the same validated approved-duration feedback used by the street-interview worklist. Explicit pinned overrides and the automatic collection controller snapshot follow the existing freshness, qualification and completeness checks. No corpus rescan, model call or additional configuration is required. Within each channel a represented geographic bucket receives one base slot per round plus `ceil(3 × fractional approved-duration shortfall)` extra slots, for a maximum of four. Base slots precede extras; larger measured shortfalls precede smaller ones, then unmeasured known locations, satisfied regions and unknown locations. Channels still interleave equally while they have distinct candidates; old IDs precede new IDs within a bucket. Invalid, stale or absent feedback uses ordinary unweighted regional balancing, not an assumed zero-duration corpus. This heuristic applies only under capacity pressure, not as an unconditional purge when feedback changes. The private SQLite policy record stores the last successful scan's feedback status and snapshot digest (if applied); the regional status endpoint exposes aggregate `archive_capacity_coverage_counts`. It does not publish transcripts or change approval gates. The default automatic target remains 3600 approved seconds per geographic bucket; explicit targets follow the existing policy. These are geographic leads, not verified dialect coverage. Eight isolated exact-blob selector tests passed; the new pinned-feedback integration fixture and full daemon suite remain unexecuted locally. See E-SPEECH-090.

### Yield-aware historical discovery scheduling

The existing daily per-watch and 15-minute global attempt limits are unchanged. When multiple approved watches are due, the worker now considers their bounded local discovery history. A successful scan counts distinct video IDs with recognized geographic title leads that were absent from the retained inventory of that exact channel (including other watches), before capacity selection. This is a novel-metadata count per scan, not independent speaker, approved clip, duration or training yield. Evicted metadata can count again on rediscovery; publication dates and actual speaker origins remain unverified. The first successful scan initializes a score in thousandths of a lead; subsequent successes use a 3/4 previous, 1/4 newest exponential moving average rounded to an integer. Failures do not count as zero-yield successes; a changed channel binding invalidates prior history for scheduling and resets it on success. All updates are atomic with the scan transaction.

Watches overdue by at least 24 hours take precedence in oldest-due order. Then the worker explores watches with no current-channel history, fewer than two successful samples or last successful observation more than seven days old (or future-dated). Otherwise the highest score wins, with oldest due and watch ID tie breakers. This is priority among due watches, not a guaranteed daily service level; the global cap and idle worker availability still bound throughput. No extra network calls, recording rights or model jobs are introduced. `archive_yield_watch_count` and `archive_yield_last_new_located` in regional status count all stored watch histories and sum their respective last successful scan counts, including inactive or stale histories; neither is a count of unique corpus items. Nine isolated exact-blob policy tests passed; the integrated persistence and reservation fixtures and full suite were not run locally. See E-SPEECH-091.

### Reviewed YouTube publisher feedback

The existing research corpus coverage index now enriches each counted approved entry with an optional YouTube publisher channel ID. Attribution requires consistent stored interview-origin, exact video ID, canonical youtu.be reference and publisher-reported video metadata bound to the stored acquisition receipt digest. This is a consistency check on previously validated handoff provenance, not a new independent check of publisher identity or rights. Legacy counted rows are enriched automatically by the existing bounded refresh; no policy reset or corpus migration is required. Pending, revoked, expired, other-qualification and unassigned entries are excluded by the existing index gates. Channel aggregates retain counts, approved duration by reviewed region, duration with scoped quality measurements and duration with speech-quality scores at least 0.8. Missing quality is reported separately, not rated poor. No transcripts, speaker aliases, individual video IDs or clip IDs enter this aggregate. At most 1,000 channels are retained; overflow and incomplete enrichment disable publisher feedback without disabling ordinary region coverage.

The host-local automatic collection snapshot carries these aggregates only for a complete, single-qualification index. The historical scheduler reuses the existing plan binding, qualification and freshness checks and rejects incomplete or malformed publisher data. An established channel with at least three counted clips and 15 approved seconds receives a positive bonus equal to the sum of approved seconds weighted by (1 + measured fractional regional shortfall), divided by 30 and capped at five estimated metadata leads (integer thousandths). Missing regional shortfall supplies no extra weight. Overdue and exploration priorities and attempt caps are unchanged. The bonus uses approved duration and reviewed regional labels, not the acoustic-quality histogram, which is diagnostic only. Missing/stale feedback does not penalize a publisher. An explicit regional-priority override still governs the worklist and capacity selection; this publisher bonus independently uses the automatic approved-corpus snapshot. Snapshot revocations become visible at the next successful feedback refresh; this is not an authorization gate. Selection status, snapshot digest and applied bonus are persisted in the private registry, and aggregate feedback-status counts appear in regional status. The score is positive evidence of existing approved material, not an acceptance rate, independent speaker count or proof of future collection yield. Nineteen isolated exact-blob policy and aggregation tests passed; integrated backfill, scheduler and handoff tests remain unexecuted locally. See E-SPEECH-092.

### Publisher efficiency audit

Run the host-local, read-only diagnostic against the existing private collection inventory, research corpus and pinned qualification:

```sh
uv run python -m gobshite.youtube_publisher_efficiency --state /absolute/workspace/.gobshite --inventory /private/collection.json --corpus /private/research.sqlite --qualification-sha256 QUALIFICATION_DIGEST
```

Use the actual absolute paths and qualification digest from the configured host. This command is a diagnostic, not a new collection service or permission grant. It does not run models, download media, reopen PCM, mutate the corpus, or apply scheduling weights. Run when the collection worker is idle for a stable view. Output is aggregate JSON, without transcripts, individual clip IDs, receipt IDs or local paths. It verifies committed manifests and hashes their analysis evidence files, checking each exact nonoverlapping core frame range against the native acquisition clock. Analysis context overlap is not counted. It matches corpus records to the exact acquisition receipt, video, publisher and clock; a channel total alone cannot establish a matching cohort. A bounded census of staged records under the supplied qualification reports pending, approved and rejected decisions separately. Recorded review acceptance is approved / (approved + rejected), not approval among all discovered or prepared candidates. Revoked/expired approvals remain historical decisions but do not contribute to current approved duration. Current duration requires the existing active grant and counted, publisher-enriched coverage index evidence; this does not substitute for export revalidation. Overlapping current approved clips from the same receipt contribute only their interval union. Approved seconds per analysed hour is 3600 × current approved seconds / analysed core seconds. This measures a selected inventory cohort, not prospective yield, CPU/GPU time, independent speakers or an unbiased publisher comparison. Pending reviews may subsequently change both measures. Missing current approval evidence suppresses the duration ratio for that channel; a truncated census, uncertain video progress or mismatching source clock suppresses both ratios. The diagnostic checks at most 128 MiB of committed analysis artifacts, 500 staged YouTube records and 32 MiB of clip/review/index metadata, excluding uncertain video states; invalid evidence fails closed. Corpus metadata and analysis evidence can contain private content and are accessed only locally. Six exact-blob synthetic metric tests passed; full integration fixtures remain unexecuted locally. See E-SPEECH-093.

### Automatic publisher efficiency feedback

When both the existing YouTube collection inventory and synthesis research corpus are configured, the ordinary idle collection controller now refreshes the bounded read-only efficiency audit automatically after obtaining complete approved-corpus feedback. No additional feature flag or acquisition authorization is required. It stores the counts-only audit in `youtube_efficiency` within the existing atomic collection coverage report. A successful audit is reused for up to six hours without advancing its original timestamp, including after restart; a failed audit drops the old positive efficiency evidence and retries after 15 minutes. Changed plan, inventory or qualification pins invalidate the cache. The scheduler also requires the audit's approved publisher aggregate digest to match the latest complete aggregate, so a changed approved inventory disables the extra bonus pending refresh. Cancellation is checked at video and corpus row boundaries. Ordinary collection permissions and cadence are unchanged; failures fall back to existing discovery priorities. The coverage report reader uses the existing bounded JSON reader rather than the small grant-file limit.

The audit now counts distinct matched receipt cohorts with final reviews. An established due publisher qualifies for an additional positive-only bonus only with at least three reviewed videos, ten final staged clip decisions, ten minutes of analysed nonoverlapping core exposure, no pending or unverified approved clips in its matched cohort, and complete audit evidence. The bonus in integer thousandths of a metadata lead is floor(2000 × current approved seconds / (analysed seconds + 600)), capped at 2000. The added exposure shrinks the observed duration ratio toward zero; acceptance counts are an evidence gate, not a second correlated multiplier. Combined with the existing approved-duration bonus, the maximum addition is seven lead equivalents. Overdue and exploration priority classes cannot be overtaken. Missing or invalid evidence gives no extra bonus rather than a penalty. This is a deliberately conservative heuristic, not a statistically validated threshold, confidence interval, causal estimate or demonstrated improvement; selected video cohorts, clip dependence and incomplete pre-staging review remain limitations. Snapshot changes and revocations become visible as collection feedback refreshes, not synchronously. No live performance results have been measured. Sixteen isolated exact-blob tests passed; full controller/consumer integration and newly added cache fixtures remain unexecuted locally. See E-SPEECH-094.

### Incremental exposure verification

The ordinary automatic publisher efficiency audit now keeps an atomic private derived hash cache (`youtube-efficiency-exposure-cache.json` in daemon state, at most 23,040 block entries). It still reloads committed receipts, manifests and native core-clock bindings each pass, but reads and hashes only blocks lacking a matching successful SHA-256 observation with unchanged device, inode, byte size, modification and change timestamps, observed less than seven days earlier. Future-dated observations are not reused. Changed or expired observations are discarded before rehashing; a change detected during hashing or a digest mismatch fails the audit. Removed videos are pruned. The per-pass 128 MiB block hashing budget is shared across videos; partially verified videos contribute no exposure until all their committed blocks are checked, but successful checks survive the budget boundary and subsequent audit runs. Budget-limited incremental reports remain incomplete and retry after 15 minutes instead of six hours. The audit reports new block hashes, cached block checks and actual newly hashed block bytes; metadata rereads and cache I/O are additional. This removes the requirement that a whole video fit inside a single hashing budget, without increasing that budget. File identity is a change detector, not cryptographic proof of current content; a cached observation is advisory and may miss alterations preserving all observed metadata. The full manual audit, collection acquisition/analysis verification and corpus approval/export gates continue to hash their evidence independently. No acquisition, corpus or training permission changes. The staged corpus census still has its separate 500-row/32 MiB metadata cap; very large or rapidly changing inventories may remain incomplete, and no efficiency bonus is applied to incomplete reports. Five isolated exact-blob synthetic cache tests passed; integration and comparative runtime remain unverified. See E-SPEECH-095.

### Incremental corpus efficiency census

Automatic efficiency audits now install a derived `youtube_efficiency_entries` table, two indexes and invalidation triggers in the existing private research registry, in a transaction. No initialization command or corpus format/version change is required; the existing coverage schema validator accepts either the legacy schema or the exact verified extension. Older Gobshite versions that require an exact legacy table set may refuse to open an extended registry, so back up the registry before downgrading. The manual audit remains read-only and retains its original bounded census. Each automatic pass processes up to 500 previously unindexed or invalidated YouTube clip records under the configured qualification, subject to the existing 32 MiB clip/review/index metadata budget. Only compact receipt/video/channel IDs, native frame coordinates, decision, approval state and verified grant expiry are cached, not PCM, transcripts, review annotations or speaker identities. The original record and existing coverage evidence remain authoritative. Transactional triggers invalidate affected rows on clip, grant or coverage entry insert/update/delete and clear derived entries on coverage policy changes. Validated expiry is evaluated at report time, so an expired grant cannot continue contributing approved duration simply because no database update occurred. Schema drift fails closed; interrupted transactions roll back.

The audit reads compact summaries for the selected qualification from the same transaction, bounded to 100,000 rows per report. New-row selection still traverses corpus identities and examines unindexed metadata; aggregate reporting is not constant time. Cache storage grows with indexed corpus rows. The original 500-row/32 MiB limits now bound expensive backfill work per automatic pass instead of the entire usable cohort. The report includes newly indexed rows and pending budget work. Partial backfills retry after fifteen minutes and cannot steer scheduling until complete; invalid attribution, an oversized record or more than 100,000 compact rows still prevents a complete result. The existing full manual audit, approval and export checks remain independent. Scheduling retains the same minimum evidence and bonus formula, with the larger report bound. Eight isolated exact-blob SQLite tests passed, including targeted invalidation and rollback; the full corpus lifecycle and policy integration fixtures remain unexecuted locally. No real runtime or yield improvement has been measured. See E-SPEECH-096.

### Alias diversity for regional linguistic targets

The existing approved coverage index now also aggregates distinct reviewed speaker-alias digests per configured region and linguistic target, using its existing scoped target hits and diversity metadata. Each set saturates at the smaller of three aliases and the existing clip quota, so at most 384 alias digests are needed for the 128-target inventory. The counts-only `target_alias_coverage` report carries the target-inventory digest and capped counts, not the alias digests themselves. Reviewed transcript matches and provisional acoustic matches remain separate, with the latter covering the existing phone, word-phone and pitch probes. No new acoustic inference, target inventory change, corpus migration or audio reanalysis is needed. Revoked, expired and other-qualification records are excluded through the existing approved-index gates. Incomplete approved feedback cannot steer discovery.

For automatic YouTube discovery, compute each region's mean fractional unmet alias quota, then combine it with duration shortfall as max(duration shortfall, 0.5 × mean alias shortfall). This preserves duration demand while leaving bounded demand for regions with concentrated or missing target evidence even after their approved-duration goal is met. The consumer checks the exact target-inventory pin, matching regional target keys, evidence basis and consistency with approved clip counts. Legacy or malformed optional alias evidence falls back to existing duration-only priorities. The existing explicit duration-policy override, watch cadence and overdue/exploration protections remain unchanged. The automatic gap also influences existing historical archive capacity and publisher weighting through their shared coverage input. This is a heuristic for diversity of attributed labels, not independent-person verification, population representativeness, or confirmed phonetic diversity. Titles only provide location leads, not evidence of future pronunciation; radio selection and independent clip admission are unchanged. Five isolated exact-blob synthetic tests passed; integration and empirical diversity improvements remain unverified. See E-SPEECH-097.

### Alias-aware radio and individual review priorities

The automatic radio collection controller now derives per-target fractional alias shortfalls from complete, inventory-bound approved coverage feedback. It retains the larger of the existing research clip shortfall and half the mean alias shortfall; pending candidate hits can reduce clip demand, but cannot satisfy a reviewed alias quota. Existing source-specific provisional target hit rates help distinguish eligible sources, without predicting which speakers or pronunciations will occur in future broadcasts. Rotation, exploration, overdue ordering, permissions and resource limits remain unchanged. Missing or invalid optional alias feedback leaves the previous ranking intact.

The private research review worklist also uses the same per-target gaps after its primary unmet clip-count and rarity priorities. For each provisional target hit, it awards the fractional alias shortfall divided by one plus the number of previously shortlisted hits for the same region, target and collection grant. This encourages review across grants without asserting that grants identify distinct speakers or that a pending candidate fills an approved alias quota. Reasons are explicitly labelled provisional, and the approved feedback is never modified by shortlisting. Existing regional rounds, contextual and acoustic variety heuristics remain. Context priority and provisional selected-duration credit now weight supported capture-origin source kind and human-reviewed labels at 1, publisher/operator reports at 0.5, and unsupported, unknown or conflicting evidence at 0. This prioritises checking useful context leads, not accepting reported labels as verified. All original clip review, admission and export requirements are unchanged. Seven isolated tests passed (six exact-blob alias tests and one locally reproduced radio ranking smoke test against the exact committed ranking module). Full controller and worklist integration, including context-weighting fixtures, remains unexecuted. These weights are pilot heuristics; no empirical improvement or speaker independence has been established. See E-SPEECH-098.

### Unresolved pronunciation opportunities

The existing word-bound pronunciation probes now distinguish matched greedy phone sequences from unresolved occurrences of the target word. The same safe-word gates apply: a high-confidence, in-core ASR word with a single consistent anonymous speaker cluster. A word with no usable greedy sequence yields `missing-phone-sequence`; a word with a nonempty bounded sequence matching none of its configured variants yields `unmatched-phone-sequence`. A matched variant does not create an opportunity for its opposite on that occurrence. Another unresolved occurrence may still create a lead for a different target; a clip that already matches a target does not also count as an unresolved opportunity for that target. These are provisional review opportunities, not detected missing sounds, independently verified pronunciations or evidence of a speaker's region. Generic phone and pitch targets retain their existing behaviour.

The pinned discovery scan exposes target IDs and evidence categories only, plus separate per-target opportunity clip counts in source and regional coverage reports. Neither counts nor shortlisted leads contribute to matched clip counts, approved alias quotas or training eligibility. Radio selection can add at most ten percent of remaining score headroom, scaled by opportunity frequency across unmet targets; ordinary regional demand, exploration, overdue ordering and source permissions remain unchanged. Individual review ranking retains primary actual-match, rarity and alias-hit priorities, then awards an opportunity credit of the larger remaining clip or alias gap, weighted 1 for missing sequence and 0.5 for unmatched sequence, divided by one plus previous shortlisted leads for that region and target. This is an exploratory heuristic, not a calibrated likelihood of the desired pronunciation. No new target inventory, model, audio capture, reanalysis or corpus migration is required; existing pending receipts supply the evidence. Six isolated exact-blob tests passed. Scan, radio and worklist integration fixtures were added but not executed locally; no live improvement has been measured. See E-SPEECH-099.

### Partial prosodic contour opportunities

Existing pitch-rise and pitch-fall targets now share a single word-scoped contour evaluation. For an existing safe ASR word lasting at least 300 ms, a complete contour retains the established minimum 12 high-confidence voiced frames (confidence at least 0.85, F0 50–1000 Hz), edge tolerances of 80 ms, maximum consecutive frame gap of 50 ms, and net change of at least three semitones in the specified direction using first/last-third median F0. Integer native frame coordinates and strictly increasing retained frames are required. A partial contour can instead become an `incomplete-pitch-contour` review lead if at least six ordered high-confidence frames span at least 120 ms but the full coverage/continuity gates are unmet. Absent, too sparse, or unordered evidence is not rewarded; a complete level contour or a matched opposite direction alone is not a partial opportunity. An unresolved separate word can still produce a lead for an unhit target. These observations are net word-scoped pitch changes, not verified utterance intonation, stress, rhythm or regional identity.

Pinned scans report `prosodic_opportunities` separately from detected target hits and unresolved pronunciation leads; no raw contour, transcript or alias is returned by this addition. Regional reporting aggregates the per-target opportunity clip counts. Radio selection shares the existing maximum 10% remaining-score-headroom bonus across phonetic and prosodic opportunities, with no double credit for a target. The review shortlist awards partial contours half-weight relative to remaining clip/alias demand, with diminishing credit for already shortlisted leads; detected target and alias hits retain primary priority. No partial observation contributes to clip or alias quotas, or authorizes training. The existing target inventory and approved coverage schema are unchanged. All inputs come from existing receipts, with no new audio capture or model calls. Fifteen isolated exact-blob helper tests passed; added scan, radio and shortlist integration fixtures remain unexecuted locally. Rhythm and stress require additional evidence and remain future work. See E-SPEECH-100.

### Aligned word timing diversity

The pinned discovery scan now derives a compact `word_timing` descriptor when at least five high-confidence, ordered, in-core ASR words span at least one second, with complete anonymous activity coverage of the retained clip, one consistent detected cluster, no overlap and no no-activity interval intersecting an aligned word. Unknown or incomplete activity, unsafe words and multi-cluster observations remain unmeasured. The descriptor stores only the native sample rate, aggregate span and word frames, aligned word count and normalized adjacent-word duration variation; it contains neither transcript, individual timestamps nor cluster identifiers. The aligned span excludes leading and trailing padding. Aligned words per minute is 60 × word count × native sample rate / span frames. Inter-word gap share is (span frames − summed word frames) / span frames. Adjacent-word duration variation is 100 times the mean of 2 × absolute adjacent duration difference / adjacent duration sum. These are timing proxies, not verified speech pauses, syllable timing or lexical stress. Existing clip-wide word-rate evidence remains separate.

Fixed exploratory bins are <100, 100–<180 and 180–600 aligned words/minute; <0.1, 0.1–<0.3 and ≥0.3 gap share; and <30, 30–<60 and ≥60 normalized word-duration variation. Invalid descriptors and rates above 600 do not contribute. Per-source and regional `word_timing_coverage` histograms count clips, not people or duration; all three dimensions share the same measured-clip denominator. Legacy or malformed optional source histograms are excluded rather than treated as zero measurements. Review ranking adds region-local diminishing timing-bin credit after existing target, alias, opportunity, context and acoustic priorities; it does not fill a linguistic quota. Radio scheduling, target inventory, admission and training permissions are unchanged. No new capture, model call or corpus migration is required. Thirteen isolated exact-blob synthetic tests passed. The added pinned scan, shortlist and regional report integration fixtures remain unexecuted locally. Thresholds are pilot choices, not population norms; actual rhythm/stress recognition and approved-corpus timing feedback remain future work. See E-SPEECH-101.

### Approved-corpus timing feedback

The ordinary approved-coverage index now enriches counted records with the same bounded word timing descriptor used by the discovery scan, but only after the existing independent corpus entry validation and exact retained observation scope check. Older entries lacking the field are enriched automatically in the existing bounded refresh (32 clips by default, 128 MiB input budget); neither the index policy identity nor registry schema changes. A present null descriptor denotes unavailable evidence, distinct from a not-yet-enriched record. Revoked, expired, other-qualification and unassigned records are excluded through the existing coverage gates. The aggregate `word_timing_coverage` report contains only clip counts per region and bin, measured/unavailable/unenriched denominators, and the target inventory digest. It does not expose transcripts, speaker aliases or individual word timings. A complete timing enrichment alone does not imply complete corpus coverage; consumers also require the existing overall approved feedback gate.

A region must have at least five measured approved clips, with all three histogram dimensions sharing the exact measured denominator, before timing feedback steers selection. In the individual review shortlist, existing diminishing timing credit includes the approved bin count in its denominator: 1 / (1 + approved bin count + already shortlisted bin count). This remains after existing linguistic, alias, opportunity, context and acoustic priorities. Radio source ranking receives a bounded positive increment only in the existing ordinary-demand priority class, and only when a source has at least three measured pending clips with valid histograms. For each timing dimension the relative bin demand is 1 − approved bin count / max(3, largest approved bin count in that dimension); average this over the source's measured pending observations and the three dimensions. The increment is at most 5% of remaining source-score headroom. Missing, insufficient, inconsistent, stale-by-existing-gates or unenriched feedback gives no extra credit. It does not change eligibility, overdue/exploration precedence, rotation-control ordering, target quotas or training permission. Approved recordings retain provisional timing descriptors, not independently verified word boundaries, syllable rhythm or lexical stress. The sample floors, bin deficits and weight are engineering heuristics; pending observations are selected samples, not validated prospective yield. Nineteen isolated exact-blob tests passed; full index and scheduler/worklist integration remain unverified locally. No real collection improvement measured. See E-SPEECH-102.

### Provisional vowel-token occupancy diversity

StemLab's existing phone CTC comparison API retains native-clock-mapped emission-cell intervals for explicitly compared variants, not independently verified phoneme boundaries. The pinned discovery scan now derives a compact vowel occupancy descriptor from at least three eligible word occurrences. A word must be safely aligned within the clip, have exactly one recognized vowel token from the explicit pilot IPA inventory, and have a unique highest-scoring compared variant agreeing exactly with the unconstrained greedy sequence. All supplied variants must be compared; ties, unsupported alternatives, inconsistent clocks, overlapping intervals and unsafe word scopes do not contribute. Vowel intervals are used as emitted, without expanding CTC blank gaps or splitting multi-character tokens. The descriptor contains only the measured word count, median vowel-token occupancy in milliseconds and median occupancy share of the supplied word window. These are model-dependent measurements, not true vowel durations, syllable counts or lexical stress.

Per-source `vowel_occupancy_coverage` histograms use pilot bins below 60, 60–<120 and at least 120 ms, and below 0.2, 0.2–<0.4 and at least 0.4 word share. Review ranking adds region-local diminishing credit for these bins after existing timing priorities. No new target hits, alias counts, approvals, training eligibility, radio scheduling weight or model execution result from these descriptors. Missing observations stay unknown. The selection favours review diversity in the subset of safely aligned words with agreeing model outputs, not representative vowel length estimates. Ten isolated exact-blob synthetic tests passed; pinned-scan and worklist integration fixtures remain unexecuted locally. True vowel duration and stress require independent boundary and prominence references; existing StemLab phone CTC outputs cannot establish them. See E-SPEECH-103 and the existing reference stemlab-phones2026.

### Provisional vowel-token occupancy diversity

StemLab's existing phone CTC protocol retains native-clock model emission-cell intervals for explicit pronunciation alternatives, not independently established phone boundaries (see `stemlab-phones2026` in the paper references). Gobshite now measures a conservative subset of that evidence from pinned discovery receipts. A word needs a safe high-confidence in-core ASR span with consistent anonymous cluster coverage; exactly matching phone-window bounds; a greedy sequence matching the uniquely best compared alternative; no unsupported or insufficient-frame variants; ordered, in-word path intervals; and exactly one vowel token from the explicit pilot vowel inventory, with all remaining tokens in the explicit consonant inventory. Unknown symbols, ambiguous comparisons, unsafe words and words with multiple recognized vowel tokens remain unmeasured. Greedy/forced agreement is a consistency screen on the same model, not independent corroboration. Blank cells between phone intervals are not added to vowel occupancy. At least three eligible words are needed per clip. The descriptor retains only the number of eligible words, median vowel-token occupancy in milliseconds and median fraction of the aligned word occupied by that token; it includes no word text, token identities, per-word timestamps or cluster identifiers.

The pinned scan and regional collection report expose separate counts-only occupancy histograms, requiring both dimensions to share the same measured-clip denominator. Pilot bins are <60, 60–<120 and >=120 ms, and <0.2, 0.2–<0.4 and >=0.4 word share. Review ranking adds diminishing regional occupancy-bin credit only after existing target, alias, opportunity, context, acoustic and word-timing priorities. Unknown evidence receives no extra credit. This is an exploratory model-dependent descriptor, not verified vowel duration, syllable count, stress, regional identity or a training target; radio scheduling and approved-corpus feedback remain unchanged. No new capture or model execution, target inventory change or corpus migration is needed. Twelve isolated exact-blob synthetic tests passed, with pinned scan, shortlist and regional report fixtures added but not executed locally. No real pronunciation qualification or collection improvement measured. See E-SPEECH-103.

### Relative vowel cue co-occurrence

For research inspection, the pinned discovery scan now combines the existing conservative CTC vowel-token occupancy intervals with native-clock SwiftF0 frames that carry both F0 and backend loudness. Each eligible token needs at least three ordered usable frames with confidence >=0.85, F0 50–1000 Hz and finite loudness in the existing accepted range of -180 to 60 dB, spanning at least 32 ms, with at most 32 ms edge gaps and approximately 32 ms maximum adjacent gap (one native-frame rounding tolerance). Missing or sparse pitch/level evidence remains unmeasured. Comparisons are confined to repeated instances of the same recognized token and the same anonymous within-clip cluster, with at least three usable instances in a group. The three reference values are the group medians of native CTC occupancy, per-token median F0 and per-token median backend loudness. A provisional cue flag denotes occupancy at least 1.25 times the median, pitch at least two semitones above the median, or level at least three dB above the median respectively. These pilot thresholds are engineering choices, not a calibrated prominence or stress model. They do not establish vowel boundaries or distinguish lexical stress, phrase accent, word position, channel gain variation or intonation.

The compact candidate `relative_vowel_cues` and source scan `relative_vowel_cue_coverage` expose only measured word/group counts and an eight-element histogram of cue co-occurrence (index bits 1=occupancy, 2=F0, 4=level; index 0 means no threshold crossed, not unstressed). The candidate's measured words need not include every occupancy-eligible word. No token, cluster identifier, text or individual timestamp is exported in this descriptor. Existing source and receipt provenance validation remains mandatory. The earlier occupancy calculation uses the same internal scoped path selection; its public summary is unchanged. No new model calls, recordings, regional ranking, quota, approved corpus admission or training changes. Eighteen isolated exact-blob synthetic tests passed, including all twelve prior occupancy tests. The new pinned-receipt integration fixture is unexecuted locally. No real stress qualification or collection improvement measured. See E-SPEECH-104.

### Held-out perceived word prominence evaluation

Use independently annotated *perceived word prominence*, not dictionary lexical stress, as the target of this first exploratory benchmark. Oxford IViE is a promising non-commercial research source: its official search page provides time-alignable prosodic labels for approximately one third of the speech data; its download page describes five speaking styles and registration/conditions of use. Aix-MARSEC and ProPOSEC are useful complementary reference leads because lexical stress and prosodic annotations are distinct tiers. Their label definitions, actual word-clock accuracy, annotation independence, sampling and permitted use must be checked before mapping any source to this benchmark. No corpus has been downloaded or adapted. See the paper's IViE, UCREL and ProPOSEC references.

The offline evaluator shares the production cue-mask implementation; the existing public discovery histogram is unchanged. Before running observations, freeze an independent reference JSON manifest with `schema: gobshite.prominence-reference.v1`, `label_task: perceived-word-prominence`, `held_out: true`, `training_authorized: false`, `pipeline_sha256`, and nontrivial textual `rights_evidence`, `independence_evidence`, `annotation_evidence`. Record how the independently annotated reference was created without access to evaluated predictions, and how the entire selected clip inventory (including difficult/unmeasurable cases) was chosen. `excluded` contains lists keyed `pcm_sha256`, `source_group_sha256`, `speaker_group_sha256` for development/training overlap; operators must populate these completely and independently. Each `cases` entry contains these three SHA-256 fields, `rate`, `channels`, `start`, `end`, and `words`: ordered non-overlapping native half-open word intervals with `start`, `end`, and `label` (`prominent`, `not-prominent`, `uncertain`). Reserve sources and speakers across development and final evaluation. The evaluator checks declared exclusions and unique PCM, not actual identity or annotation independence; it cannot detect unreported overlap. Use blinded listening or genuinely independent corpus annotations; do not turn dictionary stress or the three evaluated cues into the reference.

Supply a separately pinned observation JSON with `schema: gobshite.prominence-observations.v1`, `reference_sha256`, `pipeline_sha256`, `training_authorized: false`, and `cases` containing `pcm_sha256`, `observation_sha256`, and the existing `observation` object from the pinned analysis pipeline. A missing case remains in the denominator; do not omit missing reference words. The CLI does not run inference or load PCM. Observation digest, stream provenance and native scope/channel bindings are checked, but the operator must separately establish the actual audio and pipeline provenance. Use canonical JSON SHA-256 via `gobshite.synthesis_prominence_benchmark.digest`, identical to the qualification digest convention (not raw file-byte SHA-256). Both files are private local regular JSON, each bounded to 32 MiB; at most 2,000 clips and 300 reference words per clip. Run:

```sh
uv run python -m gobshite.synthesis_prominence_benchmark reference.json observations.json --reference-sha256 REF_PIN --observations-sha256 OBS_PIN
```

Predictions are computed from the exact existing cue-mask logic and matched to independent word intervals at a predeclared intersection-over-union threshold of 0.8. Missing/unmatched predictions are abstentions, not negative predictions; uncertain reference words are counted separately. Unmatched measured predictions are also reported. Fixed comparisons are each single cue, any cue, two-of-three (primary pilot rule), and all three. Each reports TP/TN/FP/FN and class-specific abstentions, conditional balanced accuracy on measured labels and strict balanced accuracy with all labelled words in denominators. Undefined metrics are null; never choose the best rule on the final set. Report coverage by label, class-wise mask histograms and aggregate source/speaker-group counts; do not interpret pooled word scores as independent observations. Future real experiments should predeclare sufficient independent source/speaker groups, compare by region and speaking style, report uncertainty with group-aware resampling and measure annotation agreement. The present report has `qualification_passed: false` and `training_authorized: false` regardless of score; no scheduling or admission decision changes. Synthetic tests verify arithmetic/contracts only. See E-SPEECH-105.

### IViE rhythmic-word reference import

The Oxford IViE v3 labelling guide describes orthographic marks at word ends, and prominence-tier `P` marks in strong syllables, with `%` for rhythmic boundaries and `#` for hesitation/error. These are not independent lexical-stress labels or necessarily identical to the perceived-word-prominence task. The local adapter uses the separate `ivie-rhythmic-word-prominence` task in the existing evaluator. Its strict xwaves subset accepts UTF-8 single-field files with a `nfields 1` header, `#` terminator and ordered time/color/label rows. This format is based on the guide and a published format example, not inspection of a downloaded archive. Original files are unchanged; raw file SHA-256 pins and the plan pin are retained. Decimal timestamps are converted to original native sample coordinates by nearest-frame half-up rounding; collisions and out-of-clock points fail closed.

Create a private JSON plan with schema `gobshite.ivie-import-plan.v1`, `terms_acknowledged: true`, `training_authorized: false`, and the existing benchmark `pipeline_sha256`, `rights_evidence`, `independence_evidence`, `annotation_evidence` and `excluded` fields. Register and accept the official IViE non-commercial research terms yourself before obtaining the local files. Include the applicable copyright/conditions in any permitted redistribution; the importer performs no redistribution. Each case specifies `wav`, `orthographic`, `prominence` as objects containing relative `path` and raw-file `sha256`; `source_group_sha256`, `speaker_group_sha256`, `region`, `style`, native `start`, `end`, `complete_annotation_reviewed: true` and `reviewed_spans` (objects with native `start`, `end`, `kind`, where kind is `word`, `uncertain` or `nonword`). Review starts independently by listening, never use previous orthographic ends as automatic starts. Every orthographic endpoint in the selected interval must be accounted for, including nonwords. A P strictly inside a reviewed word maps to prominent; an internal hesitation/error mark or explicitly uncertain word maps to uncertain; no P in a reviewed word maps to not-prominent only under the complete-annotation attestation. Rhythmic boundaries do not imply prominence. Unassignable P or hesitation marks and unknown tags fail closed. Independently confirm the chosen clip does not cut words, annotations cover the clip, and labels and audio belong together. Do not use the evaluated ASR or its cues to supply reference starts or selection criteria.

Use explicit collection-region and speaking-style metadata rather than inferring from recordings or filenames. Supported region names are belfast, bradford, cambridge, cardiff, dublin, leeds, liverpool, london, newcastle; styles are sentences, passage, retold, map-task, free-conversation. Inventory reports count clips and declared source/speaker groups per observed region/style, not population representativeness or automatic balanced sampling. Keep all material from the same recording/session group and speaker group out of development if selected for final evaluation, including conversational partners as appropriate. The existing evaluator checks declared PCM/source/speaker exclusions; importer additionally rejects conflicting source groups on identical original WAVs, overlapping slices of the same WAV and inconsistent regional metadata for a declared speaker group. These checks do not establish actual independence. Choose the full hold-out inventory before running predictions. No automatic group partitioning or sampling is performed.

Run locally with canonical absolute corpus root, private plan and output directory:

```sh
uv run python -m gobshite.synthesis_ivie_import /private/ivie plan.json --plan-sha256 PLAN_PIN > reference.json
````

`PLAN_PIN` is the existing benchmark canonical JSON digest. The generated reference uses the existing evaluation schema, native PCM slice hash and explicit IViE task name; the evaluator retains this task name in its report. No raw text/audio or personal metadata is copied into the reference by the adapter. The original asset hashes and reviewed plan remain necessary to reproduce it. Bounds: 2,000 cases, 300 reviewed spans per case, 64 MiB WAV/2 MiB each tier and 512 MiB aggregate asset reads. Only 16-bit uncompressed mono/stereo WAV at 24–96 kHz and 3–25 second explicit slices are accepted, as required by the current cue pipeline; actual IViE rates and archive conventions are not verified, so incompatible recordings require a separately documented source-clock adaptation, never silent resampling. Real IViE data has not been acquired, annotated, split or evaluated. Six importer tests and 27 existing benchmark regressions passed on exact changed blobs in isolated scratch. Full checkout unavailable. See E-SPEECH-106.

### IViE group-disjoint stratified selection

The Oxford corpus search describes a labelled subset and its result inventory includes primary and secondary speaker metadata; the seven revised search varieties do not establish that all nine original varieties have usable annotations. For paired map-task and free-conversation items, the import plan now requires `participant_group_sha256s` with all declared participants, including the primary `speaker_group_sha256` and at least two distinct groups. For other styles this list is optional (the primary alone is the default). Group IDs must be stable across the complete operator-owned inventory and prior development/training exclusions. Include anyone participating in a recording even if only a single participant's channel or words are selected. The importer carries these groups into the reference, checks exclusions for secondary participants as well as the primary, and counts all declared participants in stratum and evaluator summaries. It does not infer speakers or prove identity. The original audio and label clocks remain unchanged.

Before inference, prepare the complete independently selected, reviewed inventory in the existing import-plan format. The new metadata-only selector groups candidates into transitive connected components by declared source group, original WAV hash and every declared participant group. A component touching a previously excluded source or participant is ineligible; no component is split. Given an explicit clip budget and requested clip count per available region/style stratum, deterministically prefer components that add unrepresented strata, then the greatest remaining quota gain per clip, then absolute gain and a stable source/interval tie-break. This is a greedy allocation; a complete component may overshoot a stratum target or be too large for the budget. It never consults prominence labels, predictions or acoustic scores. Unselected components' source and participant groups are added to the existing exclusion lists; original PCM exclusions are preserved and checked on import. The output is a new import plan with selection provenance, available/selected counts and shortfalls per observed stratum. Absent strata are not assumed to exist; check the complete corpus inventory separately. The selector cannot detect unreported group overlap or guarantee statistical representativeness, independence or globally optimal balance.

```sh
uv run python -m gobshite.synthesis_ivie_selection inventory.json --inventory-sha256 INVENTORY_PIN --max-clips 120 --target-per-stratum 4 > selected-plan.json
```

These numbers are illustrative operator choices, not qualified sample-size recommendations. Pin the resulting plan with the existing canonical JSON digest before running the importer. Keep all private inventories and reference files outside the repository. The importer still requires compatible native PCM, independent word-start review, reviewed annotation coverage and explicit access conditions. Forty isolated synthetic tests passed (seven new selection/participant tests plus 33 prior cases); the four changed source/test Git blobs matched the tested files. No real corpus downloaded, selected or evaluated. See E-SPEECH-107.

### Local IViE native-clock preflight

Oxford's public revised search inventory returned 3,480 matches when inspected on 2027-01-01; this is a catalogue count, not a count of compatible, labelled or independent evaluation cases. The registration page describes about 36 hours of audio and requires registration and acceptance of non-commercial research terms before bulk acquisition. Kavanagh (2012, §4.1.1.2, p. 127) reports 16 kHz for the IViE recordings used in that study. This is published secondary evidence of a likely compatibility issue, not an inspection of downloaded file headers. The IViE import and distinct rhythmic-word evaluation path now accept native 16–96 kHz PCM16; the ordinary perceived-prominence benchmark, discovery occupancy summaries and synthesis admission thresholds are unchanged. No upsampling is performed.

Prepare a private local inventory JSON with schema `gobshite.ivie-local-inventory.v1`, `terms_acknowledged: true`, `training_authorized: false`, `rights_evidence`, and `recordings` (1–200 per batch). Each recording specifies relative paths `wav`, `orthographic`, `prominence`, plus declared `region`, `style`, `source_group_sha256`, `speaker_group_sha256`, and the existing all-participant list for paired speech. The inventory is manually mapped from the publisher's metadata; no filename-based speaker inference is attempted. Save and pin the canonical JSON using the existing benchmark digest. Run:

```sh
uv run python -m gobshite.synthesis_ivie_preflight /absolute/private/ivie inventory.json --inventory-sha256 INVENTORY_PIN > preflight.json
```

Preflight reads only local regular files within the stated root and bounded byte budget (512 MiB per batch, 64 MiB WAV and 2 MiB per tier). It produces actual file hashes, WAV header and PCM-length checks, native-clock annotation parsing, counts of endpoints and supported/unsupported prominence marks, missing/invalid/unsupported statuses, and regional/style counts. The best status is `needs-independent-word-review`; there is no automatic approval. Use the generated `assets` pins and declared groups to prepare independent reviewed starts and the existing import plan. No reference word text or raw audio is copied into the report; file paths and group digests remain private. A batch exceeding its budget fails rather than producing a misleading complete report. This does not automatically harvest the public catalogue, validate group identities, prove label completeness, or generate model observations. Forty-four isolated synthetic tests passed, including four new cases for native 16 kHz compatibility, missing/invalid assets and the bounded local preflight. See E-SPEECH-108.

### Catalogue-to-local IViE asset mapping

The revised Oxford search result table publishes a recording ID, variety, primary and secondary participant codes, task and subtask for each entry, including entries lacking downloadable annotation links. The public result count is 3,480 at the 2027-01-01 inspection [see the references `ivie-search-inventory2027` and `ivie-catalogue-mapping2027`]. Save the desired complete results page as local HTML after selecting the search scope; keep the original snapshot and compute its raw file-byte SHA-256. The new offline mapper parses the expected metadata table layout, requires its parsed recording count to equal the publisher's declared count, and fails on unknown/duplicate IDs, unexpected tasks or incomplete paired-participant metadata. It reads no linked resources, executes no HTML script and does not download or unpack archives. The parser is tested against original synthetic HTML representing the inspected table columns, not an actual downloaded HTML snapshot; a changed/unrecognized layout fails closed. The old Cardiff/Liverpool archive naming scheme requires separate operator mapping.

After lawful local acquisition and extraction of WAVs and the relevant annotation tiers, supply the actual locally verified suffixes (for example `.ort` and `.pms` in synthetic tests only; do not assume these are the actual archive suffixes). The mapper searches regular files under the canonical root using exact case-insensitive recording basenames and distinct suffixes. Missing, ambiguous or oversized assets are reported separately and never enter an inventory batch; symbolic links and junctions are not followed. The input HTML is limited to 16 MiB and the archive walk to 100,000 entries. File sizes are checked before grouping into the existing 200-recording/512 MiB preflight budgets; actual file content pins and native clocks are still checked by preflight. Output contains counts and region/style status, recording-level diagnostics, and a list of `inventory_batches` directly consumable by the local preflight after saving and pinning each batch. Mapping is not qualification, and preflight batches are resource batches, not held-out splits.

The primary and secondary publisher codes produce stable canonical SHA-256 group keys under the `ivie-revised-catalogue-v1` namespace; source groups use recording IDs, not inferred recording sessions. The keys preserve shared participants across filtered searches without using inferred voice identity. They are pseudonymous grouping keys, not anonymization or proof of distinct people. Reconcile any earlier independently assigned group identifiers and repeated source sessions with the complete publisher inventory and development/training exclusions before held-out selection; do not treat a filtered or partly acquired catalogue as the complete population. Keep the mapper output private. The existing independent annotation review remains mandatory. Example command, with placeholder suffixes and an operator-owned access attestation:

```sh
uv run python -m gobshite.synthesis_ivie_catalogue /absolute/private/ivie results.html --catalogue-sha256 RAW_HTML_PIN --orthographic-suffix .ort --prominence-suffix .pms --rights-evidence 'Describe actual registered corpus access and terms' --acknowledge-terms > mapping.json
```

Use verified suffixes rather than the illustrative values; each generated inventory is separately pinned with the canonical JSON digest before preflight. Fifty-five isolated synthetic tests passed, including eleven new catalogue/mapping tests and a synthetic native 16 kHz WAV/tier preflight round trip. Actual raw publisher HTML, archive naming, local files, reference mapping and inference remain unverified. See E-SPEECH-109.

### Direct acquisition through the public IViE search

The separate official search interface explicitly offers individual WAVs and associated annotation files, independent of the bulk TAR registration workflow. The bulk registration form returned a server log error in the operator's browser on 2027-01-01. Do not bypass registration or another access restriction, guess hidden URLs, supply fabricated credentials, or retry refused access through alternate endpoints. Review the current publisher conditions before use. With authorized non-commercial use, Gobshite can now fetch the ordinary public `results.php` search listing, require its declared result denominator, and acquire only WAV and supported label links actually present on that page. The public result table uses the singular task `sentence`; this is normalized to the existing `sentences` stratum. The initial public catalogue count was 3,480, not a count of downloadable labelled recordings. The `pms` file is a rhythmic prominence tier; the linked `transcript` example is untimed prose, not the orthographic timing tier. Preserve it separately. Do not fabricate word endpoints from it or consider the benchmark qualified by acquisition alone.

Create a private local directory outside the repository, inspect the [conditions of use](https://www.phon.ox.ac.uk/files/apps/IViE/download1.php), and run only if the attestation is true:

```sh
uv run python -m gobshite.synthesis_ivie_search /absolute/private/ivie --rights-evidence 'Describe actual authorized non-commercial use of the public search route' --acknowledge-terms --max-recordings 8
```

The initial selection requires a linked WAV and prominence tier; other supported linked files (including an untimed transcript where available) are retained. Optional repeated `--region` and `--style` flags filter the deterministic catalogue order locally. The default batch is eight recordings, at most 32, with one-second request spacing, 20-second per-request socket timeout, at most 128 MiB accepted response bytes per run, 64 MiB per WAV and 2 MiB per label. The HTTP client allows only the exact official HTTPS origin and known asset paths, never follows redirects or retries failures, and stops on a refused, unavailable, invalid or conflicting asset. No alternative access route is attempted. WAV headers and PCM length are checked; text artifacts are retained for later validation. An identical existing file is accepted; a different file or linked path is never overwritten. The importer saves the catalogue snapshot, publisher copyright/conditions notice, file hashes, exact source links, declared participant grouping and a content-addressed private acquisition receipt. Completed rows remain `needs-independent-timed-orthography`. It does not yet create a timed orthographic tier, run word alignment, or pass admission/qualification. Once independent word timing is available, use the existing pinned local preflight, reference preparation and group-disjoint selection. Continue with the returned `next_offset` and `--catalogue-sha256` using identical region/style filters; a changed catalogue fails closed. This is explicit bounded acquisition, not autonomous collection, and continuation may re-fetch identical files. Keep original recordings and their associated notice private; no corpus content is stored in Git.

The official rendered search table, one linked prominence tier and one plain transcript were inspected; the WAV link could not be retrieved by the browsing tool and no real audio was acquired. The raw HTML parser, network path and actual downloaded WAVs remain unverified against a live local run. Sixty-six isolated synthetic tests passed (eleven new tests and 55 existing cases). See E-SPEECH-110.

### Receipt-bound search continuation

For acquisitions made with the updated importer, the saved `acquisition-<sha256>.json` receipt now binds the normalized region/style filters, rights attestation and next catalogue offset. Continue explicitly with `--resume-receipt` followed by the receipt basename in the same private acquisition directory, retaining the exact rights attestation and filters. Do not combine this option with `--offset` or `--catalogue-sha256`. The receipt and frozen local catalogue are hash-checked before continuation; the catalogue is not requested again. Completed rows from that batch are skipped and a partially acquired row reuses only previously recorded assets whose path, URL, byte count, SHA-256 and native format still validate. Altered or absent partial assets cause refusal rather than silent replacement. The `reused_assets` count distinguishes reused files from new network bytes. The existing explicit-offset route remains available, including for older receipts without the new scope fields. Resume is an operator action after inspecting any reported error, not an automatic retry of refused access. Earlier complete recordings are not re-audited by this continuation path; use preflight for corpus validation. No live acquisition was performed. Seventy-one isolated tests passed, including five new continuation regressions (E-SPEECH-111).

```sh
uv run python -m gobshite.synthesis_ivie_search /absolute/private/ivie --acknowledge-terms --rights-evidence 'Repeat the original authorized use attestation' --resume-receipt acquisition-RECEIPT_SHA256.json
```

### Independent timing-review handoff after live acquisition

The operator's 2027-01-01 Jayne run reported a successful live search acquisition: 3,480 catalogue rows, 1,102 eligible rows, eight completed Belfast recordings (two conversations and six sentences), 7,595,112 response bytes, next offset eight, no recorded stop, and native mono 16 kHz WAV headers. The reported audio frame counts sum to 120.849 seconds. Six recordings are shorter than the existing three-second evaluation minimum; the two conversations total 109.1415 seconds. The log is operator-provided evidence, not an independent file re-audit. See E-SPEECH-112. The short recordings remain retained for possible future separately qualified protocols; they are not padded or admitted to the present task.

The new local handoff consumes a content-addressed `acquisition-<sha256>.json` receipt, including the earlier receipt format without continuation scope fields. It checks the saved catalogue, declared metadata and published asset bindings, receipt and file hashes, and actual WAV header/PCM length. Incomplete acquisitions and recordings below three seconds receive explicit private binding statuses. For each eligible recording it stages the untouched WAV and optional untimed transcript under a digest-derived task identifier in a separate dedicated review directory, with publisher notice and a content-addressed `timing-packet` JSON. No prominence tier, pitch file, source/participant mapping or model prediction is copied to the reviewer directory. The private `timing-binding` file in the acquisition directory binds the packet digest to original assets and status accounting. The reviewer directory must not overlap the acquisition directory and rejects unrelated files and linked entries. This separation is a safeguard against accidental exposure, not a guarantee that a reviewer has never seen the labels. Use a genuinely independent reviewer with access only to the prepared materials, and do not share the private binding. Review onsets and ends on the native clock, choose non-overlapping 3–25 second clips before consulting reference labels, and record uncertain words and unusable recordings. The untimed transcript is a guide, not alignment evidence. No word boundaries are guessed; this increment prepares tasks, not the return submission or completed reference import plan.

```sh
mkdir -p ~/gobshite-corpora/ivie-timing-review
uv run python -m gobshite.synthesis_ivie_review ~/gobshite-corpora/ivie acquisition-RECEIPT_SHA256.json ~/gobshite-corpora/ivie-timing-review
```

Use the actual receipt basename from the private acquisition directory. The isolated suite passed 77 tests (six new handoff cases plus 71 existing regressions). No live reviewer workspace was generated here because the acquired files are on the operator's host. Independent review and submission-to-reference conversion remain outstanding; no change to corpus admission, automatic model qualification or training authorization. See E-SPEECH-113.

### Timing review return validation

Use `uv run python -m gobshite.synthesis_ivie_submission REVIEW_DIRECTORY PACKET_BASENAME SUBMISSION_JSON` to validate a returned independent review. The submission schema `gobshite.ivie-timing-submission.v1` requires `packet_sha256` (canonical benchmark JSON digest), `training_authorized: false`, `independence_evidence`, and `tasks` accounting for every packet task. Each row binds `task_id` and `audio_sha256`, has status `reviewed` with ordered non-overlapping `clips` (native integer start/end, 3–25 seconds, each with ordered `spans` of start/end/kind word, uncertain or nonword), or status `unusable` with empty clips and a reason. Audio hashes and native clocks are rechecked before storing a content-addressed submission. Acceptance is structural, not proof of independence or benchmark qualification. Reference conversion, alignment and review UI remain outstanding. New synthetic tests added but not executed in this development environment.

### Local provisional ASR timing proposals

For development and assisted timing work (not an independent held-out reference), the new local proposal runner reads the pinned review packet and verifies each original WAV hash and clock. It uses the existing local StemLab `PinnedASR` adapter, an explicitly provisioned model directory and expected snapshot digest, and an explicit CPU/CUDA device; no implicit model download, external service or training. Native mono 16 kHz blocks go directly to ASR; other supported formats use the existing temporary 16 kHz analysis copy, with native coordinates preserved by the adapter. Twenty-second nonoverlapping ownership cores include up to two seconds of context on either side, including a final partial core. Only ordered, unflagged words wholly owned by a core, not touching a block edge and with confidence at least 0.8 become proposals; other windows receive explicit status. This is ASR hypothesis timing, not forced alignment to the publisher transcript. Confidence is not calibrated boundary accuracy. The output binds the packet, model, native PCM, analysis-copy and ASR receipt digests and remains explicitly `reference_eligible: false`, `independent_alignment_verified: false`, `training_authorized: false`. Up to 32 tasks, 128 blocks and 128 MiB input audio per run; the existing 2 MiB review JSON output bound applies. Temporary audio is removed. Do not share these outputs with the independent held-out timing reviewer; assisted annotations are development material unless a separately established independent protocol justifies their use. The proposal schema is distinct from the submission schema and cannot directly pass the submission validator.

```sh
mkdir -p ~/gobshite-corpora/ivie-timing-proposals
uv run python -m gobshite.synthesis_ivie_proposals ~/gobshite-corpora/ivie-timing-review timing-packet-PACKET_SHA256.json ~/gobshite-corpora/ivie-timing-proposals --model /absolute/local/asr-snapshot --model-sha256 MODEL_SNAPSHOT_PIN --device cpu
```

Use actual local packet/model names and the existing `synthesis_shared.snapshot` fingerprint. The proposal directory must be separate from the blinded review and model directories. The current increment adds an offline backend, not the Next.js interface or benchmark reference conversion. The exact committed module compiled and nine isolated helper checks with synthetic dependencies passed; four repository integration tests were authored but not run because checkout is blocked by DNS. No live inference or acoustic qualification performed (E-SPEECH-115).

### Authenticated IViE timing panel bridge

The existing Next.js `/api/review` endpoint now recognizes `ivie-packet`, `ivie-detail`, `ivie-audio` and `ivie-submit`. Configure the host-only environment `GOBSHITE_PANEL_IVIE_ROOT` to the absolute dedicated blinded reviewer directory and `GOBSHITE_PANEL_IVIE_PACKET` to the actual `timing-packet-<sha256>.json` basename, alongside the established absolute `GOBSHITE_PANEL_PYTHON`, loopback origin and bearer token. There is no browser-controlled filesystem path, subprocess command, source catalogue or proposal-directory selection. Packet listing returns only task IDs, hashes and clocks. Detail and audio requests bind the packet digest and task ID, recheck the native WAV hash and clock, and expose a maximum 512-bin waveform and optional pinned untimed transcript or the original WAV. Existing private/no-store response and range handling apply. The panel retains the existing 8 MiB WAV response cap, 256 KiB submission body cap and serialized 120-second subprocess boundary; recordings above the audio cap must use the existing offline review workflow until bounded clip delivery is implemented. Submissions reject unexpected fields and delegate full clock and task accounting to the existing submission validator, returning its immutable receipt without qualification or training. Use a reviewer-controlled deployment and keep private acquisition and prediction directories inaccessible to the reviewer: sharing the ordinary control-panel token may grant other existing panel capabilities, and this bridge alone does not establish independent access roles. The visible timing editor, draft/recovery interface, browser integration and reference conversion remain outstanding. Eight isolated Python checks with synthetic dependency substitutions passed; the actual repository Python and Node regression tests were authored but not executed (E-SPEECH-116).

### Independent timing editor

Open `/ivie` on the existing loopback Next.js control panel (also linked from its sign-in screen). Configure the host-pinned blinded packet as above and use the configured local token. The separate workspace lists tasks, verifies the full WAV SHA-256 before playback, shows a waveform and optional untimed transcript, and supports sample-coordinate clip and word-span editing, playhead-based word boundaries, playback, explicit unusable reasons and whole-packet confirmation. Word spans start blank; no automatic timing suggestions or prominence labels are loaded. Private draft JSON export and restore preserve unfinished edits bound to the original packet and audio hashes; store these files privately, since they are not automatically saved on the server. The editor checks the content-addressed submission receipt against the exact submitted JSON. Browser playback stop is approximate, while stored boundaries are integer samples. Direct waveform boundary dragging, server-side draft persistence, independent access roles and conversion of returned reviews to benchmark references remain outstanding. The existing media and body size caps still apply. Use the offline submission workflow for recordings the browser cannot load. See E-SPEECH-117 for isolated helper and synthetic component evidence; full Next.js integration remains unverified.


### Convert accepted independent IViE timing returns into a benchmark reference

Run this step only on the private source host after independent timing review and acceptance; it must not run in the blinded reviewer deployment. It accepts the source directory and private `timing-binding-<sha256>.json`, separate reviewer directory, pinned packet basename and accepted `timing-submission-<sha256>.json`, plus a private JSON config containing exactly `pipeline_sha256`, `excluded` (with `pcm_sha256`, `source_group_sha256` and `speaker_group_sha256` arrays) and `annotation_evidence`. The latter must attest complete independently reviewed word/uncertain/nonword coverage in selected clips and that the publisher prominence tier applies to the reviewed speech, including speaker scope in paired speech. The operator must establish this evidence and the held-out exclusions before evaluating the model. The converter cannot independently establish either fact.

```sh
uv run python -m gobshite.synthesis_ivie_reference SOURCE_DIRECTORY BINDING_BASENAME REVIEW_DIRECTORY PACKET_BASENAME SUBMISSION_BASENAME CONFIG_JSON
```

The offline converter rechecks the acquisition receipt, frozen catalogue denominator, exact source metadata, private binding, original WAV and prominence file hashes, native clocks, and the reviewed WAV and optional untimed transcript copies. It accounts for incomplete, too-short and unusable recordings; it rejects ambiguous prominence/hesitation points on clip boundaries or outside a unique reviewed word, unsupported labels, overlapping source slices and declared training/development group or PCM overlap. Publisher marks are mapped onto independently reviewed spans without manufacturing a publisher orthographic tier. Reviewed uncertain spans or hesitation-marked words remain uncertain. Absence of a prominence mark yields a negative label only within the attested reviewed speech scope; completeness and speaker attribution are not independently verified by the program. The private content-addressed reference and its canonical JSON digest are compatible with the existing prominence benchmark. No model execution, qualification, corpus admission or training is authorized. Do not commit or distribute the reference or source bindings. Synthetic tests have been authored but not executed because the direct checkout remains unavailable. See E-SPEECH-118.
