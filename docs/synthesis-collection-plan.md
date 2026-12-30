# Multi-source regional speech collection

Gobshite can gather discovery clips from up to 32 independently authorized
source/programme schedules on the existing idle daemon worker. This expands
the existing single-source receiver without starting parallel model workers,
inventing permissions, or training synthesis models. SonicMoves owns training.

## Configuration

Prepare one private pinned synthesis schedule per authorized source/programme
window using [scheduled discovery](synthesis-schedule.md), with its own
explicit grant and dedicated discovery retention directory. The optional
[full analysis](synthesis-analysis-queue.md) settings remain per source.
Choose source regions according to the actual source provenance and intended
coverage, not presumed speaker dialect. Prefer varied local conversations
and interviews over music-heavy programmes or syndicated news. The existing
`radio-sources` catalogue provides research leads, not permission to record.

Set `GOBSHITE_SYNTHESIS_COLLECTION_PLAN` to a private canonical absolute JSON
path and unset `GOBSHITE_SYNTHESIS_SCHEDULE`. Example (replace all paths and
digests with actual reviewed values):

```json
{
  "schema": "gobshite.synthesis-collection-plan.v1",
  "interval_seconds": 60,
  "sources": [
    {
      "region": "north-east",
      "config": "/private/collection/north-east-interview.json",
      "config_sha256": "<canonical JSON digest>"
    },
    {
      "region": "scotland",
      "config": "/private/collection/scotland-conversation.json",
      "config_sha256": "<canonical JSON digest>"
    },
    {
      "region": "south-east",
      "config": "/private/collection/brighton-interview.json",
      "config_sha256": "<canonical JSON digest>"
    }
  ]
}
```

The interval is the minimum gap between finished source batches (60–3600 s);
each child retains its own cadence, receive duration, timeout, model pins,
grant validity window, byte/clip limits and expiry. Region names are explicit
lowercase ASCII target labels. They are scheduling hints, not accent labels or
approved dataset statistics. Existing native capture receipts retain source
identity, programme and contextual catalogue evidence. No invented speaker
attribution is added.

Each child config and permission digest must be unique. Keep all queue
directories separate from each other, scratch, the daemon workspace, and
every protected input (including other sources' model/config/grant paths).
Identical scratch roots and read-only model inputs may be shared, since one
child at a time uses a unique temporary directory. The inventory is pinned
before launch. Cross-source path conflicts or changed child configuration
block the plan; a missing, expired, revoked or not-yet-valid grant defers
only its own source. No new grant is generated automatically.

## Rotation, capacity and recovery

At each eligible idle boundary choose the least recently attempted region,
then the least recently attempted source in that region. This prevents a
region with many stations from dominating reception attempts. Skip sources
whose own cadence is not due, whose current grant is invalid, or whose
queue lacks room for another minimal eligible PCM region and has no full-
analysis backlog. This is a conservative capacity check, not a guarantee of
sufficient space for metadata; normal queue storage checks still apply.
If a full queue has an unanalysed backlog and remaining byte capacity, the
child rechecks capacity and runs only the bounded local analysis batch, without
receiving new audio or refreshing programme feeds. A full queue without eligible
analysis returns a zero-exposure retention-full outcome if invoked directly.
Neither outcome counts as newly screened material or a yield observation.
No source can evict valid recordings belonging to another source.

One attempted batch per controller tick; ordinary queued jobs and existing
radio ASR retain priority. Rotation and global cadence derive from persisted
per-source reservation timestamps, so restarting the daemon does not reset
fairness. Source failures block their own reservation until explicit local
recovery; other authorized sources remain eligible. A crashed child retains
the existing worker lease protection. The plan is reread during execution;
a changed or missing plan stops the parent-owned child.

The private daemon status contains a plan binding and one
`synthesis-source-<SHA256>.json` per source configuration path, with the
existing aggregate counters and no audio or transcript contents. A plan
change requires inspecting and archiving the plan binding while stopped.
Keep each source reservation; do not rename a source config to bypass a
blocked reservation. Switching from/to a single-source schedule requires
inspecting and archiving the previous mode's binding/status explicitly.
Expired or revoked queues still require the independent retention maintenance
described in [private discovery review](synthesis-pending.md). Gathered
regions remain provisional; balancing attempts does not prove coverage of
speakers, accents, phonemes or usable training hours.

## Validation

Run `python -m pytest tests/test_synthesis_collection_plan.py
tests/test_synthesis_schedule.py tests/test_synthesis_pending.py
tests/test_synthesis_daemon.py` on the host. The new tests exercise persisted
region rotation, global pacing, full queue backpressure, future/revoked
grants, isolated failures, path separation and changed config/mode guards.
They use synthetic source configs and mocked capture subprocess execution.
Real radio throughput, actual permissions, source availability, model
qualification and approved corpus coverage remain host-side tasks.

## Adaptive coverage and yield (optional)

To target gaps in current retained regional material, add this object to the
collection plan. Include exactly one target per configured region.

```json
{
  "adaptive": {
    "target_pending_seconds": {
      "north-east": 600,
      "scotland": 600,
      "south-east": 600
    },
    "max_wait_seconds": 7200
  }
}
```

Targets are 30–86400 seconds of **currently retained provisional native PCM**
per region, not historical hours or approved synthesis examples. The maximum
wait is 900–86400 seconds and is a priority threshold for eligible sources,
not a guaranteed service deadline. A source with no previous attempt is
sampled first (prefer an unvisited region). Overdue eligible sources then take
priority, oldest first. Otherwise the greatest relative regional shortfall
wins, with recent source yield as a tie breaker. When every eligible region
meets its target, ordinary least-recently-attempted rotation resumes.
The yield proxy combines 40% recent speech-event fraction with 60% normalized
retention count (three seconds per newly retained clip divided by screened
seconds). Only the latest valid successful run is used; missing or zero-
screened observations are unknown, with a neutral ranking prior. This proxy
is not measured retained duration, model quality, or verified training yield.

The controller writes `synthesis-collection-coverage.json` at eligible
planning boundaries, with the pinned plan digest and snapshot timestamp.
It reports aggregate pending seconds/clips, analysed seconds/clips (presence
of a receipt, not acceptance), regional shortfall, live source counts and
mean observed yield. Non-due sources' active material contributes to coverage;
missing or revoked grants do not. The query reads bounded scalar clock fields
and byte lengths from each private SQLite queue, never returning audio,
transcripts or per-speaker details. Expired rows are purged through the
existing queue lifecycle. The report is a snapshot, not an authorization
receipt, and does not claim phonetic, speaker or true dialect balance.
Existing per-source and global cadence, capacity checks, recovery and
permission gates still apply. Omitting the adaptive object now uses the built-in adaptive policy: 300 pending seconds per region and a 3600-second maximum wait. Adding it changes the plan pin; follow the explicit
stopped-worker binding recovery above.

Regression tests include `tests/test_synthesis_collection_metrics.py` and
adaptive cases in `tests/test_synthesis_collection_plan.py`. Measure actual
collection yield on authorized host runs before tuning targets. Future work:
independently reviewed phonetic/lexical coverage, analysis-only scheduling,
longer-term yield histories and broader source adapters.

## Linguistic coverage targets

Add `linguistic_targets` inside the adaptive policy to steer collection
towards particular speech features. The target inventory is curated locally;
the examples below are illustrative, not claims that phrases or phonemes
uniquely identify a dialect. Use opaque feature IDs in reports.

```json
{
  "adaptive": {
    "target_pending_seconds": {"north-east": 600, "scotland": 600},
    "max_wait_seconds": 7200,
    "linguistic_targets": {
      "north-east": {
        "expression-01": {"kind": "phrase", "tokens": ["how", "ay"], "min_clips": 5},
        "phone-pair-01": {"kind": "phones", "tokens": ["a", "ɪ"], "min_clips": 5},
        "delivery-01": {"kind": "pitch-rise", "tokens": [], "min_clips": 5}
      },
      "scotland": {
        "delivery-02": {"kind": "pitch-fall", "tokens": [], "min_clips": 5}
      }
    }
  }
}
```

Configure at most 32 targets per region and 128 in total; target counts
are 1–100 clips. Phrase and phone sequences have 1–8 tokens. Normalize words
with the existing shared lexicon normalization. These targets must be
supported by independently curated linguistic material before claiming
regional associations. They are collection hints only.

The controller reads existing full-analysis receipts, not additional audio,
from currently permissioned queues. It binds the stored receipt hash,
schedule digest, discovery record identity, native range, declared PCM hash,
grant digest, expiry and analysis input hash. This is a metadata check,
not a rehash of the native waveform; the existing inspection and transfer
checks still apply. Each scan reads at most 32 earliest-expiring analysed
clips and 8 MiB of metadata per source. No extra inference, recording,
transcript storage or changes to expiry. A changed receipt blocks that
source from the coverage pass. Partial scans are marked truncated; repeated
scans may inspect the same clips until expiry/transfer. Counts are lower
bounds for the sampled queue, not unique speakers or verified training data.

A phrase match requires adjacent, unflagged ASR words with confidence >=0.8,
inside the core and away from block edges, gaps <=250 ms, and continuous
single-cluster diarization over the phrase. Phone sequences match only
within an eligible ASR word, against the greedy phone hypothesis. Pitch
rise/fall requires >=300 ms within an eligible word, >=12 high-confidence
voiced frames and a median first-to-last-third difference of at least three
semitones. Sparse, nonmonotonic or discontinuous pitch samples do not match.
These initial heuristics do not establish pronunciation, speaker identity,
emotional state, correct alignment or dialect. A target counts at most
once per scanned clip. Repeated recordings may still inflate counts;
independent reuse screening remains essential.

The regional coverage report adds an optional linguistic section with
scanned clip count, truncation flag, matched/target/shortfall counts by
opaque target ID and an explicit hypotheses-only flag. No text, phone
sequence or pitch frame is copied into daemon status. With scanned evidence,
the greater of duration shortfall and mean relative linguistic shortfall
drives priority; for sources with observations, recent speech yield is
blended equally with the match rate for currently unmet features. Regions
without scanned receipts continue using duration targets. Exploration,
overdue priority, capacity, source cadence and live grant checks are
unchanged. Missing matches do not prove absence of a feature in a region.

See `tests/test_synthesis_linguistic_coverage.py` and the adaptive metrics
and collection plan tests. A real authorized pilot and independent reviewers
must calibrate the lexical, phone and pitch heuristics before they can be
used as training acceptance criteria. Do not automatically approve clips
or generate speaker labels from these targets.

## Generate target inventories

Use the [offline research-backed inventory compiler](synthesis-target-inventory.md)
to populate the optional linguistic target object from documented vocabulary
and pronunciation hypotheses, keeping a separate evidence report.


## Closed-loop research corpus feedback

Adaptive collection is enabled by default. Supply the private corpus and
qualification identities in the collection plan to connect the existing
research corpus to the collector. No separate feature toggle, manual index
initialization or refresh command is required. Use the same curated
`adaptive.linguistic_targets` inventory as the review worklist.

```json
{
  "research_corpus": {
    "registry": "/private/research-registry/corpus.sqlite",
    "qualification": "/private/qualification.json",
    "qualification_sha256": "<canonical qualification digest>"
  }
}
```

Add this object alongside the existing plan keys, not in place of the
source schedules. The registry must already exist, in its own private
directory outside the workspace, scratch, model, source queues and
configuration trees. The qualification is a pinned local report, outside
the writer trees. Never discover arbitrary databases or create a corpus
from the collector. The existing explicit stopped-worker plan pin recovery
applies when binding these paths. Source authorization and retention
limits remain unchanged.

At an eligible adaptive planning boundary, the collector advances the
default coverage index by one bounded batch (32 rows, up to 128 MiB of
input), then consumes the aggregate counts. A complete single-qualification
index subtracts approved feature counts from the target quotas; provisional
pending matches reduce further discovery demand separately. Remaining
feature shortfall outranks ordinary backlog deficit during exploitation,
and matching yield breaks ties. Exploration and overdue service still
take priority, preventing starvation; due time, capacity, and current
collection grants still gate every source. No extra inference or audio
copies are created. This prioritizes collection; it does not stop all
collection when targets are met.

If the index is partial, mismatched, or unavailable, the scheduler
continues ordinary adaptive collection without corpus feedback. The
counts-only collection report records the feedback status and, when
available, approved coverage and outstanding index work. Phone and pitch
counts remain provisional acoustic evidence, not verified pronunciations.
The report contains no PCM, transcripts, speaker IDs or registry paths.
No automatic grants, promotion, training or source activation occurs.

Tests: `python -m pytest tests/test_synthesis_collection_feedback.py
tests/test_synthesis_collection_metrics.py tests/test_synthesis_collection_plan.py
tests/test_synthesis_coverage_index.py`.


## Historical source-yield prediction

Historical yield learning is enabled automatically for every scheduled
source. The existing atomic scheduler status stores up to 64 successful
nonempty collection observations over the last 30 days. Legacy waiting
status imports its last validated run once. A run with no screened speech
window, cancelled run or uncertain/failed reservation is not treated as
zero yield. Genuine screened windows with no useful speech do contribute
zero. History is bound to the exact schedule digest; a changed schedule
must go through the existing stopped-worker recovery and cannot silently
reuse a different source or programme's history.

The forecast uses the existing speech-event and retained-region yield proxy,
with exponential recency weighting (seven-day half-life). Six four-hour
UTC collection-start buckets estimate time-of-day variation; each bucket
shrinks toward the source-wide mean with three pseudo-observations, so
sparse evidence does not dominate. These are collection-time buckets, not
verified broadcast timestamps. The source schedule already binds the
station and optional programme. There is no extrapolation across grants
or configurations, or automatic expansion of authorized time windows.

The adaptive rank uses predicted yield when available, otherwise the latest
valid observation or the existing neutral prior. Research target shortfalls,
exploration, overdue service, live permission, capacity and cadence remain
higher-priority constraints. Regional coverage reports retain the latest-run
mean and separately report historical sample count, forecast source count
and mean predicted yield. All observations are aggregate counters; no
extra recording, inference, corpus duplication or model training occurs.
This proxy measures discovery productivity, not approved corpus yield or
calibrated linguistic accuracy. Approved-clip yield attribution and
cross-window validation of prediction performance remain future work.

Tests: `python -m pytest tests/test_synthesis_yield_history.py
tests/test_synthesis_schedule.py tests/test_synthesis_collection_metrics.py
tests/test_synthesis_collection_plan.py`.


## Learning from approved research recordings

With the existing corpus binding, the collector automatically incorporates
confirmed approval outcomes. The coverage index upgrades its derived
record format from v1 to v2 and rebuilds in bounded batches; native audio,
review decisions and registry schema are unchanged. No new feature flag,
manual reset or model is required for an unchanged inventory.

Only a current approved, indexed clip with scheduled discovery provenance
can contribute. Its capture receipt's collection-grant digest and the
scheduled-analysis policy digest must identify the exact current source
schedule, its reviewed region must match the collection target, and its
receipt time must fall inside exactly one successful retained history run.
This identifies the collection window, not a verified broadcast time.
Older/manual recordings or ambiguous windows still contribute ordinary
corpus coverage but cannot receive source attribution.

Confirmed approved seconds are capped at the screened duration of each
matched run. A recency-weighted fraction uses the historical exposure,
double weight for the current four-hour UTC bin and a 30-second smoothing
prior. It adds a bounded positive bonus to existing yield estimates:
`score += 0.25 * (1 - score) * confirmed_fraction`. No approval is
inferred from missing, pending or rejected review outcomes; the fraction
is an observed lower-bound proxy, not an unbiased acceptance-rate estimate.
Review latency, history truncation and duplicate material can affect it.
Revoked/expired grants no longer contribute. Incomplete or mismatched
coverage falls back to the ordinary scheduler. Existing exploration,
overdue, permission, cadence and capacity rules remain authoritative.

The public scheduler coverage snapshot contains only regional aggregate
approved seconds, matched run counts and source counts; exact source
attribution and collection timestamps remain inside the private registry
and existing scheduler histories. No additional audio copies or inference.

Tests: `python -m pytest tests/test_synthesis_source_outcomes.py
tests/test_synthesis_collection_feedback.py tests/test_synthesis_coverage_index.py
tests/test_synthesis_yield_history.py`.


## Research corpus diversity

The default incremental coverage index also measures diversity over current
approved recordings within the configured linguistic target regions and
qualification. The derived index upgrades automatically and rebuilds in
bounded batches when its version changes.

For each region, the report includes duration-weighted speaker-alias and
source-ID concentration: distinct count, largest duration share, and
effective count (inverse Simpson concentration). A reviewed speaker alias is
not a verified globally unique identity; alias consistency across reviewers
still matters. Source counts describe recorded origin IDs, not speakers.
Only aggregate figures leave the private index. Private hashed aliases and
source identifiers are not anonymized identities and must remain local.

Source-kind duration follows capture provenance. Three whole-clip
human-reviewed annotation fields are recognized: delivery
(conversational, read, formal, animated, quiet, projected, other);
conversation-context (interview, discussion, monologue, narration,
spontaneous-dialogue, other); recording-conditions (studio, outdoors,
indoor, telephone, remote, other). Unknown or unsupported labels remain
unknown, and multiple incompatible reviewed labels are counted as conflicting.
Model hypotheses and partial-interval notes are not whole-clip evidence.
The report does not infer speaker demographics or acoustic conditions.

When at least five approved clips and thirty seconds of approved material
exist in a region, complete index feedback applies a bounded diversity
adjustment to comparable eligible sources: multiply their exploitation
score by `1 - 0.2 * source_duration_share`. It does not override research
gaps, exploration, overdue priority, permissions, cadence or capacity.
This helps diversify sources, not guarantee diversity of future speakers.
Partial/mixed-qualification feedback continues to fall back to ordinary
collection. The regional report includes diversity counts but no individual
source shares or speaker identifiers.

Tests: `python -m pytest tests/test_synthesis_diversity.py
tests/test_synthesis_source_outcomes.py tests/test_synthesis_coverage_index.py
tests/test_synthesis_collection_feedback.py`.


## Published programme evidence during collection

Native reception automatically retains available bounded ICY station name,
genre and description response headers. These are publisher-reported station
metadata, not track or programme identity. The receiver continues to request
plain audio without interleaved ICY metadata; no additional network request
is made.

When a dated publisher schedule is available locally, bind the existing
snapshot in the source schedule as `"programme_schedule": {"path":
"/private/publisher-programmes.json", "sha256": "<canonical JSON digest>"}`.
This is a data input, not an enable flag. The source plan pins this binding,
and the snapshot is kept outside all collection writer trees. Updating
a pinned snapshot follows the existing stopped-worker plan-change procedure.
An invalid or stale snapshot cannot provide authoritative metadata.

The snapshot contract is:

```json
{
  "schema": "gobshite.publisher-programme-schedule.v1",
  "source_id": "fixture",
  "published_reference": "https://example.invalid/schedule",
  "retrieved_utc": "2026-12-29T08:00:00+00:00",
  "valid_until_utc": "2026-12-30T08:00:00+00:00",
  "programmes": [
    {
      "title": "Example interview",
      "start_utc": "2026-12-29T10:00:00+00:00",
      "end_utc": "2026-12-29T11:00:00+00:00",
      "format": "interview"
    }
  ]
}
```

The example is synthetic. A real snapshot must be curated from a publisher's
dated schedule with explicit timezone offsets; use null for unknown format.
Automatic refresh for explicitly identified XMLTV and JSON-LD publisher feeds is described below.
The bounded reader accepts up to 512 KiB and 1024 entries, with at most
14 days of snapshot validity. Overlapping entries are ambiguous.
The received-time matcher excludes stale snapshots, gaps, overlaps and
matches within two minutes of a programme boundary. It flags conflicting
configured titles. A unique non-conflicting match with an explicit format
supplies a publisher-reported conversation-context lead in the review
worklist. Receipt time and decoder PTS are not on-air time; stream delay,
schedule changes and rebroadcasts can invalidate the lead. Broadcast time
and actual clip context still require review. No match changes collection
authorization or qualifies a clip automatically.

Tests: `python -m pytest tests/test_synthesis_programme_schedule.py
tests/test_synthesis_stream.py tests/test_synthesis_schedule.py`.


### Automatic publisher feed refresh

Instead of a local snapshot path, a source schedule may identify its public
publisher feed directly. For example (synthetic URL and channel):

```json
"programme_schedule": {
  "url": "https://example.invalid/schedule.xml",
  "adapter": "xmltv",
  "channel": "fixture.fm"
}
```

The other adapter is `json-ld`, which accepts a JSON-LD document or HTML
containing structured-data scripts. It selects BroadcastEvent objects whose
publishedOn service identifier exactly matches the configured channel.
XMLTV selects programme elements with the exact channel ID and explicit
numeric timezone offsets. Both require explicit start and end times and
retain only current or upcoming entries. Recognized format categories are
literal publisher reports; unfamiliar categories remain unknown.

The ordinary authorized discovery worker automatically retrieves and
normalizes the feed, retaining a digest-bound snapshot in
`workspace/.gobshite/publisher-programmes`. It reuses the cached snapshot
for six hours, refreshes at the next eligible collection run, and falls
back to the prior snapshot only within its 24-hour freshness window.
No separate refresh daemon, enable flag or manual snapshot rotation is
required. The configured feed locator remains pinned by the source
schedule; the digest of the actual normalized snapshot is carried in each
matching capture receipt. Refreshing the snapshot does not alter the
collection grant or source-plan identity.

Requests are limited to the configured credential-free HTTPS locator,
public unicast DNS results, pinned TLS connections, no redirects, 512 KiB
of response data and a bounded request/read budget. XML DTDs and entities
are refused. No script execution, linked resources or arbitrary website
crawling occurs. The current collection grant is rechecked before and
during retrieval and before resuming audio reception. Missing or failed
feed metadata does not prevent otherwise authorized capture.

Real stations must have a documented publisher feed and exact channel
identifier; no feed URLs are guessed. The adapters have synthetic tests,
not live publisher qualification. Actual station feed discovery and
validation remain follow-up work.

Tests: `python -m pytest tests/test_synthesis_programme_feed.py
tests/test_synthesis_programme_schedule.py tests/test_synthesis_schedule.py`.


### Catalogue-backed publisher schedule discovery

The bundled `publisher-schedules.json` records publisher schedule research
and adapter readiness. The discovery worker automatically selects an exact
source-ID binding when one is available, unless an explicit local snapshot
or feed binding has already been supplied. The existing collection grant
still gates the worker and all network access. A catalogue entry neither
authorizes capture nor activates a station. No arbitrary links are followed.

Research pass on 29 December 2026:

| Source | Publisher reference | Finding |
| --- | --- | --- |
| shmuFM | https://www.shmu.org.uk/fm/schedule | Rendered weekly table with explicit programme intervals; source-specific adapter candidate |
| Bolton FM | https://www.boltonfm.com/schedule/ | Dated day schedules and conflicting listings require a separate adapter |
| Erewash Sound | https://www.erewashsound.com/schedule/ | Weekday sections and holiday exceptions; week identity needs validation |
| Brum Radio | https://brumradio.com/schedule/ | UK-time weekly timetable; complete structured rows not established |
| Florrie Radio | https://www.theflorrie.org/whatwedo/florrieradio/radioschedule/ | Publisher schedule page; timed rows not established in retrieved text |

The shmuFM adapter is selected automatically for this source. It accepts a
unique table with the Time and Monday–Sunday columns and explicit linked
programme intervals. It converts the recurring template using Europe/London,
handles overnight intervals and refuses ambiguous/nonexistent DST clock times.
It does not derive dates from a publisher's claims: generated dates are
explicitly marked as a recurring-weekly-template basis. Its matches return
weekly-template-lead, not scheduled-lead; no programme format is inferred.
Unrecognized layouts, missing timezone data and unavailable feeds degrade
to ordinary metadata fallback. The adapter is constrained to its exact
publisher source and URL.

The publisher pages were verified through publicly rendered web content.
Raw HTML retrieval through the deployed pinned HTTPS client and the
source-specific adapter has not yet been live-qualified. Synthetic fixtures
exercise the expected timetable shape; they are not a claim of live endpoint
compatibility. The other four leads are not automatically fetched because
their parser contracts are not established.

Tests: `python -m pytest tests/test_synthesis_shmu_schedule.py
tests/test_synthesis_programme_feed.py tests/test_synthesis_programme_schedule.py`.


### Bolton FM and Erewash Sound schedule adapters

Publisher pages examined on 29 December 2026:

- Bolton FM: https://www.boltonfm.com/schedule/ and
  https://www.boltonfm.com/schedule/today (also the public Tuesday listing at
  https://www.boltonfm.com/schedule/tuesday). The rendered day pages show
  a weekday/day/month heading, time ranges followed by programme headings,
  and duplicated FM/online listings. The retrieved day-page representations
  were stale; they must not be treated as today's listings.
- Erewash Sound: https://www.erewashsound.com/schedule/. Its rendered
  schedule has Monday–Sunday sections, programme headings and explicit
  start/end times. Holiday-specific entries are visible, but the page does
  not establish an absolute week date.
- shmuFM: https://www.shmu.org.uk/fm/schedule. The publisher's weekly
  timetable remains an undated template.

Bolton's `bolton-daily` adapter accepts only the exact publisher's today
endpoint and requires the day heading to agree with the receiver's current
UK-local weekday, day and month (and year if published). When the year
is absent, it is inferred from the receipt date; this is a
`publisher-day-heading` basis, not an independently dated feed.
Identical repeated listings are deduplicated; conflicting overlapping
entries remain ambiguous. The cache expires no later than local midnight,
so a stale daily page cannot silently become the next day's schedule.
Matches are `dated-page-lead`.

Erewash's `erewash-weekly` adapter requires all seven weekday sections in
order, pairs explicit programme headings and time ranges, and handles
overnight shows. The snapshot is marked as an undated weekly template,
not verified for the current week. Both adapters use Europe/London
timezone conversion and omit nonexistent or ambiguous DST times.
No programme format, individual speaker or broadcast identity is inferred
from a title. The original source bindings and grants remain unchanged.

Both exact-source bindings are selected automatically by the existing
worker. A changed page layout, unavailable IANA timezone data or stale
page degrades to the existing fresh-cache/unknown-metadata fallback.
Brum and Florrie remain research-only leads.

Validation: seven repository regression tests were added in
`tests/test_synthesis_publisher_schedule_pages.py`. Six separate isolated
parser tests ran successfully under Python 3.13.5, using the exact parser
blob (SHA-1 4e361f810b917735150f51c949628b9bfc339894) and copied unchanged
timezone and string-validation helpers. This is not a complete repository
test run or deployed worker qualification. Direct raw HTTP requests to all
three publishers failed DNS resolution in the test environment; the
rendered web observations above establish page structure, not raw adapter
compatibility. No live feed or recording has been activated.


### Extended publisher research and Brum static timetable adapter

Research pass, 29 December 2026: the publisher schedule catalogue now
covers ten station leads, four with automatic adapter candidates.

- Brum Radio: https://brumradio.com/schedule/. An older indexed page
  rendering contains explicit 24-hour time ranges and programme names
  following Monday–Sunday tabs. The fresh retrieved page contains the
  tabs and UK-time marker but no timetable rows. The static adapter is
  therefore a candidate, not a live-qualified integration.
- Florrie Radio: https://www.theflorrie.org/whatwedo/florrieradio/radioschedule/.
  The publisher describes locally produced programmes but provides no
  timed programme rows in the retrieved page text.
- CVFM: https://cvfm.org.uk/index.php/schedule. Timed programme listings
  are visible; raw day grouping and title markup need validation.
- Source FM: https://thesourcefm.co.uk/schedule/ and
  https://thesourcefm.co.uk/our-shows/. Current schedule is an empty shell
  in retrieved text, while the show directory and older indexed results
  provide additional programme leads.
- RadioReverb: https://www.radioreverb.com/schedule/. The schedule includes
  numbered-week variants and weekly shows. The recurrence anchor and
  day association are not established.
- GTFM: https://gtfm.co.uk/schedule/. Ordinary listings provide start
  times, not complete intervals. The dated festive schedule at
  https://gtfm.co.uk/gtfm-christmas-and-new-year-schedule-2026/ demonstrates
  why ordinary weekly templates cannot establish actual broadcast identity.
- ALL FM: https://www.allfm.org/schedule/monday and
  https://www.allfm.org/schedule-tuesday. Daily pages list start times and
  alternating or monthly shows; explicit end times and recurrence anchors
  are missing.

The Brum adapter requires one weekly heading, the complete ordered set
of seven weekday tabs, explicit 24-hour intervals with adjacent titles,
and complete contiguous coverage of all seven days. Incomplete or
changed layouts fail closed. It excludes the separate now-playing widget,
normalizes midnight endpoints, uses Europe/London, and treats the result
as a recurring-weekly-template lead. It infers neither programme format
nor on-air identity. The exact-source binding is automatically selected
during otherwise authorized collection; an empty publisher shell follows
the existing metadata fallback. No browser automation, script execution,
undocumented endpoint or extra network request is added.

The six remaining research-only pages have no automatic binding.
No raw publisher response, current deployed adapter, or new end-to-end
test run has been qualified in this change. Git checkout from the local
test environment was blocked by DNS resolution. Regression fixtures
cover complete and incomplete Brum layouts, midnight endpoints, source
binding and unavailable publisher pages.


### Anchored recurrence and dated programme exceptions

The existing digest-pinned local `programme_schedule` path also accepts
a recurrence document with schema
`gobshite.publisher-programme-recurrence.v1`. It is an operator-curated
representation of documented publisher schedules, not a new network
protocol or a separate enable flag. The ordinary collection worker
expands it into the existing snapshot format and includes the original
recurrence document digest in the capture receipt.

Example (synthetic entries, not real station data):

```json
{
  "schema": "gobshite.publisher-programme-recurrence.v1",
  "source_id": "fixture",
  "published_reference": "https://example.invalid/schedule",
  "retrieved_utc": "2026-12-29T08:00:00+00:00",
  "valid_until_utc": "2027-01-05T08:00:00+00:00",
  "valid_from_date": "2026-12-28",
  "valid_through_date": "2027-03-31",
  "rules": [
    {
      "kind": "weekly",
      "anchor_monday": "2026-12-28",
      "interval_weeks": 2,
      "weekdays": [1],
      "title": "Fortnightly conversation",
      "start_minute": 660,
      "end_minute": 780,
      "format": "discussion"
    },
    {
      "kind": "monthly",
      "ordinal": -1,
      "weekday": 1,
      "title": "Last Tuesday programme",
      "start_minute": 840,
      "end_minute": 960,
      "format": null
    }
  ],
  "exceptions": [
    {
      "date": "2027-01-01",
      "programmes": [
        {
          "title": "New Year special",
          "start_minute": 600,
          "end_minute": 720,
          "format": null
        }
      ]
    },
    {
      "date": "2027-01-02",
      "programmes": []
    }
  ]
}
```

Rules use Europe/London wall time. Weekdays are 0 (Monday) through 6
(Sunday); interval_weeks supports 1–8 weeks, anchored to an explicitly
documented Monday. The numbered week must be resolved from publisher
evidence before constructing the anchor. Monthly ordinal supports first
through fifth and -1 (last); a nonexistent fifth weekday produces no
occurrence. Start/end minutes are explicit, and ordinary overnight slots
may extend into the next day. Full-day dated replacements supersede all
ordinary rules for that date; an empty replacement cancels the ordinary
schedule. An ordinary overnight show crossing into a replacement day
is conservatively suppressed in full. Replacement rows cannot extend
beyond midnight. Do not infer unstated shows or fill gaps from adjacent
start times. Conflicting overlapping rows remain ambiguous at matching
time.

Expansion is bounded to the next 24 hours, clipped to the document's
freshness and local validity end. It rejects missing anchors, duplicate
rules and exceptions, stale inputs and invalid times. Ambiguous or
nonexistent local clock times at DST transitions are omitted. Source
grant scope, programme conflict checks and the existing receipt-time
boundary guard remain unchanged. A match is a
`recurrence-template-lead`, not proof of actual broadcast identity.
Publisher-specific recurrence anchors and holiday replacement data
must still be established before enabling the corresponding adapter;
none have been invented for RadioReverb, GTFM or ALL FM.

The Brum adapter dispatch regression from the previous change was
also corrected: its exact-source branch is now reachable rather than
falling through to JSON-LD parsing.

Tests: `python -m pytest tests/test_synthesis_programme_recurrence.py
tests/test_synthesis_brum_schedule.py tests/test_synthesis_programme_schedule.py
tests/test_synthesis_programme_feed.py`. Local checkout is blocked by DNS;
the added regression cases and full suite have not been run here.

### Dated publisher evidence: festive 2026 case study

GTFM's [published festive schedule](https://gtfm.co.uk/gtfm-christmas-and-new-year-schedule-2026/) supplies explicit programme intervals for 29–31 December 2026 and 1 January 2027. The bundled recurrence document records those dates only; the New Year's Eve overnight interval is split at midnight and the 1 January overnight programme is retained only within the validity window. Unlisted early-morning periods stay unknown. It expires at 2027-01-02T00:00:00Z; the publisher says ordinary schedules resume 2 January. The ordinary worker uses this finite evidence automatically for GTFM when no explicit snapshot or feed binding is present. No new station activation occurs. RadioReverb's numbered-week listings and ALL FM's alternating/monthly start times do not resolve anchor and endpoint requirements; no recurrence rules were invented. These sources and limitations are recorded in [the paper bibliography](paper/references.md). Three regression tests added; no live audio or full-suite execution in this change.


### Rolling collection-efficiency measurements

Every normal adaptive coverage report (`synthesis-collection-coverage.json`)
now includes an `efficiency` section. It uses the existing bounded
successful-screening histories of live, pin-checked sources, including
earlier completed runs preserved after a failed or uncertain latest run.
It does not change source cadence, permission checks or queue admission.

Per region, the report pools screened seconds, event-screened speech
seconds and retained clip counts; reports successful screening runs,
earliest/latest run times, sources with/without exposure, invalid or
overlapping source histories and sources at the 64-sample cap; and computes:

- speech-event fraction = event-screened speech seconds / screened seconds;
- retained clips per screened hour = 3600 * retained clips / screened seconds;
- observed matched approved seconds per screened hour =
  3600 * currently attributable approved seconds / screened seconds.

The latter is available only from complete, current research corpus feedback
within the configured qualification and regional target scope. It uses
the existing exact source/grant/analysis-policy and unique receipt-time
run attribution, capped by screened run exposure. Missing feedback is
null, not zero. Complete feedback with no matched approvals is zero
observed credit, not a final rejection rate. All ratios are null without
screening exposure. The report excludes invalid/overlapping source
histories and does not expose slot IDs, grant details or recording text.

The scope is a rolling subset of up to 64 successful samples per source
and 30 days by completion time, restricted to currently live sources.
It is not a lifetime counter, exhaustive thirty-day history, or
matched-budget comparison. Review delay, revocation and unassignable
clips affect observed approvals. Review effort and elapsed compute time
are not measured by this section. Keep the existing plan digest and
report observation time with any locally preserved research snapshot.
Do not infer measured improvements from synthetic tests.

See [manuscript §5.1](paper/manuscript.md#51-exposure-normalised-descriptive-measurements)
and evidence entry E-SPEECH-003. The metric check is automatic with the
normal coverage report; no new configuration or activation is needed.


### Persistent collection observations and prospective study arms

Normal multi-source collection automatically records counts-only attempts in
`workspace/.gobshite/synthesis-collection-observations.sqlite`. A durable
reservation precedes capture and the validated result finalizes it after
the source status commit. Failed or interrupted attempts cannot contribute
invented exposure. The private ledger retains configuration/source-slot
fingerprints, target region, run times, state and validated aggregate counts,
not audio, text, speaker identities, grant contents or URLs. It is capped at
32,768 records; a failed reservation prevents unrecorded capture. Archive
deliberately with the daemon stopped; preserve previous ledgers and do not
silently reset an ongoing study.

Adaptive collection remains the default. To run a deliberate comparison,
add a study object to an otherwise authorized plan, e.g. (illustrative ID):

```json
"study": {
  "id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "arm": "adaptive",
  "screened_budget_seconds": 3600
}
```

The second arm uses `rotation` with the same study ID, budget and every
other plan field unchanged. Rotation orders eligible sources by least
recently served region and then source. Both use the same permission,
cadence and capacity gates. Study arms halt at the first exact whole-run
budget boundary or when the recorded prefix has unknown exposure or
overshoots. Choose a budget compatible with the configured screening
windows; a run is not clipped or prorated to meet the budget. Invalid
source status or missing matching observation also blocks study continuation.

Plan binding remains immutable. Switching arms requires the documented
operator recovery/archival workflow while stopped, preserving original
source statuses and the ledger; never simply edit a running plan or remove
a reservation. Start each arm with a documented comparable initial state
and retain the original plan and source configuration digests. Review
authorization, timing, queue state and independent evaluation before
running a real study. No live study is started by this implementation.

The read-only offline comparison accepts the two exact plan digests:

```sh
python -m gobshite.synthesis_collection_observations --ledger /absolute/path/to/synthesis-collection-observations.sqlite --adaptive-plan ADAPTIVE_SHA256 --rotation-plan ROTATION_SHA256
```

Exit 0 means both arms reached the same predeclared exposure budget;
exit 2 means incomplete comparison. It reports retained clips per screened
hour, their difference, speech-event fraction and regional exposure/counts.
These are discovery proxies, not approved audio yield or causal effects.
See manuscript §5.2 and evidence E-SPEECH-004. A confirmatory experiment
still needs matched initial conditions, balanced time blocks, reviewed
outcomes, review effort and uncertainty estimates.


### Review outcome follow-up and labour

When recording a final human review through the existing `Corpus.review` API,
supply `active_review_seconds` when actually measured or reported by the
reviewer (positive finite seconds, up to 86,400). Omitted values remain
unknown. It is recorded atomically with the immutable decision, not calculated
from elapsed wall-clock time, and is omitted from the SonicMoves manifest.

For new comparative study plans, include the same
`"review_followup_seconds": 86400` (example: one day) in both study objects
before capture. Older plans remain readable; choosing a horizon afterwards
is explicitly marked retrospective. New run reservations carry the exact
collection permission SHA-256 in addition to their config binding; old
unbound runs cannot contribute qualified attribution.

Run the private, offline report against the same intended research registry
and pinned qualification for both arms, once screening and follow-up mature:

```sh
python -m gobshite.synthesis_review_followup --ledger /absolute/path/to/synthesis-collection-observations.sqlite --registry /absolute/path/to/research.sqlite --qualification /absolute/path/to/qualification.json --qualification-sha256 QUALIFICATION_SHA256 --adaptive-plan ADAPTIVE_SHA256 --rotation-plan ROTATION_SHA256 --followup-seconds 86400
```

The command reads existing local files only, does not initialize a registry,
checks the qualification and live rights, and bounds input to 5,000 matching
corpus rows and 128 MiB of metadata/approved PCM. It reports per-arm, target
region and private run counts; approved/rejected decisions by cutoff,
unresolved decisions, currently qualified approved seconds capped by screened
run exposure, and separately reported active-review effort and latency.
It suppresses labour-normalized rates when any matched completed decision
lacks a duration and comparison rates if follow-up or permission binding is
incomplete. Exclude private run fingerprints from public figures. The
provided corpus may be incomplete and effort on unstaged or unresolved
items is not measured; these are descriptive observations, not total reviewer
cost or causal effects. See paper §5.3, Figure 6 (F-11) and E-SPEECH-005.


### Reproducible manuscript chart staging

Generate the planned empirical figures from existing private reports, without
starting a collection run or accessing the corpus again:

```sh
python -m gobshite.synthesis_research_figures --coverage /absolute/path/to/synthesis-collection-coverage.json --review /absolute/path/to/review-followup.json --output /absolute/path/to/new-private-figure-bundle --evidence-class repository-reported
```

Supply either or both reports, depending on availability. The follow-up
report is the JSON output from `synthesis_review_followup`. Use
`--evidence-class synthetic` for generated fixtures. The destination must be
new, canonical and private; do not place it in a public repository.
The generator creates up to ten SVG/CSV panel pairs across F-06–F-08,
with a manifest binding source report bytes, plotting code and generated
assets. It recomputes or verifies rates, distinguishes zero from missing
data, and withholds small groups. See [figure register](paper/figures.md)
for exact staging thresholds, panel definitions and release review.
No per-source/run identifiers or raw material is emitted in plotting tables.
The report's evidence class is a declaration, not an independent validation.
No live inputs are included in this change. All future publication figures
must undergo confidentiality, scientific and visual review before inclusion.


### Recovering fragmented speech and avoiding repeat discovery clips

The default provisional region selector merges adjacent passing event
segments only across low-music/singing gaps of at most 400 ms each, with
total gap duration at most 10% of the resulting span, at least 3 s of
actual passing speech and no more than 25 s of native audio. The bounded
dynamic programme maximises passing core frames, then minimises bridged
frames and clip count. It never bridges a music/singing failure or a
native core boundary. Raw acoustic event scores remain unchanged and the
screen metadata identifies the selection policy and limits. These are
provisional heuristics, not utterance or speaker labels.

The existing permission-bound queue now uses a non-unique index for
native PCM digest, sample rate and channel layout. Exact repeat audio
does not consume another live queue slot or extend the original expiry;
the original receipt and context remain intact. Existing duplicate rows
are not deleted. Identical bytes with different native formats are not
deduplicated, and no comparison crosses permission-bound queues.
An oversized candidate no longer blocks a smaller later candidate
from fitting within the remaining byte budget.

No new authorization or training admission is implied. Independent
StemLab analysis and corpus review still apply. Evaluate recovered
speech and rejected/approved yield on real, independently annotated
audio before claiming improvement. See manuscript §4.2–4.3,
Figure 7 (F-12) and E-SPEECH-007.


### Reuse-aware discovery-analysis priority

The ordinary scheduled full-analysis worker now prioritises diversity in
multi-slot batches. It keeps the earliest-expiring candidate first; a
single-slot batch remains expiry-first. With remaining capacity, the
worker considers up to 12 live unanalysed candidates and eight live
analysed references within the same permission-bound queue, reading at
most 48 MiB of native PCM. It calls the existing StemLab recording
fingerprint API under the pinned runtime; pair results and fingerprints
are transient, not additional persisted audio features.

Candidates with no match detected against the bounded cohort precede
inconclusive and suspected-reuse candidates. The tie-break prefers
underrepresented valid publisher programme leads, then unknown context,
then repeated leads, with expiry-order ties. Programme titles are not
recording identity, and no-match is not proof of independence. Failed or
unavailable detector output is unknown. All candidates retain original
provenance and expiry; no suspected repeat is automatically deleted.
No additional configuration switch, capture activation or training
permission is introduced. See manuscript §4.3, Figure 8 (F-13),
and evidence E-SPEECH-008. Independent live evaluation remains required.


### Acoustic and conversational diversity in the review worklist

The normal review shortlist uses existing StemLab-derived descriptors to
explore pitch range (4/8 semitone boundaries), aligned word-rate
hypotheses (100/180 words per clip minute), and anonymous local turn
patterns. Supported bins receive diminishing priority with each selection
within a region. Existing linguistic targets, rarity and approved-context
deficits retain precedence; no feature switch is required. Unknown,
overlapping or insufficient evidence is not a conversational label.
These are provisional pilot bins; they do not infer identity, dialect,
emotion, spontaneity or validated utterance style.

Explicit publisher format labels from valid weekly, dated or recurrence
schedule leads now propagate into the review context as publisher-reported
claims with their original receipt digest. They do not establish actual
broadcast identity or clip-level content. Stale, ambiguous and conflicting
schedule leads cannot supply a format claim. Original review and admission
gates are unchanged. See manuscript §4.3, Figure 9 (F-14) and E-SPEECH-009.


### Default regional discovery targets

Ordinary multi-source plans without an explicit linguistic inventory now
use bundled contemporary lexical evidence and shared acoustic probes by
default. The generator reads the packaged profiles, lexicon and source
registry only, not an external pack. It excludes invented entries,
deduplicates normalized phrase surfaces per geographic region, ranks
attested/referenced before illustrative entries, and retains shared
regional associations rather than asserting exclusivity. Four common
acoustic probes per region and up to six lexical slots fit the existing
128-target budget. Each initially seeks two clips. Explicit inventories
remain authoritative; declared studies without targets remain unchanged.
The review worklist uses the plan inventory when no targets are supplied.
Coverage includes policy, target and source digests and evidence counts.
The independent inventory audit for all twelve bundled regions has 113
target slots. See manuscript §3, Figure 10 and E-SPEECH-010. A lexical
hit is a review lead, not verified regional usage; no collection grant
or training admission changes.


### Regional target revision v2

The bundled inventory now adds reference-backed lexical leads from the
2022 dialect atlas and local guides. Each remains a provisional surface
search cue. The five northern/Midlands target regions additionally
receive the paired `word-phones` probes `["cut","ʊ"]` and
`["cut","ʌ"]`; the first token is the normalized ASR word and subsequent
tokens must occur consecutively in the greedy phone hypothesis for that
same safe aligned word. Both variants receive equal target counts. These
are hypotheses, not a diagnosis of a vowel merger, speaker origin or
phonetic ground truth. Shared four-probe baseline and existing 128-slot
cap remain; the paired probes consume ten additional slots in the
12-region configuration. Explicit inventories and existing declared
studies remain authoritative. Figure 11 preserves the v2 configuration
audit; Figure 10 records v1. Live model token support, hit rates and
pronunciation accuracy need qualification.


### Regional target revision v3

The default inventory retains the shared and existing CUT probes, then
allocates source-backed lexical entries, additional pronunciation
pairs, and finally illustrative entries. The new `word-phones-exact`
kind compares the entire greedy-phone sequence for the specified
safe aligned word, not a substring. BATH, FACE, GOAT and non-prevocalic
/r/ each use two positive hypotheses for bath, day, go and hard,
respectively. Both variants are allocated together with equal quotas,
or neither is allocated. No match, omitted tokens or missing evidence
are not evidence of an opposite realization. Exact token support
depends on the pinned StemLab model and is not yet live-qualified.
The 128-slot global ceiling is unchanged; all 34 source-backed lexical
slots remain in the 12-region configuration. See Figure 12 and
E-SPEECH-012. This does not change capture permissions or admission.


### Pronunciation qualification

The default full-analysis worker logs the number of complete bundled
whole-word contrast pairs supported by the loaded StemLab phone vocabulary.
This is an advisory capability audit, not an acoustic performance result.

Run the offline command against the same pinned local checkpoint:

```sh
python -m gobshite.synthesis_pronunciation_qualification --model /absolute/path/to/phone-snapshot --model-sha256 PHONE_MODEL_SHA256
```

The output includes the ordered vocabulary digest, exact and
segmentation-equivalent support for both alternatives, and up to eight
candidate equivalent tokenisations per hypothesis. No weights are loaded
and no new inference is performed; StemLab verifies the snapshot.
Segmentation-equivalent matching is experimental and not enabled as the
collection matcher.

To evaluate private annotated receipts, add
`--cases /absolute/path/to/reference-cases.json`. Manifest schema:
`gobshite.pronunciation-reference-cases.v1`, fields `schema`,
`evidence_class` (`synthetic` or `independently-annotated-reported`),
`annotation_protocol_sha256`, `model_fingerprint`,
`vocabulary_sha256` and `cases` (1–512, total input <=32 MiB).
Each case has:

- `family`: foot-strut, bath-trap, face, goat or non-prevocalic-r.
- `reference`: a or b (alternatives in audit output), other or ambiguous.
- `source_group_sha256`, `annotation_sha256`: private reference bindings;
  group by independent speaker/source in the predeclared protocol.
- `start`, `end`: independently annotated half-open native sample interval.
- `observation`, `observation_sha256`: original full acoustic observation
  object and its canonical Gobshite digest; do not regenerate reference
  bounds or labels from the detector.

Keep cases local and obtain annotations independently of detector
predictions. The report is aggregate only, and does not automatically
declare a model qualified. The CUT comparison here uses whole-word
hypotheses rather than the existing substring rule. Reference sources
and limitations are recorded in the paper; no actual corpus imported or
local checkpoint evaluated in this change. Review held-out independence,
denominators, rights and uncertainty before promoting a matcher.


### Local Speech Accent Archive benchmark adapter

Obtain the selected reference audio and available text transcriptions from
the [official download page](https://accent.gmu.edu/download/), review the
applicable terms and keep the originals privately. The adapter does not
download material or scrape participant metadata. Decode the selected
FLAC/MP3 to PCM16 WAV without changing sample rate or channels (for example,
local FFmpeg with `-c:a pcm_s16le`, without `-ar` or `-ac`).
Keep the original and record conversion evidence. The adapter verifies
original and decoded hashes, but does not independently prove decoding
equivalence. The source directory is read-only from the adapter's perspective.

Prepare a JSON manifest with schema
`gobshite.saa-reference-selection.v1`, `rights_acknowledgement` (explicit
local research rights evidence) and `items` (1–32). Each item contains
`id` (archive sample ID), `source_audio` (relative FLAC/MP3 path),
`source_audio_sha256`, `wav` (relative decoded WAV path),
`transcription` (relative TXT path or null), `source_group_sha256`
(independently assigned speaker/source group) and
`conversion_evidence_sha256`. All SHA-256 values must refer to the actual
private evidence; never create placeholder hashes for a live experiment.

```sh
python -m gobshite.synthesis_saa_reference prepare --root /absolute/archive --selection /absolute/private/selection.json --output /absolute/private/prepared.json
python -m gobshite.synthesis_saa_reference template --root /absolute/archive --prepared /absolute/private/prepared.json --annotation-protocol-sha256 PROTOCOL_SHA256 --evidence-class independently-annotated-reported --output /absolute/private/annotations.json
```

The template intentionally contains null reference labels and word bounds.
An independent annotator must listen and align the word **go** to the
original decoded sample clock, without model predictions. Fill each row with
`status: annotated`, integer half-open `start` and `end` sample indices,
`reference: a` (/ɡoː/), `b` (/ɡəʊ/), `other` or `ambiguous`,
and `annotation_sha256`. For an exclusion, retain only the row's ID,
WAV hash, annotation hash, `status: excluded`, and `reason`
(`unsupported-native-rate`, `word-absent`, `unusable-audio` or
`annotation-unavailable`). No item may silently disappear. The minimum
native rate for the current qualification evaluator is 24 kHz; do not
upsample solely to bypass this exclusion. Use `synthetic` evidence class
for fixtures.

Use a local analysis config with schema
`gobshite.saa-reference-analysis.v1`, explicit `device` and `analysis`
(the existing full-analysis configuration, including pinned provider
paths, runtime versions and pronunciation lexicon). The runner loads
ASR, diarization and phones only, but validates the shared config.
Supply its canonical Gobshite digest and a separate private scratch
directory:

```sh
python -m gobshite.synthesis_saa_reference analyse --root /absolute/archive --prepared /absolute/private/prepared.json --annotations /absolute/private/annotations.json --analysis-config /absolute/private/analysis.json --analysis-config-sha256 CONFIG_SHA256 --scratch /absolute/scratch --output /absolute/private/cases.json
```

The command creates existing pronunciation-reference-cases JSON and emits
an aggregate report (retain stdout privately with the cases). The word
context crop uses up to two seconds around the independent annotation;
ASR still selects its own word windows. The benchmark is therefore
context-conditioned, not end-to-end retrieval across whole recordings.
All outputs are private research material; no corpus admission, training
or release occurs. The common passage covers GOAT/go, not the remaining
four exact benchmark words. See manuscript Figure 14 and E-SPEECH-014.


### Passage benchmark v2 (default)

New `prepare` invocations schedule five tasks per recording (maximum
160): `saa-brother` (STRUT), `saa-ask` (BATH), `saa-snake` (FACE),
`goat` (go), and `saa-store` (non-prevocalic /r/). Existing GOAT-only
prepared manifests remain readable; use `prepare --benchmark goat-v1`
only to reproduce the earlier protocol. The v2 template has a `family`
field on each row; retain it when completing either an annotated or
excluded task. All five tasks need a decision. Native word intervals
must not overlap within the recording. Consult the fixed hypotheses
in the vocabulary audit:

```sh
python -m gobshite.synthesis_pronunciation_qualification --benchmark saa-passage-v2 --model /absolute/phone-snapshot --model-sha256 PHONE_MODEL_SHA256
```

The new prepared and annotation schemas end in `.v2`; the generated
cases schema is `gobshite.pronunciation-reference-cases.saa-passage.v2`.
The qualification evaluator automatically selects this fixed profile
from its case schema. Do not combine alternative lexical items with
the original word results. Per-family task counts and exclusions remain
in the private summary; each recording retains its group digest across
tasks. Labels and timing must be independently annotated, and other or
ambiguous realizations are retained rather than forced into A/B.
No source acquisition or model inference was performed in this change.
See Figure 15 and E-SPEECH-015.


### Local waveform annotation workbench

After `prepare`, generate the private interactive page with the same
frozen inventory and predeclared protocol:

```sh
python -m gobshite.synthesis_saa_reference annotate --root /absolute/archive --prepared /absolute/private/prepared.json --annotation-protocol-sha256 PROTOCOL_SHA256 --evidence-class independently-annotated-reported --output /absolute/private/review.html
```

Open the generated HTML in a local browser supporting WebCrypto for file
URLs. No server, external resource, new dependency, model or inference is
required. Pick the matching decoded WAV for each recording; its SHA-256,
sample rate, channel count and frame count must match. Drag across the
waveform, zoom, adjust the integer sample fields, and play the selected
half-open interval or full recording. A/B are the fixed full-word
hypotheses; choose Other or Ambiguous when appropriate. Exclude explicitly
rather than silently skipping. Save the decision and move to the next task.
The page reuses the verified recording for its remaining tasks. Save the
review file before closing; use Resume review to restore its completed
decisions. No browser persistent storage is used. Review files, generated
HTML and recordings are private; keep them out of Git and shared folders.

Once every task has a decision, finalise using the same protocol and
evidence class, retaining the exported review JSON as annotation evidence:

```sh
python -m gobshite.synthesis_saa_reference finalise --root /absolute/archive --prepared /absolute/private/prepared.json --annotation-protocol-sha256 PROTOCOL_SHA256 --evidence-class independently-annotated-reported --review /absolute/private/pronunciation-review.json --output /absolute/private/annotations.json
```

The command rejects incomplete or inconsistent decisions, rechecks
original/decoded/transcription bytes and creates the existing annotation
manifest without overwriting files. Each annotation SHA-256 binds its
canonical decision, protocol and prepared inventory; it is not a reviewer
signature or proof of independent annotation. Use the existing `analyse`
command on the result. For reproducing the synthetic UI smoke and screenshot,
with a locally installed Playwright and Chromium runtime:

```sh
python scripts/check_saa_annotator_ui.py --chromium /path/to/chromium --screenshot /absolute/private/synthetic-ui.png
```

The development sandbox blocked file and loopback navigation; the isolated
test used a test-only hash bridge, so real file-origin WebCrypto remains
to be checked on the operator's browser. See E-SPEECH-016. No actual
reference corpus or model training was run.


### Independent paired review and adjudication

Generate the same private workbench for two reviewers using the same
prepared inventory, protocol digest and evidence class. They must work
independently, without one another's decisions or model predictions.
Retain both exported complete review files and the private evidence of
distinct reviewer identities and independent procedure. The SHA-256
bindings are operator-reported, not identity verification.

```sh
python -m gobshite.synthesis_saa_reference agreement --root /absolute/archive --prepared /absolute/private/prepared.json --left-review /absolute/private/left.json --right-review /absolute/private/right.json --annotation-protocol-sha256 PROTOCOL_SHA256 --evidence-class independently-annotated-reported --left-reviewer-sha256 LEFT_REVIEWER_SHA256 --right-reviewer-sha256 RIGHT_REVIEWER_SHA256 --independence-evidence-sha256 INDEPENDENCE_SHA256 --output /absolute/private/agreement.json
```

The private report contains overall and per-family status and reference
confusion counts, observed agreement, Cohen kappa, native start/end
errors in milliseconds, median interval IoU, group counts, and a private
list of disputed task IDs and original decision digests. Null means
unavailable; paired-label denominators exclude tasks not annotated by
both reviewers. Exact agreement requires identical label and boundaries
or identical exclusion reason. Do not treat a high agreement score as
proof of accuracy or independence.

For disputes, a third distinct reviewer may use a fresh copy of the same
workbench: select only the disputed tasks in the sidebar, annotate or
exclude each, then export the partial review. Do not import either
original draft into this workbench. Preserve evidence of the third
review procedure. Resolve using the report's canonical digest printed
by the agreement command:

```sh
python -m gobshite.synthesis_saa_reference adjudicate --root /absolute/archive --prepared /absolute/private/prepared.json --left-review /absolute/private/left.json --right-review /absolute/private/right.json --agreement-report /absolute/private/agreement.json --agreement-report-sha256 REPORT_SHA256 --adjudication-review /absolute/private/third.json --adjudicator-sha256 THIRD_REVIEWER_SHA256 --adjudication-evidence-sha256 THIRD_EVIDENCE_SHA256 --output /absolute/private/annotations.json
```

When all tasks agree exactly, omit the three adjudication arguments.
The command recomputes the report from the original reviews, rechecks
archive inputs, and rejects incomplete, extra, overlapping or changed
decisions. It generates the existing annotation schema for analyse.
Keep all evidence files private. Single-review finalise remains available
for a single-annotator protocol, but is not an agreement result. See
E-SPEECH-017 and Figure 16. No real paired review has been run yet.


### Automated local reference preparation

With locally obtained Archive files, prepare a whole batch using
the standard local FFmpeg and FFprobe tools. The new command takes
an explicitly ordered JSON manifest with schema
`gobshite.saa-local-candidates.v1`, `rights_acknowledgement`, and
`items` (1–128). Each item contains:

- `id`: unique archive sample ID matching the existing ID syntax.
- `source_audio`: relative original FLAC or MP3 path below the source root.
- `transcription`: relative optional TXT path, or null.
- `source_group_sha256`: independently assigned group evidence digest.

Freeze candidate order and grouping before decoding. Do not infer a
speaker identity from filenames or substitute fabricated group digests.
The command selects the first eligible recording from each supplied
group. It retains missing transcription as unknown when explicitly
null; a named but missing transcript is an exclusion.

```sh
python -m gobshite.synthesis_saa_batch --root /absolute/archive-downloads --candidates /absolute/private/candidates.json --output /absolute/private/reference-bundle
```

The default is 32 selected recordings (up to 160 subsequent annotation
tasks); use `--limit` from 1 to 32 for a smaller batch. The destination
must be new and outside the input root. Decoding retains source rate
and channels, rejects unsupported native rates/durations, verifies
original and decoded bytes, and avoids exact duplicate source files
or decoded PCM. The selected audio/transcript byte cap is 512 MiB,
excluding transient candidate files and small manifests. No input files
are modified. The bundle contains:

- `archive/`: selected original files, native decoded WAVs and available transcripts.
- `candidates.json`: original ordered manifest.
- `selection.json` and `prepared.json`: existing workflow schemas.
- `conversions.json`: private conversion records and tool provenance.
- `report.json`: private candidate outcomes, counts and digests.

If no item qualifies, the command writes the candidate and exclusion
report and exits 2, without selection/prepared manifests. On an
unexpected error it cleans up the new bundle. Pass the resulting
`reference-bundle/archive` as `--root` and the sibling
`prepared.json` to the existing annotate command. Keep the bundle
private. No downloads, annotation, resampling to bypass rate gates,
speaker verification or training are performed. See E-SPEECH-018
and Figure 17.


### Official OSF acquisition and preparation

The publisher's [download page](https://accent.gmu.edu/download/) links
[lossless FLAC](https://osf.io/e2j5y) and
[MP3 plus available text transcriptions](https://osf.io/yh23d). For
explicitly selected research files, create a frozen local JSON manifest
with schema `gobshite.saa-osf-acquisition.v1`, `rights_acknowledgement`
and ordered `items` (1–128). Each item contains `id`,
`source_group_sha256`, `audio` and `transcription` (null if unavailable).
Each non-null file specification contains `format` (flac, mp3 or txt),
`project`, `file_id` (24-character hexadecimal OSF storage object ID),
`version` (positive integer), `size` (expected bytes) and `sha256`.
Obtain the actual file metadata from the publisher-linked OSF projects;
do not substitute guesses, public participant demographic fields or
fabricated hashes. FLAC is tied to e2j5y; MP3 and TXT to yh23d.

```sh
python -m gobshite.synthesis_saa_osf --selection /absolute/private/osf-selection.json --output /absolute/private/acquired --limit 32
```

The explicit command performs public, direct versioned GET requests
and verifies size/hash; no arbitrary URLs or redirects are allowed.
Network or integrity failures are recorded, not retried automatically.
The destination is new and private. `downloads/` retains verified
originals and selected transcripts, `acquisition.json` preserves
the selection, and `report.json` records acquisition outcomes.
The existing batch processor creates `reference-bundle/` if at
least one candidate was acquired. Use the resulting
`reference-bundle/archive` and sibling `prepared.json` for annotation.
The declared download budget is 512 MiB, separate from the preparation
budget; allow space for both and transient decoding.

The actual OSF listings and endpoints could not be exercised in the
development environment. The adapter is deliberately limited to the
documented WaterButler direct transfer interface; if the provider
requires redirects or uses a different storage ID format, review the
failure and use the official manual download plus local batch command.
Do not bypass hash checks. No live speech was acquired in this change.
Reference alignment assistance remains a separate future step. See
E-SPEECH-019 and Figure 18.


### Optional orthographic navigation assistance

Unaided review remains the default. For a separately predeclared
assisted protocol, create a private configuration JSON containing
`model` (absolute local ASR directory), `device` (cpu/cuda),
`model_fingerprint` (existing local snapshot SHA-256) and
`runtime_versions` with exact installed versions of
danceflow-stemlab, faster-whisper and ctranslate2. Supply its canonical
digest and the frozen annotation protocol digest. The archive, model
and writable scratch directories must be separate.

```sh
python -m gobshite.synthesis_saa_navigation --root /absolute/archive --prepared /absolute/private/prepared.json --config /absolute/private/navigation.json --config-sha256 CONFIG_SHA256 --scratch /absolute/scratch --annotation-protocol-sha256 PROTOCOL_SHA256 --evidence-class independently-annotated-reported --output /absolute/private/hints.json
```

The result reports available and unavailable hints and a canonical
`hints_sha256`. Add `--navigation-hints /absolute/private/hints.json
--navigation-hints-sha256 HINTS_SHA256` to the usual annotate command.
The Find word area control merely zooms to a padded coarse interval
when the WAV is verified. Exact bounds and pronunciation classification
remain human decisions. Unavailable hints leave full-recording navigation
available. No phone predictions, raw transcript, predicted exact
word interval or confidence values enter the workbench.

Keep the hints, configuration, protocol and original private review
exports. Assistance changes timing blindness; use separate protocols
and do not pool aided and unaided timing results. The saved review
retains the hint digest, resume requires the same hint inventory, and
agreement/adjudication reject mismatched assistance. Existing unaided
review and annotation formats remain compatible. The existing final
annotation digest binds assisted decision evidence; keep the original
review to recover the assistance provenance. No automatic independent
alignment, training, or measured time savings are claimed. For UI
regression reproduction use `scripts/check_saa_annotator_ui.py
--navigation` with an installed Chromium (fixture bridge only where
the restricted environment requires it). See E-SPEECH-020 and Figure 19.


### Matched assisted versus unaided annotation-efficiency study

For an explicitly declared study, add `--measure-effort` when generating
each arm's annotation workbench. The assisted arm also receives the
pinned navigation hints; the unaided arm must not receive them.
Predeclare distinct arm and reference protocols and retain private
evidence of reviewer assignment and independent reference creation.
Both reviewers see the same frozen task inventory. Neither receives
the independent reference decisions. Use separate reviewers and
counterbalance their assignments over additional independent batches
before causal claims. One batch is descriptive and reviewer-confounded.

Start timing explicitly on each task, pause for breaks, restart as needed.
The stopwatch pauses when changing tasks, saving a decision, losing
window focus or hiding the page. It measures reported foreground time,
not verified labour. Untimed tasks have null time; the receipt also
records starts and hint use. Complete all decisions, then export the
private study receipt. Timed workbenches do not resume an old draft;
ordinary review files remain compatible with the existing workflow.
A single uninterrupted browser session is required for timing evidence.
Preparation and hint-generation costs are not included.

Create a frozen plan JSON with schema `gobshite.saa-effort-plan.v1`,
`evidence_class`, and the following canonical SHA-256 evidence fields:
`prepared_sha256`, `assisted_protocol_sha256`, `unaided_protocol_sha256`,
`reference_protocol_sha256`, `navigation_hints_sha256`,
`assisted_reviewer_sha256`, `unaided_reviewer_sha256`,
`reference_independence_sha256`, `reference_annotations_sha256`,
`design_evidence_sha256`. The independent reference is the existing
complete annotation manifest, frozen before either comparison review.
Use the plan's canonical digest (not a pretty-printed file-byte hash).

```sh
python -m gobshite.synthesis_saa_effort --root /absolute/archive --prepared /absolute/private/prepared.json --plan /absolute/private/effort-plan.json --plan-sha256 PLAN_SHA256 --hints /absolute/private/hints.json --reference /absolute/private/reference.json --assisted /absolute/private/assisted-effort.json --unaided /absolute/private/unaided-effort.json --output /absolute/private/effort-report.json
```

The report preserves matched timing and reference denominators overall
and per contrast family. Compare equal-source-group-weighted paired
time differences (unaided minus assisted), missingness, complete totals,
hint use, status and label agreement; boundary error and interval IoU
use the same jointly annotated reference subset for both arms.
The report cannot verify human independence, timing honesty or causal
benefit. See E-SPEECH-021 and Figure 20. No real study measurements yet.


### Two-batch counterbalanced annotation study

Before reviewing, freeze two separate matched-study plans using the same
benchmark, protocols, evidence class and local navigation model/settings.
Swap the same two declared reviewer digests between the assisted and
unaided arms in the second batch. Choose disjoint recording groups,
original files and decoded PCM; retain private allocation evidence.
Create a canonical JSON design with schema
`gobshite.saa-counterbalance-plan.v1`, ordered
`batch_plan_sha256s` (exactly two canonical plan digests) and
`allocation_evidence_sha256`. Pin the design before either session.

```sh
python -m gobshite.synthesis_saa_counterbalance --design /private/design.json --design-sha256 DESIGN_SHA256 --root /archive/first /archive/second --prepared /private/first-prepared.json /private/second-prepared.json --plan /private/first-plan.json /private/second-plan.json --hints /private/first-hints.json /private/second-hints.json --reference /private/first-reference.json /private/second-reference.json --assisted /private/first-assisted.json /private/second-assisted.json --unaided /private/first-unaided.json /private/second-unaided.json --output /private/counterbalance.json
```

All paired arguments are first then second. The command rechecks both
archives, validates both matched study inputs, rejects overlapping
identities, and retains both full reports. Equal batch weighting prevents
a larger recording batch from dominating the reviewer-balanced summary.
The complete contrast is null if either batch has any missing paired time;
individual available-case contrasts and reference metrics remain visible.
Digest checks cannot prove distinct speakers, precommitment, honest timing
or absence of order and learning effects. Keep the output private; this
is a descriptive comparison, not a training or collection grant.
See E-SPEECH-022.


### Private annotation-results charts

After generating a counterbalanced report, use its printed canonical digest:

```sh
python -m gobshite.synthesis_saa_figures --report /private/counterbalance.json --report-sha256 REPORT_SHA256 --output /private/annotation-figures
```

The destination must be a new private absolute directory. The three SVGs
and their exact CSVs preserve signed elapsed-time contrasts, matched timing
coverage, and reference-label matches. A manifest pins the source report,
its original file bytes, generator and helper revisions, and output hashes.
Both batches need three declared source groups for coverage; timing also
needs three matched timed groups in each batch. Reference-label figures
require complete reference annotation within the displayed batch stratum
because reference-only group counts are unavailable. Missing balanced
contrasts remain blank. The gates are conservative private staging rules,
not anonymisation; no publication, model qualification or training is
permitted by the output. See E-SPEECH-023 and reserved F-26.


### Deterministic independent-batch preparation

Use the existing local preparation bundle (6–32 selected recordings,
exactly one per declared group). Create an allocation plan JSON with schema
`gobshite.saa-allocation-plan.v1` and canonical digest fields
`selection_sha256`, `prepared_sha256`, `seed_sha256`,
`reviewer_a_sha256`, `reviewer_b_sha256`. Freeze the seed and complete
inventory before either reviewer starts; do not try multiple seeds and
select a favourable outcome. Store the plan privately. Then run:

```sh
python -m gobshite.synthesis_saa_allocation --root /private/reference-bundle/archive --selection /private/reference-bundle/selection.json --prepared /private/reference-bundle/prepared.json --plan /private/allocation-plan.json --plan-sha256 PLAN_SHA256 --output /private/allocation
```

The new directory contains two selection/prepared pairs, the plan and
`allocation.json`. Both prepared manifests use the same original archive
root; no audio is copied. The allocator checks bytes, excludes repeated
identities by rejecting the inventory, and assigns every selected recording
exactly once. It does not discard unsupported-native-rate tasks, guarantee
regional balance or verify speaker identity. Generate each batch's reference,
hints and timed receipts using its own prepared manifest. Use the reviewer
assignments in the allocation report when constructing the matched plans.
Set the counterbalance design's `allocation_evidence_sha256` to the printed
allocation digest; pass `--allocation /private/allocation/allocation.json`
to the counterbalance command to verify the recorded assignment. Existing
manually declared studies remain compatible without this argument, but do
not gain generated-allocation verification. Keep all outputs private.
See E-SPEECH-024; no training or data collection grant is created.


### Staged workbench and experiment setup

For the generated allocation, create a private setup JSON with schema
`gobshite.saa-study-setup.v1` and `evidence_class` (synthetic or
independently-annotated-reported). Include canonical SHA-256 fields
`allocation_sha256`, `reference_reviewer_sha256`,
`navigation_model_sha256`, `navigation_settings_sha256`,
`assisted_protocol_sha256`, `unaided_protocol_sha256` and
`reference_protocol_sha256`. The reference reviewer declaration must
be distinct from both comparison reviewers. The three protocol digests
must be different; bind actual private protocol documents. Freeze the
setup before reference review.

```sh
python -m gobshite.synthesis_saa_setup reference --root /private/reference-bundle/archive --allocation /private/allocation/allocation.json --prepared /private/allocation/batch-1-prepared.json /private/allocation/batch-2-prepared.json --config /private/setup.json --config-sha256 SETUP_SHA256 --output /private/reference-stage
```

Give the reference reviewer only the reference pages and appropriate
source audio. Complete and export both ordinary unaided reviews. The
stage receipt pins the exact reference workbench HTML; preserve the
original setup, stage receipt, reviews and evidence of independent
review. Generate both coarse hint manifests separately with the existing
navigation command using the pinned model/settings and assisted protocol.
Do not disclose these hints to the reference reviewer. Then run:

```sh
python -m gobshite.synthesis_saa_setup arms --root /private/reference-bundle/archive --allocation /private/allocation/allocation.json --prepared /private/allocation/batch-1-prepared.json /private/allocation/batch-2-prepared.json --config /private/setup.json --config-sha256 SETUP_SHA256 --reference-stage /private/reference-stage/reference-stage.json --reference-stage-sha256 REFERENCE_STAGE_SHA256 --reviews /private/batch-1-review.json /private/batch-2-review.json --hints /private/batch-1-hints.json /private/batch-2-hints.json --independence-sha256 BATCH1_EVIDENCE_SHA256 BATCH2_EVIDENCE_SHA256 --output /private/arm-stage
```

Both stages require new output directories outside the archive. The
second refuses changed setup, mismatched hint settings, incomplete or
assisted reference review, or changed allocation. It creates two timed
pages per reviewer and the frozen design, plans, final references and
arm-stage receipt in the operator directory. Retain the original reviews,
allocation and hints privately for reproduction. Supply the generated
plans, design and references to the existing counterbalance command;
use the printed design digest and the original allocation report.
Do not share the complete output directory with reviewers: the directory
layout is not a security boundary and only the assigned HTML pages and
appropriate audio should be distributed. This workflow uses one declared
reference reviewer; use the existing agreement/adjudication workflow for
multi-reviewer references. No network request, model inference, verified
blinding or training is performed by setup. See E-SPEECH-025.


### Private receipt intake and completion

Create a separate private inbox (outside both the archive and arm-stage
folder). Place explicitly received timed receipt JSON files under the
fixed names `batch-1-assisted.json`, `batch-1-unaided.json`,
`batch-2-assisted.json`, `batch-2-unaided.json`. Retain the submitted
originals. Create a submission inventory with schema
`gobshite.saa-submissions.v1`, `arm_stage_sha256` (the original printed
stage digest) and `receipts` mapping the four filename stems to canonical
SHA-256 digests or null for not yet registered. Retain each version of the
inventory separately; never silently repin a changed submission.

```sh
python -m gobshite.synthesis_saa_intake --root /private/reference-bundle/archive --stage /private/arm-stage --inbox /private/inbox --prepared /private/allocation/batch-1-prepared.json /private/allocation/batch-2-prepared.json --hints /private/batch-1-hints.json /private/batch-2-hints.json --allocation /private/allocation/allocation.json --submissions /private/submissions.json --stage-sha256 ARM_STAGE_SHA256 --submissions-sha256 SUBMISSIONS_SHA256
```

Without an output the command checks the exact stage workbench bytes,
plans, references, source recordings and navigation manifests, and reports
only slot status and counts. Exit 2 indicates incomplete receipt intake;
invalid frozen study inputs fail rather than returning partial results.
A file present without a registered pin is unregistered, not accepted.
Acceptance checks the receipt schema, complete decision inventory, arm,
protocol and hint binding; null task timing is permitted and remains
explicit in the analysis. Append `--output /private/completion` to the
same command to produce a new private report and figure bundle when
all four receipts are accepted. Incomplete intake creates no output.
The completion receipt binds the submission inventory, status, report
and figure manifest; retain the original stage, inbox and allocation.
This command cannot prove who produced a receipt, actual elapsed labour
or independent blinding; outputs remain private and require release
review. No collection, model execution, publication or training occurs.
See E-SPEECH-026.


### Resolve official file metadata before acquisition

An operator can use the official OSF project file listings to identify
chosen storage IDs and exact filenames, then obtain current version,
byte count and SHA-256 without manually transcribing the metadata.
Create a pinned private request with schema
`gobshite.saa-osf-metadata-request.v1`, `rights_acknowledgement` and
ordered `items` (1–32). Each row has `id`,
`source_group_sha256`, `audio`, and `transcription` (or null).
Each file specification has `format` (flac/mp3/txt), `file_id`
(24 lowercase hex storage ID, not a five-character GUID), and exact
publisher `name` with extension. Supply independently declared group
evidence; do not infer identity from filenames. Freeze the request.

```sh
python -m gobshite.synthesis_saa_osf_metadata --request /private/metadata-request.json --request-sha256 REQUEST_SHA256 --output /private/metadata
```

The explicit command requests JSON metadata only from the official
file-detail API. It rejects redirects, non-JSON responses, wrong project,
file ID, filename or provider, missing version/size/SHA-256, and repeated
storage IDs. Per-response limit is 256 KiB; the 120 s run deadline is
checked between reads and requests, with a bounded socket timeout.
There are no retries or audio downloads. A complete, valid resolution
creates `selection.json` in the existing acquisition schema; inspect its
pins and rights scope before separately running the acquisition command.
If any requested record fails or the overall acquisition budget is
exceeded, only the request and report are written; no partial selection
is emitted. The command reports counts on stdout and progress on stderr.
This does not establish synthesis rights, speaker consent or actual
independence. Live project access remains unqualified. See E-SPEECH-027.


### Discover publisher catalogue entries before choosing recordings

Run explicitly against either official project (e2j5y for FLAC, yh23d
for MP3 and available transcriptions):

```sh
python -m gobshite.synthesis_saa_osf_catalogue scan --project e2j5y --pages 16 --depth 2 --output /private/flac-catalogue
python -m gobshite.synthesis_saa_osf_catalogue scan --project yh23d --pages 16 --depth 2 --output /private/mp3-catalogue
```

The default 16-page and depth-2 traversal is deliberately bounded; maxima
are 64 pages, depth 3 and 2048 retained candidates, with the existing
256 KiB response and 120 s run deadline checks. Pagination must be
sequential on the same official endpoint. Only metadata is requested;
no audio or transcription is downloaded, and raw metadata responses are
not retained. The private catalogue preserves eligible file IDs/names,
page-response digests, excluded counts and stop reason. Exit 2 means
traversal incomplete; even a complete traversal is not an immutable
snapshot or proof of exhaustive inventory under concurrent changes.

Inspect the private catalogues and make a choice JSON with schema
`gobshite.saa-osf-catalogue-choice.v1`, ordered `catalogue_sha256s`,
boolean `accept_partial_catalogues`, `rights_acknowledgement` and
`items` containing 1–32 rows with `id`, `source_group_sha256`,
`audio_id` and `transcription_id` (or null). Review source-group evidence
and transcript correspondence independently; names do not prove these.

```sh
python -m gobshite.synthesis_saa_osf_catalogue choose --catalogues /private/flac-catalogue/catalogue.json /private/mp3-catalogue/catalogue.json --choice /private/choice.json --choice-sha256 CHOICE_SHA256 --output /private/metadata-request.json
```

The choice command is offline and writes the existing metadata request
schema. Pass its printed request digest to the existing detail-resolution
command; inspect the result before separately authorizing acquisition.
No speaker grouping, region inference, training permission or rights
verification is performed. Live storage traversal remains unqualified.
See E-SPEECH-028.


### Coverage-driven reviewed candidate planning

Create a private reviewed inventory (schema
`gobshite.saa-coverage-reviewed-candidates.v1`) with ordered
`catalogue_sha256s` and `items` (1–128). Each row requires:

- `id`, `source_group_sha256`, `group_evidence_sha256`, `audio_id`,
  `transcription_id` (or null);
- `region` (a declared target or null), `region_evidence_sha256`;
- `families` (list of declared passage benchmark families, possibly empty),
  `pronunciation_evidence_sha256`;
- `quality_score` (integer 0–100 or null), `quality_evidence_sha256`;
- `estimated_bytes` (audio plus optional transcription, or null),
  `size_evidence_sha256`;
- `rights_status` (research-reviewed, withheld or unknown),
  `rights_evidence_sha256`.

Use actual private supporting evidence digests, with null evidence for
unknown observations. A research-reviewed rights declaration requires
its evidence digest. Do not derive regional origin, pronunciation,
quality or speaker identity from filenames. Freeze the inventory.

The pinned plan schema is `gobshite.saa-coverage-selection-plan.v1`.
Include `review_sha256`, ordered `catalogue_sha256s`, boolean
`accept_partial_catalogues`, `rights_acknowledgement`,
`max_recordings` (1–32), `max_estimated_bytes` (1–512 MiB in bytes),
`minimum_quality_score` (0–100 or null), `seed_sha256`, and
`regional_targets` and `pronunciation_targets` dictionaries with
`have` and positive `target` integers per label. Baseline counts should
represent the relevant independently reviewed inventory, without
recounting candidate groups; the planner cannot verify that assumption.

```sh
python -m gobshite.synthesis_saa_coverage_plan --catalogues /private/flac-catalogue/catalogue.json /private/mp3-catalogue/catalogue.json --reviewed /private/reviewed.json --plan /private/coverage-plan.json --plan-sha256 PLAN_SHA256 --output /private/coverage-proposal
```

The report separates planned additions from remaining deficits and
records every candidate disposition. The greedy ranking maximises
marginal normalised deficit reduction, then quality, smaller byte cost
and seeded digest rank. It allows filling spare budget after targets
are satisfied and does not guarantee optimum coverage. Review the
proposed choice, then use the existing catalogue choose and metadata
resolution commands. Before acquisition, repeat the planner command
with `--resolved-selection /private/metadata/selection.json`,
`--resolved-selection-sha256 RESOLVED_SHA256` and a new file output
such as `--output /private/byte-check.json`. This verifies the exact
resolved choice and declared size cap; exit 2 means over budget. It is
an explicit pre-download check, not an automatic acquisition gate.
The existing acquisition command independently checks actual bytes
against the publisher pins. Do not acquire an over-budget choice;
revise and freeze a new plan instead. Outputs remain private and no
training rights are granted. See E-SPEECH-029 and reserved F-27.


### Reconcile coverage after acquisition and reference review

Retain the original catalogues, reviewed inventory, frozen plan, resolved
selection, acquisition directory and acquisition report digest. The
acquisition directory must retain downloads, preparation artifacts and
native audio. Run the reconciliation command with zero, one or two
`--reference` triples, each containing the prepared manifest, complete
reference annotations and canonical annotation digest. Disjoint subsets
from the allocation workflow are accepted. Use the actual evidence class;
never promote synthetic fixtures to independently reported evidence.

```sh
python -m gobshite.synthesis_saa_coverage_reconcile --catalogues /private/flac-catalogue/catalogue.json --reviewed /private/reviewed.json --plan /private/coverage-plan.json --plan-sha256 PLAN_SHA256 --resolved /private/metadata/selection.json --resolved-sha256 RESOLVED_SHA256 --acquisition /private/acquisition --acquisition-sha256 ACQUISITION_REPORT_SHA256 --evidence-class independently-annotated-reported --reference /private/allocation/batch-1-prepared.json /private/batch-1-reference.json BATCH1_REFERENCE_SHA256 --reference /private/allocation/batch-2-prepared.json /private/batch-2-reference.json BATCH2_REFERENCE_SHA256 --output /private/coverage-reconciliation.json
```

The report counts acquisition failures separately from preparation
failures and pending reference work. Only validated A/B labels count
towards realised contrast coverage; other, ambiguous and excluded labels
remain uncredited. Regional coverage requires a declared region and at
least one usable contrast per recording. This is annotation usability,
not an acoustic quality score or verified regional identity. An empty
reference list gives a progress report with zero credited additions;
missing reference work is explicit, not a failed annotation. Review
`proposed_next_baselines` and the retained/credited group digests before
constructing the next frozen plan. Exclude already retained source groups
from the next reviewed candidate inventory unless intentionally reviewing
or replacing them, and verify that existing baseline counts do not
already include the credited groups. Do not treat a repeated report as a
new addition. F-27 remains reserved for planned-versus-realised graphics
with release-reviewed inputs. No training or automatic collection is
performed. See E-SPEECH-030.


### Persistent collection history and subsequent rounds

Create a private genesis JSON with schema
`gobshite.saa-coverage-ledger-genesis.v1`, explicit `evidence_class`,
`baseline_evidence_sha256`, `regional_targets` and
`pronunciation_targets` (the original have/target dictionaries), and
`prior_identities`: four lists named `source_group_sha256`, `audio_id`,
`source_audio_sha256` and `pcm_sha256`. Include known previously acquired
identities, even when uncredited. Nonzero baseline counts remain declared;
retain actual supporting evidence and do not count historic groups twice.

Regenerate older reconciliation reports using the current adapter so
that they include `acquired_identities`. Close a round only after every
prepared recording has a complete reference decision inventory; failed
acquisitions or failed preparation remain explicit and uncredited.
Replay up to 64 rounds in order into a new private ledger file:

```sh
python -m gobshite.synthesis_saa_coverage_ledger replay --genesis /private/genesis.json --genesis-sha256 GENESIS_SHA256 --round /private/round-1-reconciliation.json ROUND1_SHA256 --output /private/ledger-1.json
```

Retain genesis, all original artifacts, each report and snapshot pin.
For another closed round append a further `--round REPORT SHA256` to the
replay command and use a new output filename. Replay rejects duplicate
rounds, mixed evidence classes, overlapping identities, inconsistent
baselines and credits. Do not branch or roll back the canonical ledger
without explicit review. This is not a signed or transactional database.

Prepare a new reviewed candidate inventory and pinned planner template
with the same target labels and target counts; its have counts are
replaced by the accumulated ledger baseline. Choose the new seed and
budget explicitly. Generate the next proposal offline:

```sh
python -m gobshite.synthesis_saa_coverage_ledger next --ledger /private/ledger-1.json --ledger-sha256 LEDGER_SHA256 --catalogues /private/flac-catalogue/catalogue.json --reviewed /private/new-reviewed.json --plan /private/next-template.json --plan-sha256 TEMPLATE_SHA256 --output /private/next-proposal
```

Use the resulting filtered reviewed.json, plan.json and proposed-choice.json
in the ordinary catalogue and metadata workflow. If every candidate is
blocked, only the status receipt and empty filtered inventory are written.
After resolving metadata, use the ledger's `preflight` subcommand with
`--ledger`, `--ledger-sha256`, `--catalogues`, the filtered `--reviewed`,
generated `--plan` and `--plan-sha256`, `--resolved`,
`--resolved-sha256` and a new file `--output`. Exit 2 means duplicate
identity or exceeded byte cap. This remains a separate explicit check,
not an automatic network action. Decoded PCM duplicates are rejected
when replaying the next reconciliation after acquisition. Already acquired
but unprepared files should be reviewed or reprocessed locally, not
silently downloaded again. No consent, rights, regional identity or
speaker-independence verification is established by ledger replay.
See E-SPEECH-031.


### Diagnose acquisition failures and recover retained recordings

Use the original acquisition directory and pinned resolved selection.
The diagnostic command verifies retained source and preparation artifacts
before classifying failures and writing a private recovery proposal:

```sh
python -m gobshite.synthesis_saa_recovery diagnose --acquisition /private/acquisition --acquisition-sha256 ACQUISITION_REPORT_SHA256 --resolved /private/metadata/selection.json --resolved-sha256 RESOLVED_SHA256 --output /private/diagnostics
```

Capacity-deferred and transient decoder failures are local recovery
candidates. Network errors and download deadlines receive a separately
pinned retry-selection.json; this is not authorization to download.
Unknown HTTP errors, integrity mismatches and duplicate identities
require review. Unsupported native rate, channels or duration remain
outside the existing benchmark policy. No resampling or threshold
relaxation is used to turn these into accepted reference recordings.

```sh
python -m gobshite.synthesis_saa_recovery recover --acquisition /private/acquisition --acquisition-sha256 ACQUISITION_REPORT_SHA256 --resolved /private/metadata/selection.json --resolved-sha256 RESOLVED_SHA256 --diagnostics /private/diagnostics/diagnostics.json --diagnostics-sha256 DIAGNOSTICS_SHA256 --limit 32 --output /private/local-recovery
```

Recovery rechecks the original artifacts before and after preparation,
creates a new reference-bundle and records candidate IDs overlapping
previously prepared group, original-audio or PCM hashes. Do not pass
flagged duplicates into reference experiments. A recovered candidate
still requires independent reference review; the separate bundle is
not a new acquisition round or an automatic ledger amendment. Retain
all original reports and use an explicitly reconciled replacement or
future amendment workflow rather than crediting these files twice.
The command is offline and never invokes a download. See E-SPEECH-032.


### Credit recovered recordings through an amendment

After local recovery and complete independent reference review, use the
original round's pinned reconciliation, original acquisition and
planning artifacts, current ledger snapshot, recovery directory and
complete annotation manifest. Keep the recovery directory separate from
the original acquisition.

```sh
python -m gobshite.synthesis_saa_recovery_amendment --ledger /private/ledger-1.json --ledger-sha256 LEDGER_SHA256 --original-sha256 ORIGINAL_RECONCILIATION_SHA256 --acquisition /private/acquisition --resolved /private/metadata/selection.json --reviewed /private/reviewed.json --plan /private/coverage-plan.json --recovery /private/local-recovery --recovery-sha256 RECOVERY_SHA256 --annotations /private/recovered-reference.json --annotations-sha256 ANNOTATIONS_SHA256 --output /private/amendment.json
```

The output is an amendment, not a replacement acquisition report.
Append it to the ordered ledger replay with another
`--round /private/amendment.json AMENDMENT_SHA256` and a new ledger
output filename. The builder prints the expected new ledger digest.
Replay permits only an unprepared group from an earlier original
round with the same storage ID and original audio digest; a new PCM
identity is required. Complete annotations are mandatory. Groups with
no usable contrast may be promoted without any coverage credit. Do not
credit a group twice. The existing 64-event replay bound includes both
original rounds and amendments. Failed downloads are not eligible for
local recovery amendments; they require a separate reviewed retry.
All original and recovery artifacts and pins must be retained.
No automatic acquisition, consent verification or training occurs.
See E-SPEECH-033.


### Reproducible campaign-wide reporting

Generate a private aggregate reporting bundle from the canonical, pinned
ledger after any closed collection round or recovery amendment:

```sh
python -m gobshite.synthesis_saa_campaign_figures --ledger /private/ledger.json --ledger-sha256 LEDGER_SHA256 --output /private/campaign-figures
```

The command replays the entire ledger and writes three SVG/CSV pairs:

- `acquisition-efficiency`: explicit numerators and denominators for
  acquired/planned, initially prepared/acquired, recovered/initially
  unprepared, final prepared/acquired and usable contrasts/acquired.
- `reference-coverage`: declared genesis counts, summed planned
  additions, realised additions, targets and remaining deficits.
- `campaign-history`: cumulative counts at each ordered collection or
  recovery event, not an elapsed-time plot.

The manifest binds the canonical ledger digest, exact input bytes,
figure generator, ledger validator and every output asset. Recovered
recordings increase prepared counts but do not increase acquisition
counts. Planned opportunities may include repeat attempts and must not
be interpreted as unique groups. Values below the staging thresholds
are withheld; this is not anonymisation. Complementary counts and
snapshots may disclose small cells. Keep all assets private until
release review, retain exact CSV values and clearly identify evidence
class. These descriptive panels contain no confidence intervals or
causal estimates. See E-SPEECH-034 and F-27–F-29.


### Pagination compatibility qualification

The catalogue scanner accepts a sequential `page` parameter and an
optional `format=json` or `format=jsonapi` selector on the same official
listing path. It reconstructs the URL, rejecting unexpected or repeated
parameters, blank values, control characters and changed endpoints.
A standalone synthetic parser exercise passed 20 cases after fixing
blank-value handling; full repository integration and live endpoint
qualification remain outstanding. See E-SPEECH-035.


### Native decoder boundary qualification

The native decoder now distinguishes invalid nonpositive stream dimensions
from genuine out-of-policy native sample rates or channel counts. An
isolated real FFmpeg/FFprobe synthetic harness passed 12/12 cases after
this correction (five PCM16 FLAC hash matches, two MP3 timing-preserving
cases, five expected rejections). The expanded repository regression
matrix can be run on a normal checkout with:

```sh
python -m pytest tests/test_synthesis_saa_batch.py -q
```

Linux CI requires both FFmpeg and FFprobe. On other platforms ensure
both are on PATH before qualification; tests may otherwise skip.
The isolated run is not a full integration or live archive result.
See E-SPEECH-036.


### Acquisition receipt and integration qualification

Acquisition now rejects a fetch receipt that disagrees with the frozen
file specification and canonical URL, even when stored bytes match.
Reopening an acquisition also validates all acquired receipts against
those original pins. Receipt mismatches and changed transcripts require
integrity review, not retry. An isolated synthetic integration harness
passed both acquisition/preparation and contradictory-receipt tests after
correction; the second local preparation demonstrated original and PCM
deduplication using actual encoded FLAC. This did not exercise the full
recovery CLI or a live publisher endpoint. Run the expanded repository
checks with FFmpeg and FFprobe installed:

```sh
python -m pytest tests/test_synthesis_saa_osf.py tests/test_synthesis_saa_batch.py tests/test_synthesis_saa_recovery.py -q
```

See E-SPEECH-037. No actual archive audio was acquired.


### Review only nonoverlapping recovered recordings

Use `/private/local-recovery/annotation-prepared.json` (bound by
`annotation_prepared_sha256` in recovery.json) as the prepared input to
the reference annotation workbench and finalisation. The audio root
remains `/private/local-recovery/reference-bundle/archive`. Do not use
that bundle's full prepared.json for mixed recovery review: it retains
both eligible and overlapping recordings for diagnostics. When all
recovered items overlap, no annotation-prepared.json is produced and
no amendment can be issued. The amendment builder reconstructs the
eligible inventory from source evidence and checks the receipt and
file; complete annotations must bind this precise inventory. Older
recovery bundles lacking the new inventory must be regenerated into a
new private directory. Retain the original acquisition and recovery
evidence. An isolated synthetic inventory/annotation exercise passed
5/5 tests; full recovery and amendment integration remains unverified.
See E-SPEECH-038.


### Recovery evidence replay protection

A recovery receipt, eligible prepared-inventory digest and annotation
manifest digest can each be used in only one recovery amendment per
campaign. Ledger replay now checks these bindings as well as the source
and PCM identities. Use separate verified evidence for another recovery
inventory; never partition an already credited receipt into differently
pinned amendments. The existing snapshot schema is unchanged, but a
previously accepted history reusing evidence will now fail validation
and reporting. Investigate such histories against the retained original
artifacts rather than altering their digests to bypass the check.
Isolated synthetic replay and metric tests passed 12/12; full integration
and asset-generation tests remain unverified. See E-SPEECH-039.


### Figure rendering qualification

The campaign SVG renderer wraps long labels, preserves exact count labels,
separates WITHHELD from N/A, and rejects invalid numeric values. The isolated
rendering and serialization harness passed 12/12 tests with CairoSVG 2.8.2;
the serialization tests used controlled metrics and substituted upstream
helpers. Repository regression tests are in
`tests/test_synthesis_saa_campaign_figures.py`. This is not a full integrated
run or release approval. See E-SPEECH-040.


### Foreground stopwatch qualification

In timed annotation mode both review-file export and study-receipt
export pause timing. Page-hide also pauses timing; returning to the
page never automatically starts it. A navigation hint alone does not
constitute a time measurement. Untimed tasks display Not timed and
export a null elapsed_ms, while an explicitly started zero-duration
measurement exports integer zero. Resume from a saved review is still
disabled in timed mode: do not combine interrupted sessions manually.

The browser regression tests can run on a checkout with:

```sh
python -m pip install "playwright==1.57.0"
python -m playwright install chromium
python -m pytest tests/test_synthesis_saa_stopwatch_browser.py -q
```

Linux Python 3.12 CI installs Chromium and sets
GOBSHITE_REQUIRE_BROWSER_TESTS=1 so these tests cannot silently skip.
An isolated Chromium harness passed 5/5 after correction; the additional
full-template case remains unexecuted locally. These are synthetic
interaction tests, not human annotation-efficiency results. See E-SPEECH-041.


### Counterbalanced design and arithmetic qualification

Figure staging requires the paired-task count to be a feasible intersection of both arms' timed-task sets, and the number of groups without paired tasks cannot exceed the number of unpaired tasks. These checks apply even to freshly repinned aggregate reports. Nine isolated synthetic cases passed after correction; this does not verify actual task membership or reviewer effort. See E-SPEECH-044.

Even when a separate frozen allocation report is not supplied, the
comparison now requires unique source-group, original-audio and PCM
identities within each batch and across batches, plus the same declared
study-design evidence in both plans. Investigate rejected histories
rather than changing pins to bypass this check. The equal-batch timing
contrast is available only with complete paired timing; it does not
weight the larger batch more heavily. Reference-label matches retain
abstentions in the denominator and boundary errors use the same jointly
annotated subset for both arms. The isolated synthetic arithmetic and
validation suite passed 15/15; full repository integration remains
unverified. See E-SPEECH-042.


### Reopen and verify a completed annotation study

Completion now verifies its own newly written private bundle before
returning success. Retain the canonical completion.json SHA-256 binding
separately from the output directory and verify an existing bundle with:

```sh
python -m gobshite.synthesis_saa_intake verify --directory /private/completed-study --completion-sha256 COMPLETION_CANONICAL_SHA256
```

Use the canonical JSON digest (the existing synthesis qualification
helper), not the raw byte digest of completion.json. The verifier checks
complete status, four distinct receipt bindings in the nested reports,
report validation and raw byte binding, the figure manifest and all six
expected SVG/CSV assets. It rejects extra files, duplicate JSON keys
and noncanonical paths. Keep original staged inputs and receipt files
separately: the completion bundle does not contain those inputs and
cannot authenticate them or reconstruct a human review. Verification
is not consent or publication approval. The isolated synthetic verifier
passed 15/15 cases using substituted upstream helpers; full staged
integration remains unverified. See E-SPEECH-043.
