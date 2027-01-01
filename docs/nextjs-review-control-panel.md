# Next.js corpus review control panel

Status: initial Next.js application and authenticated API adapter implemented
in `control-panel/`, with explicit human dismissal controls; full build and
browser integration qualification pending. Do not extend the Tkinter workstation for
speech review. Preserve the existing text-review tool without adding new Tk
features.

## Design

Use a Next.js App Router application with TypeScript as the operator-facing
control panel. Gobshite's Python daemon remains the collection and qualification
backend; StemLab remains the analysis provider and SonicMoves the synthesis
training owner. Keep the web panel separate from the ordinary Python package
dependency graph. The initial manifest selects the patched Next.js 16.5.2 release; the
first verified npm installation must supply the dependency lockfile before
production deployment.

The browser talks only to authenticated same-origin server routes. A server-side
adapter calls bounded Python operations against a configured private inventory.
The browser must not provide filesystem paths, subprocess arguments, model
credentials, grant database paths or arbitrary URLs. Resolve candidate IDs and
evidence pins on the server. Use explicit authentication, authorization, CSRF
protection for mutations, request size limits and private/no-store audio
responses; do not expose the collection tree as static files. Default local
bind; deployment outside loopback requires deliberate authorization and TLS.

## Review workflow

1. Prioritised, paged candidate queue with region, evidence, duration, quality
   and review-state filters.
2. Native audio player, waveform, zoom and sample-accurate selection; distinguish
   native decoded and local presentation timing from approximate YouTube seek.
3. Original transcript and editable independently reviewed alignment, speaker
   turns, origin context and acoustic evidence. Reuse StemLab outputs; never
   relabel an edited transcript as model-aligned.
4. Explicit dismissal or qualified pending-stage submission, with existing
   grant/qualification checks and a separate final corpus approval workflow.
5. Keyboard navigation, asynchronous progress and durable disposition history.

Use the existing private review queue and disposition journal; server-side
staging resolves operator-configured paths. Never expose this host CLI directly
as a generic remote subprocess or filesystem interface. Provide review audio
through an authorized bounded byte-range endpoint that verifies the committed
asset and current permission. Do not invent speaker consent, accent labels or
training rights.

## Implementation sequence

- Build authenticated, read-only queue, detail and audio endpoints with
  synthetic fixtures and authorization tests.
- Implement the Next.js queue/player/evidence screen and capture screenshot
  evidence of the actual running interface.
- Add independent review editing, staged decision submission and recovery
  status; ensure stale or conflicting prepared evidence fails closed.
- Connect final pending corpus review, collection health, and export status.
  Model training remains solely in SonicMoves.

The initial backend increment records immutable terminal dispositions keyed by
the prepared status digest, uses a durable intent for uncertain staging
transactions, and supports bounded keyset pages. Pages are sorted within each
verified subset, not globally across all candidates. The preparation queue
retains evidence; disposition does not delete source recordings or grant
training access.


## Running the initial local panel

The panel is a separate Node 22+ application. Install the Gobshite Python
package in its existing uv-managed runtime. From the Gobshite checkout,
obtain the absolute installed Python executable path using:

```sh
uv run --no-sync python -c 'import sys; print(sys.executable)'
```

Configure the following server-only environment variables locally, with
the actual private host paths and a cryptographically generated token:

- GOBSHITE_PANEL_PYTHON: absolute installed Python executable
- GOBSHITE_PANEL_STATE: absolute workspace .gobshite directory
- GOBSHITE_PANEL_INVENTORY: absolute private YouTube collection inventory
- GOBSHITE_PANEL_TOKEN: random 32–256 character URL-safe secret
- GOBSHITE_PANEL_ORIGIN: optional exact loopback origin (default
  http://127.0.0.1:3000)

Generate a secret with `python -c 'import secrets; print(secrets.token_urlsafe(32))'`.
Keep it outside Git and never prefix it NEXT_PUBLIC_. In the control-panel
directory, explicitly install and qualify the Node dependencies, then build:

```sh
npm install --ignore-scripts --no-audit --no-fund
npm test
npm run build
npm run typecheck
npm run start
```

Visit http://127.0.0.1:3000 and enter the locally configured token. The
token stays in tab memory, not a cookie, URL or local storage. The
browser invokes only the same-origin POST review endpoint with a bounded
JSON request. Requests require a matching loopback origin and Host,
valid bearer token and a whitelisted operation. The server launches
only the fixed installed Python module with bounded stdin/stdout,
one in-flight child per Node process and a 120-second timeout. The
Python adapter independently resolves the current inventory,
checks source permission, committed candidate and observation bindings,
disposition and exact native listening WAV contents. Audio is served
as private no-store data with bounded single-range support; the
initial UI uses one authorized fetch and a revocable in-memory blob.
The server never provides raw private paths or exposes the spool as a
static directory. Previously delivered audio cannot be revoked remotely;
disconnect clears the tab's in-memory audio and token. The default
deployment is loopback only; remote serving is not implemented.

The initial screen includes queue paging and evidence-tier filtering
within the current page, source timing, native PCM envelope, playback,
word-click seeking, origin claims and labelled model diagnostics.
The original ASR transcript is read-only. The server now accepts an authenticated `dismiss`
operation with exactly `item`, `prepared_pin`, `observation_pin` and a fixed
`reason` (`not-useful`, `speaker-uncertain`, `quality`, `rights`, `duplicate`,
`other`). The same origin/Host/bearer checks and 4096-byte request cap apply.
The backend binds the observation pin to the prepared status and delegates to
the private immutable disposition journal. Identical retries return the same
receipt, conflicting requests fail, and dismissed items leave the worklist.
Dismissal never opens or deletes audio; it may be necessary after rights expire.
No paths, staging inputs, grants or arbitrary evidence may be supplied.
Twenty-three isolated Node request-contract cases passed; the added full
Python integration regression has not been executed because checkout DNS failed.
The UI now requires an explicit structured reason and confirmation. It binds the
request to the selected prepared status and observation; a failed or ambiguous
response locks the reason for an identical retry. Only a matching terminal
receipt clears the listening copy and removes the item from the displayed
queue. The reviewer may instead refresh the queue or disconnect; absence from
a single paged worklist is not proof of a recorded disposition. No decision is
inferred from a timeout. The inspector now supports non-destructive trim
previews with pointer-drag selection and exact integer native frame inputs.
The end frame is exclusive; the UI displays source frame coordinates and
selection duration. The original authenticated native PCM16 WAV is validated
against candidate rate, channels and frame count, and a separate in-memory
WAV contains only the chosen interleaved frames. No resampling or approximate
seek-stop timer is used for the selection. Changing the selection, disabling
editing or leaving the candidate revokes the preview blob. The original ASR
and source clock are retained; the draft is not persisted or qualified.
The independent transcript draft now accepts corrected word text and manually
specified native frame boundaries, including explicit transfer of a valid
waveform selection. Copying ASR text is optional and never copies timings.
The original hypothesis is unchanged. Validate nonempty bounded words,
ordered nonoverlapping half-open intervals, and exact source-frame offsets.
A new local human confirmation is available only for a valid draft with loaded
audio; edits invalidate it. A saved declaration may be restored and withdrawn
without loading audio again. It is not proof of independent review.
The browser loads the latest durable draft automatically when opening a
candidate and saves explicitly on request, including incomplete drafts.
The editor compares local rows and confirmation against the last acknowledged
revision, reports unsaved changes, and warns before navigation, refresh,
dismissal or disconnect. Browser unload warnings are best-effort; unsaved
changes are not guaranteed to survive tab closure. Failed saves retain local
edits and the expected revision digest for an unchanged retry. Explicit
restore reloads the latest saved revision after confirmation if unsaved work
would be discarded. It does not merge divergent drafts or silently overwrite
a newer revision. Receipt shape, identity, native clock, row validity, exact
submitted content and advancing revision are checked before acknowledging a
save. The backend now exposes a separate private acoustic listening draft
through `acoustic-load` and `acoustic-save`. Up to twelve ordered,
nonoverlapping, candidate-relative half-open native-frame intervals can
record background noise, speaker overlap, music, audible clipping and
speech clarity. Unassessed fields are null; explicit uncertainty is distinct
from an absent defect. Confirmation requires an assessment of every field
in each declared interval, but does not imply full-clip coverage or
qualification. The same source binding, revision checks and disposition
transaction protect these drafts. Both operations retain the 4096-byte
request cap. Listening observations never replace detector scores, create
numerical speech-quality or bandwidth measurements, or remove existing
music/overlap vetoes. The original transcript draft remains separate.
The acoustic editor now loads the latest saved draft when opening a candidate,
adds the explicit waveform selection or the whole candidate as a nonoverlapping
interval, and can reselect a recorded interval in the waveform for playback.
Each field starts unassessed, with uncertainty an explicit option. The editor
reports selected coverage separately from the number of fully assessed intervals.
A new confirmation requires loaded audio and all fields assessed; edits revoke
that declaration. Save receipts bind exact content, source and revision.
Unsaved edits remain on failed saves. Transcript and acoustic restoration are
independent; restoring one does not discard edits in the other. Navigation
and browser unload warnings cover both drafts. The phonetic backend now exposes `phone-hypotheses` for a bounded list of
original word windows or the variants of one selected hypothesis word, and
`phonetic-load`/`phonetic-save` for independent human drafts. The original
StemLab alternatives remain read-only and separate from human annotations;
projection omits provider provenance and reports native candidate-relative
coordinates without treating the original hypothesis index as a corrected
word index. Drafts bind to the exact current saved, human-confirmed transcript
revision as well as the prepared candidate and observation. Each corrected
word may contain ordered nonoverlapping phone intervals within its native
bounds, or an explicit uncertain observation. A confirmation declaration
requires all words to be accounted for; gaps or uncertainty do not establish
qualified phonetic coverage. Changing or withdrawing the saved transcript
confirmation blocks access to older phonetic drafts; retained historical
rows are not silently reused or deleted. Revision checks, source eligibility
and disposition gates remain in force. Phonetic saves have the bounded
256 KiB request cap; other new operations retain 4096 bytes. The browser now exposes independent pronunciation inspection and a phonetic
editor bound to the current saved transcript revision. Reviewers can select
an original hypothesis window or phone on the waveform, manually enter IPA
symbols and native-frame intervals, revise or remove annotations and mark
uncertain words. No model label is automatically copied. Explicit save and
restore validate transcript and candidate pins, exact submitted content and
advancing revision. Saving or restoring a changed transcript revision resets
phonetic state only after a successful response; unsaved phonetic edits
require explicit discard confirmation. The read-only `review-readiness` operation now reads all current saved drafts
in one SQLite snapshot after validating the prepared source and observation.
It reports revision digests, declared confirmation, acoustic coverage over the
reviewed word span, defects or uncertainty, phonetic uncertainty and uncovered
phone frames. These conservative draft diagnostics do not change the existing
selection policy: quiet margins, calibrated measurements, independent speaker
turns and alignment, detector coverage and vetoes, held-out qualification,
source-group independence, active corpus grants and consent, and host staging
inputs still require separate checks. Even a clear draft report never authorizes
submission or training. No new browser control or staging mutation is introduced.
Ten isolated SQLite and two Node request tests passed; the prepared-candidate
integration fixture remains unexecuted. See E-SPEECH-070.
The readiness display and qualified pending-stage submission remain future
increments. Eight isolated Node tests and six Chromium
interaction groups passed; full-panel integration remains unverified.
See E-SPEECH-069.
Twenty-one isolated Python and four Node tests passed; full integration is
unverified locally. See E-SPEECH-068. Seven isolated Node tests
and seven Chromium component interaction groups passed; full parent/browser
and backend integration remain unverified locally. See E-SPEECH-067. Eighteen isolated SQLite
and four Node request-contract tests passed; full adapter integration is
unverified locally. See E-SPEECH-066.

Draft storage uses an additive table in the private review disposition
SQLite journal. The latest draft is bound to item, prepared status, original
observation and native candidate clock. An expected revision digest prevents
stale edits replacing current work; exact same-content retries return the
current receipt without creating another revision. Incomplete drafts are
allowed; a declared confirmation requires valid ordered native intervals.
The backend rechecks current source eligibility on both load and save and
blocks terminal dispositions and unresolved staging intents under the same
journal transaction. Drafts remain private, are not approved corpus evidence,
and are not automatically exported. Only the draft-save operation accepts
up to 256 KiB; all other operations retain the 4096-byte limit. No automatic
purge or new retention policy is introduced; the journal remains within the
private collection workspace. The browser save/restore controls use the same revision protocol. Sixteen isolated SQLite and five Node
request-contract tests passed; the full prepared-candidate adapter regression
was added but could not be executed locally. See E-SPEECH-064.
No approval or export is available here.

The exact dismissal component was separately transpiled and rendered in an
isolated Chromium harness using locally installed React 16.0.0. Seventeen
checks passed (six UI interaction groups and eleven receipt cases); confirmation
and uncertain-retry screenshots were captured. The harness substitutes parent
state and callbacks, not the full Next.js or Python application. The expanded
Playwright integration test exercises the actual panel with an intercepted
backend, including a 503, malformed receipt and identical retry, and captures
additional screenshots in CI. That integration run is still pending because
npm and GitHub DNS are unavailable. See E-SPEECH-061.

Nine isolated Node tests and six Chromium component interaction groups
passed using synthetic data, including a byte-exact 48 kHz stereo selection
and blob revocation. The screenshot was captured in an isolated React 16
harness with substituted parent state and a callback ref; pointer events in
the actual Next.js runtime, full build/typecheck and integration remain
unverified. The expanded Playwright test covers pointer drag and selection
WAV validation in the full panel. See E-SPEECH-062.

Ten isolated Node tests and seven isolated Chromium interaction groups passed
for the transcript draft using synthetic inputs, copied validation helpers,
and the locally installed React 16 runtime. The actual component screenshot
was captured; the expanded full-panel Playwright test covers applying waveform
selection, independent timing and confirmation invalidation but remains
unexecuted locally. See E-SPEECH-063.

Seven isolated Node receipt-validation tests and seven isolated Chromium
component interaction groups passed for save/restore and dirty-state tracking
using synthetic parent callbacks and an older local React runtime. A screenshot
was captured. The expanded full-panel fixture exercises an interrupted save,
identical retry, saved revision restore and cancelled navigation; this test
and the full Next.js build remain unexecuted locally. See E-SPEECH-065.

The separate GitHub workflow builds the application, runs type checking,
and captures an actual screenshot using Playwright against synthetic
intercepted backend data. The fixture contains synthetic waveform and
origin evidence, not participant data. The screenshot and first generated
lockfile are CI artifacts; do not describe the fixture as live daemon
integration. Node-side contract tests passed locally (16/16). The
Next.js installation/build, typecheck, browser test and full Python
integration are not yet executed: npm and GitHub DNS access failed in
the execution environment. Do not promote this draft to a verified deployed UI until the full build,
actual panel browser test and integrated backend checks pass.

The read-only readiness checklist now refreshes after candidate opening,
acknowledged saves and restores, and on explicit refresh. It displays exact
saved revision summaries, assessed and defect-free declared word-span
coverage, phonetic uncertainties and gaps, draft blockers, and seven
independent requirements not checked by the preflight. Unsaved edits and
loaded-editor revision mismatches mark the snapshot as not current; a failed
request or unconfirmed save clears the displayed snapshot. Neither a clear
snapshot nor a confirmation enables submission or training. Six isolated
Node tests and five isolated Chromium component interaction groups passed
with synthetic inputs; the expanded full-panel fixtures remain unexecuted
locally due to checkout DNS failure. See E-SPEECH-071.


## Host-side review bundle handoff

The private host command `python -m gobshite.youtube_review_bundle`
takes `--state`, `--inventory`, `--item`, `--prepared-sha256`,
`--observation-sha256` and `--output`. Use the canonical absolute
daemon state and inventory paths and a new private output file outside
the daemon workspace. The result contains the exact saved transcript,
acoustic and phonetic records, including native phone boundaries and
revision digests, and prints its canonical JSON SHA-256. It contains no
PCM and is neither an independent review nor a corpus grant. Do not
publish the bundle or commit it to Git.

For an explicit host decision using `python -m gobshite.youtube_review_queue`
with the existing `--decision` and `--decision-sha256` arguments, add
`review_bundle_sha256` to the decision JSON alongside `item`,
`prepared_pin`, `action: "stage"`, `evidence_pin` (the observation
digest), and the ordinary independently supplied `stage_inputs`.
The stage input object retains exactly the existing corpus, review,
review_sha256, pipeline_sha256, qualification, qualification_sha256,
group_sha256 and grant_id fields. Keep the decision and its inputs
private, outside the daemon workspace. The bundle digest is a canonical
JSON digest, not the hash of arbitrary formatted JSON bytes.

The bundle-bound route checks all saved draft diagnostics and requires
the independent review's word text, absolute source frames and phone
sequences to match the saved bundle. It does not derive calibrated
confidence or quality, speaker turns, clause boundaries or consent.
The comparison runs under the disposition journal's write lock before
reserving the immutable request. Failed comparisons leave the review
open; after reservation edits are blocked, and retries must use the
same decision inputs. The existing qualified selection, held-out
checks, grant enforcement and pending-only corpus stage remain
authoritative. Legacy host decisions without a bundle pin retain their
existing behavior. The panel has no new submit operation; a later
increment will connect a host-provisioned staging manifest to the
authenticated interface. Phone boundaries and categorical observations
remain in the private bundle; they are not yet carried in the
SonicMoves export contract.

Twelve new isolated Python tests and ten existing readiness tests
passed together on SQLite (22 total). Full prepared-candidate staging
regression added but not run locally due to checkout DNS failure.
See E-SPEECH-072.


## Provisioned browser submission API

The host may provision a private JSON manifest with schema
`gobshite.youtube-panel-stage-manifest.v1` and a `decisions` array
(up to 100 distinct items). Each entry is the exact bundle-bound host
decision described above, including `action: "stage"` and
`review_bundle_sha256`. Configure the server process with
`GOBSHITE_PANEL_STAGE_MANIFEST` (canonical absolute file outside the
daemon workspace) and `GOBSHITE_PANEL_STAGE_MANIFEST_SHA256` (canonical
JSON digest). Both must be provided together; neither is exposed to
the browser. Without them, stage-status reports not-provisioned and
stage-submit is rejected. This is explicit host authorization, not a
feature flag for ordinary review functionality. Do not commit manifests
or their private input files.

The authenticated stage-status request contains only operation, item,
prepared_pin and observation_pin. Its response reports not-provisioned,
drafts-changed (including unavailable or mismatched evidence),
provisioned, retry, reserved-unavailable, reserved-other, disposed-other
or staged. It includes the exact decision digest when provisioned and
a terminal receipt only for a matching completed stage. Provisioned
means the saved bundle and independent review match; it does not mean
the grant or qualification is passing. Those checks run in the
existing staging route. The stage-submit request adds decision_pin and
must match the current manifest entry exactly; no caller-supplied
paths, grants, review files or overrides are accepted. Both operations
retain same-origin bearer authentication and the 4096-byte request
limit. A successful response is the existing immutable pending-stage
receipt, not approval or training authorization.

Keep the same host decision provisioned until uncertain submissions
are reconciled; do not rotate it silently. The status operation can
inspect an existing intent or terminal receipt without opening an
editable draft. A retry must use the same immutable decision. Browser
controls, including recovery before draft loading, remain a subsequent
increment. Five isolated tests passed using the actual staging module
and disposition journal with a substituted bundle fixture. Full
adapter, manifest file-loading and Node request integration tests
remain unexecuted locally (GitHub checkout DNS failure).
See E-SPEECH-073.


## Browser submission and recovery controls

The panel checks submission status before opening detail or editable drafts.
A matching reserved submission can therefore be retried without reopening
audio or draft records; a matching terminal receipt removes the candidate
from the local ready page. A different or unavailable reservation is
displayed without offering a replacement decision.

For a new submission, the controls require a provisioned decision, a
current clear saved-draft checklist and no unsaved changes or loaded
revision mismatch. Explicit confirmation is required. The backend remains
authoritative for independent qualification, detector vetoes and grants.
The browser stores only the four exact candidate/decision digests in
sessionStorage before attempting submission, never credentials, audio,
transcripts or independent staging inputs. If this storage write fails,
the browser does not attempt the submission. The tab-local reference
survives a same-tab reload or disconnect/reconnect; it is not a guarantee
of recovery after tab closure or clearing browser storage. The operator
may inspect and retain the reference for host-side reconciliation.
While a local reference is outstanding, ordinary queue navigation and
new submissions are blocked until a matching receipt is received or the
operator explicitly clears the local reference. Clearing it does not
cancel or reverse any host operation. The host manifest must retain the
same decision until recovery is resolved. Refreshing status never silently
substitutes a changed host decision; retries require explicit confirmation.

A verified pending-stage receipt displays its corpus IDs and recorded
time and clears the tab reference; this is neither corpus approval,
export authorization nor training. No actual corpus submission is made
by the component tests. Five isolated Node tests and five isolated
Chromium interaction groups passed. The full Next.js browser fixture
for lost responses, same-tab reload, stale decision refusal, identical
retry and terminal receipt recovery was added but remains unexecuted
locally due to GitHub checkout DNS failure. See E-SPEECH-074.


## Pending corpus inspection API

Set `GOBSHITE_PANEL_CORPUS` to one existing canonical absolute research
registry path outside the daemon workspace. This is a host-controlled
registry selection, not an ordinary feature flag; no browser input
selects a database or a filesystem path. The setting is independent
of the staging manifest, so older pending clips can still be inspected.
Existing state and inventory configuration for the panel remain required.

The authenticated `corpus-list` operation takes a nullable `after`
digest and returns up to twelve pending clip IDs plus a keyset cursor.
Listing IDs is not a grant or eligibility check. `corpus-detail` and
`corpus-audio` accept only a clip digest, check current pending state,
immutable record and PCM identity, grant binding and native sample
clock, and reuse the registry's active-grant validator. Read-only SQLite
connections accept existing research schema versions 2 and 3; they
do not create or migrate the registry. The preview cap is 8 MiB including
the WAV header, and the detail projection is capped at 1 MiB.

The detail projection preserves the candidate transcript, independently
reviewed word frames and phone sequences, quality intervals, selected
capture provenance, qualification/pipeline digests and a context field
inventory. It does not expose raw proof references, arbitrary context
values, provider provenance or grant records. Quality interval clocks
are original source frames and may straddle the final clip; they are
not relabelled as clip-exact measurements. The WAV endpoint uses the
existing private/no-store byte-range response and preserves native PCM.
Neither inspection nor listening approves or exports a recording.
A final reviewer still needs access to the underlying authorized context
and rights evidence on the host.

Nine isolated SQLite tests passed with the exact inspection module and
synthetic active-grant validation. Request tests and an extension to the
synthetic staging fixture were added but not executed locally because
of checkout DNS failure. Browser inspection controls and final review
mutations are subsequent increments. See E-SPEECH-075.


## Pending corpus inspector

After authenticating, select **Pending corpus** in the workspace navigation.
The inspector uses the existing host-configured research registry. It lists
twelve clip identities per page, retrieves detail only after selection, and
fetches private audio only on an explicit request. Switching workspaces
uses the existing unsaved-draft confirmation and is blocked while a local
submission recovery reference is outstanding. Leaving the inspector aborts
its request and revokes the current audio object URL.

The inspector displays the exact original source-frame span, native rate,
channels and PCM digest, the reviewed transcript, word frames, confidence
and phone sequences, independent quality intervals, capture provenance,
qualification and pipeline digests, and a context evidence inventory.
Word seeking subtracts the clip's native start before dividing by its
sample rate. The client validates the WAV layout and SHA-256 of the PCM
against inspected detail before exposing playback. Failed audio validation
clears the inspected detail and playback. The word sequences do not imply
phone-level timing, and quality intervals retain their original clock,
even when they straddle the clip. Context values and private proof
references remain on the host. This is a read-only inspection interface;
final approval/rejection and export are separate future increments.

Five isolated Node tests and six isolated Chromium interaction checks
passed. The browser harness used the exact component with selected CSS,
synthetic responses, React 16 compatibility shims and a fixture-only
Python SHA-256 bridge because local navigation and Web Crypto were
unavailable in the in-memory test context. Actual Node Web Crypto
validated the exact WAV helper. The full Next.js browser regression
was added but not run locally because repository checkout DNS failed.
See E-SPEECH-076.


## Final corpus review API

The same authenticated, host-selected research registry now supports
`corpus-review-status` (operation and clip_id only) and `corpus-review`
(operation, clip_id, decision, speaker, dialect, transcript, checks and
evidence). The decision must be approved or rejected; the pseudonymous
speaker identifier, dialect label, bounded transcript and operator
evidence reference must be explicitly supplied. Every existing review
check is a boolean, and all eight must be true for approval:
whole_clip, speaker_attribution, transcript, audio_quality, context,
privacy, synthesis_rights and split_independence. The evidence text is
hashed into the existing private review record, not returned. Do not
send raw consent records or credentials. Context additions remain
host-side; no context claims or new alignments are manufactured.

The final mutation uses an existing research registry with a write
transaction (no creation or migration) and shares the host review
record validator. Approval rechecks exact clip and PCM identity,
native clock, current grant/source/group/capture bindings and reviewed
speaker against the consent grant inside the write lock. Rejection
does not require an active grant or disclose audio. This permits an
operator to reject a clip even when rights have expired. Neither
operation purges a clip or reverses a terminal decision.

The returned receipt identifies the clip, decision, request SHA-256,
review SHA-256 and reviewed UTC. The request digest is the canonical
JSON digest of the object containing clip_id and review, where review
is the stored normalized review record without reviewed_utc (including
the evidence digest, explicit empty context and false corrected-text
alignment flag). Repeating identical inputs returns the existing
receipt; different inputs cannot overwrite a final decision.
Status returns pending or the matching redacted terminal receipt even
after grant expiry, without exposing transcript, speaker or proof
contents. The receipt describes a historical decision, not current
export or training authorization. Live rights and qualification checks
remain necessary for export. Review requests retain the existing 256 KiB
upper body limit and individual field limits; status is capped at 4096
bytes. Browser final-review controls remain a subsequent increment.

Fourteen new isolated final-decision tests and nine existing inspection
tests passed together (23). Two Node request-contract tests passed.
The actual active-grant/corpus integration fixture was expanded but
not executed locally because of checkout DNS failure. See E-SPEECH-077.


## Final corpus review controls

The pending corpus inspector now includes an explicit final decision form.
The final transcript starts from the inspected staged text; the pseudonymous
speaker, dialect and private evidence reference are deliberately blank.
Every review declaration starts unchecked. Changing any of these four
fields clears all eight declarations. Approval requires verified native
audio to have been loaded and all eight declarations to be checked;
loading audio is not proof of listening. The reviewer must actually
inspect the whole clip and the underlying host evidence. A changed final
transcript does not acquire the original word/phone alignment. Rejection
can record failed checks and, after checking pending status, can use
operator-supplied host evidence even when inspection is unavailable.

The form requires explicit confirmation before sending an immutable
decision. It computes the exact canonical request digest, matching the
Python record format (including UTF-8 evidence hashing and sorted keys),
and stores only clip_id, decision and request_sha256 in tab sessionStorage.
If storage or digest calculation fails, no mutation is attempted. The
form, transcript, evidence text and credentials are not persisted there.
A verified matching receipt removes the pending ID from the current page
and clears the recovery reference and private playback. If the response is
lost, queue changes are locked while recovery is unresolved; the next visit
to the pending corpus workspace checks the recorded decision by clip ID.
If still pending, retry requires re-entering the same values and checklist,
or retaining them in the live component, and matching the original digest.
A different terminal decision cannot satisfy the original request. Clearing
a local reference is explicit and does not undo any server decision.
Workspace navigation and disconnect warn about unsaved final-review fields;
tab closure or cleared storage may still require host reconciliation.
Approval receipts do not authorize export or training.

Five isolated Node tests passed, including a cross-language Unicode digest
fixture. Six isolated Chromium component interactions passed using synthetic
props and callbacks. The full Next.js recovery fixtures were added but not
run locally due to GitHub checkout DNS failure. See E-SPEECH-078.


## Corpus coverage overview API

The authenticated `corpus-overview` operation accepts only its operation
name, using the already configured private research registry. No extra
configuration, browser-supplied paths or refresh mutations are required.
It returns exact historical pending, approved and rejected decision
counts and, when available, a bounded read-only projection of the
existing incremental research coverage index.

`coverage_state` distinguishes `legacy-registry` (schema 2),
`uninitialized` (no bound policy), `stale-policy` (older index format
or changed regional profile inventory), and `available`. The first
three return null coverage, not zero measured coverage. The host's
normal coverage refresh owns index initialization and migration.
The API validates the existing index invalidation schema; counts and
coverage are obtained within one read transaction. It does not
load clip audio, transcript, review bodies or grant bodies.

Available coverage identifies the index policy and qualification
digests, exact indexed/unindexed approved counts, scanned/unscanned
index counts, and the counts classified as counted, stale
(missing/revoked/expired grant or stale indexed entry), other
qualification or unassigned region. The projection scans at most
5000 index rows and 16 MiB of compact index bodies, with a 64 KiB
per-entry limit. An incomplete index or bounded partial scan sets
`truncated`. A complete scan can still have exclusions. The
as-of UTC records the time at which cached expiries were assessed.

The regional rows aggregate only counted entries: clip count and
native duration, pseudonymous speaker-alias and source-ID diversity
(distinct count, largest duration share, effective count), source
kind and human-reviewed context durations, positive reviewed-phrase
hits and separate positive provisional acoustic target hits. This
reuses the existing diversity accumulator; it returns no individual
aliases, clip IDs, transcripts or source/grant records. A missing
region/target is not a measured deficit: target minima and zero-hit
inventory require the host's bound target configuration. Provisional
acoustic hits are not verified phoneme coverage or acoustic-quality
measurements. This snapshot does not rehash PCM, revalidate grant
bodies or run live export qualification; both authorization flags and
the live-export-check and verified-acoustic-match flags remain false.

Thirteen isolated Python tests and two Node request tests passed.
The test comparing against a real synthetic incremental-index refresh
was added but not executed locally because GitHub checkout DNS failed.
The visual dashboard, reviewed-phoneme/acoustic-quality distributions
and live export preflight remain subsequent increments. See E-SPEECH-079.


## Visual corpus coverage dashboard

Select **Coverage dashboard** within the authenticated workspace. It
automatically requests the existing corpus-overview operation and offers
a read-only refresh. The screen separates historical pending, approved
and rejected decisions from counted cached coverage. Index completeness
accounts for counted clips, stale grants or entries, other qualifications,
unassigned regions, unindexed approved clips and bounded-scan omissions.
A complete scan can still have exclusions. Unavailable policy/registry
states retain historical decision counts but show no measured coverage.

Regional duration bars and a clip-count table support selection of a
regional detail view. It displays speaker-alias and source-ID diversity,
largest duration share, effective count, source-kind duration and reviewed
context distributions, including unknown and conflicting categories.
Reviewed phrase hits and provisional acoustic target hits appear in
separate tables. They are positive hits only: absent targets and regions
are not zero observations, verified phoneme coverage or collection
shortfalls. Target minima, verified phonetic and acoustic-quality
distributions require additional evidence.

The client checks exact response keys, authorization flags, index and
regional accounting, bounded counts, durations, concentration statistics,
category distributions and target identifiers before rendering. A refresh
invalidates the previous snapshot; malformed or unavailable responses
do not leave stale charts on screen. Leaving the dashboard aborts its
request. Navigation continues to use the existing unsaved-review and
submission-recovery guards. No index refresh, grant validation, corpus
mutation, export or training is performed from this screen.

Five isolated Node tests and six isolated Chromium interaction checks
passed with synthetic data. A region-select label defect found by the
browser test was fixed and the test rerun. The full Next.js workspace
fixture was added but not executed locally because GitHub checkout DNS
failed. See E-SPEECH-080.


## Bound collection target inventory

The normal host incremental coverage refresh/report now retains the
validated target inventory in the existing coverage policy row. The
stored definitions must match targets_sha256. Existing digest-only
policy rows are enriched automatically on the next normal index
operation, without invalidating entries or changing the policy digest.
No new file, environment setting, schema version or separate index is
required. Legacy index-format migration and explicit policy resets
retain their existing behavior. Older software that expects an exact
four-field stored policy row must not be used to read the enriched row;
the public policy digest still represents those original four fields.

The dashboard receives the target projection in the same read-only
snapshot as indexed coverage. Every configured regional target is
included, even if its region has no counted recordings. Each target
reports its configured minimum, observed clip hits, evidence basis,
and shortfall. The shortfall is max(0, minimum - observed) only when
the cached scan is complete and no other qualification is represented,
consistent with the existing collection baseline restriction.
Partial scans and mixed qualification show observed lower bounds and
null (unknown) shortfalls; an unbound inventory has no target rows.
Expired/revoked and unassigned rows remain excluded from the counted
scope. An indexed region, target identifier or evidence basis that
does not match the retained inventory fails validation.

The visual target table shows reviewed-text and provisional-acoustic
targets separately by evidence label, including zero-hit regions.
A clip may hit multiple targets; these are not disjoint clip totals.
No verified phonetic coverage, acoustic-quality measurements, live
export authorization or new collection scheduling behavior is implied.
The existing automatic collection policy is unchanged.

Twenty-four isolated SQLite tests (11 new) and nine Node tests (4 new)
passed, with six isolated Chromium checks. The real incremental-index
parity and full Next.js fixture were extended but not run locally
because GitHub checkout DNS failed. See E-SPEECH-081.


## Reviewed phone sequences and acoustic distributions

The normal bounded host index refresh now also selects older counted
entries without speech_metrics, after prioritizing previously unindexed
approved clips. It reuses the existing qualified entry loader, rights
checks and byte budget and replaces the derived cache row transactionally.
Already enriched rows are not reprocessed. No schema bump, policy reset,
or new configuration is required. The existing policy identity and
collection target counting semantics are unchanged. While enrichment is
incomplete, older counted clips retain their regional and target counts
but contribute to the explicit not-indexed phone evidence category.

The compact speech metrics use independently reviewed staged word
sequences only when the final transcript exactly equals the staged
candidate text and the reviewed words match that candidate. Changed
transcripts are separately excluded; missing/invalid evidence is
unavailable, not a measured absence of a phone. Empty phone sequences
mark words without labels. Counts are occurrences and clips containing
a label, not verified phonetic intervals, a phoneme inventory or
pronunciation accuracy. Per-clip label and token budgets are 256 and
16000; region output shows at most 128 labels, with explicit omitted
label/token counts. No word text, phone sequence order, source identity
or new context claims are returned.

Quality uses the independently reviewed interval measurements retained
in the staged record. Intervals are intersected with the final native
clip clock, requiring full nonoverlapping coverage and aligned evidence.
Six histograms summarize speech quality, clean background, overlap,
music, clipping and bandwidth, weighted by covered native duration.
Bins are lower-inclusive/upper-exclusive except the final bin; the
reported percentages are the original normalized interval scores,
not freshly measured sample percentages or model accuracy. A missing
full-span measurement is excluded, and quality coverage is reported
against the counted regional duration. No PCM is read by the panel
overview. Existing cached expiry/qualification exclusions continue
to apply; export and training remain unauthorized.

The selected regional detail includes both summaries, with explicit
not-indexed/changed/unavailable states and duration bars. Client validation
checks histogram boundaries, sums, phone label/token counts and false
authority flags. Legacy responses without these metrics remain readable.
Forty-three isolated Python tests (19 new), 13 Node tests (4 new) and
five isolated Chromium checks passed. The full host index lifecycle
and integrated browser fixture were extended but not run locally due
to checkout DNS failure. See E-SPEECH-082.


## Scoped annotation export contract

Bundle-bound staging now retains the exact human annotation snapshot
validated under the existing disposition reservation lock. The qualified
corpus stage rechecks its original bundle SHA-256, all three saved
revision digests, confirmed draft records, native prepared-source clock,
readiness checks and correspondence to the independently supplied review.
Independent speaker/quality evidence, qualification, active rights and
the final approval workflow remain authoritative.

Each new qualified selected clip carries an optional
`record.review_annotations` object with schema
`gobshite.scoped-review-annotations.v1`. This is part of the immutable
corpus record and therefore its clip identity and the existing manifest
and live revalidation contract. It contains:

- Original bundle SHA-256, prepared candidate binding, and transcript,
  acoustic and phonetic revision identifiers/digests.
- Native sample rate, half-open absolute decoded source-frame scope and
  coordinate-system label.
- Staged word text and original bundle word index, exact word boundaries
  and manually annotated phone labels/boundaries within each word.
- Categorical human listening intervals intersected with the selected
  clip scope, retaining the original observation categories.
- Explicit `applies_to: "staged-transcript"`,
  `phone_boundaries_independently_verified: false`,
  `acoustic_scores_calibrated: false` and
  `training_authorized: false`.

Only complete selected words are retained. A clip cutting a reviewed word,
or differing from the independently reviewed word clocks/text/phone
sequences, is rejected. The full private parent bundle remains in the
review journal; the exported projection does not reveal words from
neighbouring clips. Original bundle and revision hashes identify those
full records, not the scoped projection. Unassessed quiet margins remain
unassessed; clipping a listening interval is not a new measurement.
Independent calibrated quality intervals and model observations remain
separate in their existing record fields.

The existing research export includes the immutable record unchanged,
with no new top-level manifest schema or browser request fields.
Consumers must compare `entry.review.transcript` to
`entry.record.candidate.text`; these annotations always refer to the
latter, even if the final reviewer corrects the text. They must not be
attached to corrected text or promoted into independently verified
phone alignments. Legacy records without the optional field remain
valid and have no preserved manual phone timing. For clip-local
coordinates subtract scope[0] from each source-frame boundary; do not
resample or infer word/phone times. The private manifest still requires
live rights revalidation before use. SonicMoves consumer support and
qualification remain a separate increment.

Existing terminal decisions and historical clip IDs are not rewritten.
New identical submission retries reproduce the same annotated record.
If a pre-upgrade unresolved submission already committed an otherwise
identical unannotated clip, retry can hit the existing duplicate-PCM
identity guard; reconcile that reservation on the host instead of
silently altering the old record. No historical annotation backfill or
automatic corpus approval/export/training is performed.

Seventeen isolated projection and validation tests passed with exact
copied module and test blobs and the relevant existing validator slices.
The full synthetic staging fixture now covers interruption after
corpus commit, final text correction, export, metadata tampering and
revocation. It remains unexecuted locally because repository checkout
DNS failed. See E-SPEECH-083.


## Scoped annotation consumer conformance

The dependency-free Python reference
`gobshite.synthesis_annotation_contract.annotation_view(entry)`
checks the optional annotation field against the immutable corpus and
review digests, source/clip/audio clocks, prepared observation, revision
references, ordered complete word and phone intervals, independent word
evidence and categorical listening coverage. It is invoked by the existing
qualified entry loader before export and live revalidation. Legacy records
without annotations retain the original behavior. The stored export format,
clip IDs and manifest schema do not change.

The reference returns None for a legacy unannotated entry or a
`gobshite.clip-relative-review-annotations.v1` evidence view. Coordinates
in staged_words and acoustic_intervals are exact integer native frames
relative to the selected clip start, with source_scope and sample_rate
retained. The original record remains unchanged and retains the full
prepared binding and provenance. Unassessed margins are not fabricated.
final_transcript_matches is a literal equality comparison only; the view
always labels its word/phone evidence as staged_words and never creates
final-transcript alignment. Phone boundaries are not independently verified
and listening categories are not calibrated scores. A digest-consistent
view alone does not verify the original private bundle, WAV bytes, live
rights, qualification or training authority. A consumer must still use the
existing live registry revalidation and separate training authorization.

Twenty-four new conformance tests and seventeen existing producer tests
passed together in isolated Python execution, with the exact module/test
Git blob identities checked. The full synthetic staging/export fixture
also invokes the reference, but remains unexecuted locally because
GitHub checkout DNS failed. SonicMoves repository access returned 404
and installed repository search found no match, so no actual SonicMoves
importer was modified or qualified. This reference is producer-side
conformance evidence, not a substitute importer. See E-SPEECH-084.


## Licensed reader excerpt review

The `/licensed-review` page uses the existing loopback same-origin/token-authenticated API. Configure the panel host with `GOBSHITE_PANEL_LIBRIVOX_HISTORY` (absolute canonical acoustic-history manifest), `GOBSHITE_PANEL_LIBRIVOX_HISTORY_SHA256` (exact file digest), and `GOBSHITE_LIBRIVOX_REVIEW_STORE` (new or existing canonical private review manifest path in a separate existing directory). The existing `GOBSHITE_PANEL_PYTHON` and token configuration apply. The host pins the selected history; the browser cannot supply paths. The queue exposes opaque task and PCM pins, catalogue reader ID, duration and current decision; the audio operation audits the selected passing cohort and verifies the returned WAV bytes. The reviewer listens and explicitly confirms a useful/not-useful judgment. Decisions are saved under a local OS lease, validating the entire proposed feedback manifest before atomic publication. Identical retries recover the same receipt; conflicting decisions are refused rather than overwritten. No decision approves a corpus clip, confirms an accent, or grants training rights.

Configure the same `GOBSHITE_LIBRIVOX_REVIEW_STORE` on the discovery daemon; do not also configure the older pinned review-history environment variables. Each discovery attempt automatically snapshots the current store and validates its evidence through the existing feedback reader. Missing store remains neutral. The panel host must explicitly select a compatible acoustic history; no cross-model migration, correction UI, or automatic task-source rotation is provided in this increment. Keep the store and lock separate from all source and model trees. No raw evidence paths are returned to the browser. The operator-confirmation evidence digest is a deterministic attestation binding the decision and exact task/PCM; it is not independent proof of listening or research rights.


### Automatically populated licensed review queue

The panel no longer requires manual history-manifest selection when its host has the existing `GOBSHITE_PANEL_STATE` and exactly one of `GOBSHITE_LICENSED_SPEECH_SCHEDULE` or `GOBSHITE_LICENSED_SPEECH_QUEUE` configured, together with `GOBSHITE_LIBRIVOX_REVIEW_STORE`. Use the same private state and authorized preparation configuration as the daemon. Remove both explicit panel history variables to enable automatic selection; supplying both retains the pinned manual override, and supplying only one fails closed. Each request rebuilds a deterministic private snapshot using the existing terminal-completed reader cohort selector, newest schedule's model fingerprint, and 32-cohort bound. The snapshot is temporary, not a mutable shared history pointer. Refreshing the review queue picks up newly completed schedules; unchanged evidence produces the same digest and task IDs, preserving saved judgments. Changed evidence invalidates stale audio and save requests. An empty completed set produces a valid empty queue without modifying the store. No browser-supplied paths, new acquisition, model inference or training authorization occurs. An existing review store with a different model fingerprint must be handled explicitly; it is not overwritten. Partially completed schedules and history outside the currently configured preparation queue remain outside this automatic selection.


### Review individual committed batches

Automatic review now exposes each batch as soon as its parent preparation worker commits the batch's exact plan and result digests. Waiting, running and blocked schedules may contribute their previously committed prefix; a batch directory or receipt not named by that prefix never becomes a task. A schedule with no committed batches remains empty. Completing or failing another attempt does not invalidate the current packet unless the selected cohort evidence actually changes. Refresh the queue to obtain new tasks after a successful commit. The scheduler preserves its last committed batch timestamp across active attempts; legacy in-progress statuses use their attempt-start time as an ordering proxy until updated. Model isolation, the 32-cohort bound, and immutable judgments remain unchanged.


### Historical licensed review access

The private workspace now retains a committed cohort index in `.gobshite/librivox-committed-cohorts.json` (with a separate OS lease file). The automatic panel and discovery selector add verified parent-committed bindings, and preparation workers record their committed prefixes after status publication and recover them on later ticks. Removing a preparation queue or replacing a schedule no longer removes its archived bindings. Keep the indexed cohort directories and their evidence intact; the index does not copy audio. The automatic panel can open the archive without a currently configured schedule. Its default model is the existing review store's fingerprint if one exists, otherwise the newest archived model. Set `GOBSHITE_PANEL_LIBRIVOX_MODEL_SHA256` to choose a particular model with a compatible or new review store, and `GOBSHITE_PANEL_LIBRIVOX_HISTORY_PAGE` to a zero-based page from 0 to 7. Each page contains at most 32 cohorts, newest first. The explicit pinned history override remains supported. Historical model and page choices are host configuration, not browser controls. The existing per-store 32-cohort review limit still applies; use separate stores for separate model/page populations until sharded review storage is available. Existing decisions are not erased or silently pooled. The index caps at 256 cohorts and refuses additional entries instead of discarding older ones. Archival follows status commit; a crash before archival is recoverable while the original schedule and status remain accessible, but replacing an unarchived configuration before recovery can strand that evidence.


### Historical review navigation and model-specific decisions

The licensed review page now loads the authenticated historical model catalogue and provides a model selector, previous/next page buttons and an unreviewed-only filter (enabled by default). Pages retain the existing 32-cohort bound; the catalogue reports model fingerprints and cohort counts, never source paths. Scoped audio and save requests bind model, page, exact history digest, opaque task ID and PCM digest. A stale page or changed history cannot authorize a different recording. The explicit pinned history override is still a single packet without browser navigation. Host model/page settings remain defaults for unscoped requests; browser navigation may select other retained models in the authorized archive.

`GOBSHITE_LIBRIVOX_REVIEW_STORE` is the stable base path. An existing compatible legacy file remains the selected store for its model; other models use sibling files named `<base-name>.model-<fingerprint>.json`. Each model store now supports up to 256 cohorts (matching the retained archive bound), without mixing decisions across model versions. Keep the base and sibling files together and private; do not replace the base with a different legacy file. The panel validates the whole proposed store before atomic publication, so very large histories can increase audit latency; this has not been benchmarked. No decision is silently overwritten, no audio is copied, and the existing 256-cohort index cap remains.


### Incremental review validation

A new judgment fully audits its selected cohort once. Before publishing the updated private store, the panel rebuilds a bounded chapter-keyed observation index from the exact historical source-plan and results-journal pins. It checks model identity, chapter and PCM bindings, explicit decisions and cross-cohort conflicts without rereading every historical audio file. This metadata index is not an audio audit. Discovery continues to fully re-audit every contributing cohort before using the judgments for ranking. A corrupt historical audio asset can therefore leave an unrelated review save unaffected but must block feedback until repaired. No persistent trusted audit cache is introduced. Historical metadata scanning remains linear in the store size.

The TypeScript helper interfaces also explicitly declare their nullable recovery/submission arguments, addressing seven production-build type errors reported by [CI run 53177515526](https://github.com/kieransimkin/Gobshite/actions/runs/53177515526). Node tests passed in that run; the production build failed and browser tests were skipped. The corrected branch has not yet been verified by CI.


### Browser regression repair and exact metadata parsing

The #234 [panel CI run 53178651410](https://github.com/kieransimkin/Gobshite/actions/runs/53178651410) passed Node tests, production build and type checking. Its browser suite reported two passes and six failures. Five failures were ambiguous alert locators matching both the application notice and the Next.js route announcer; the phonetic test fixture also omitted the current candidate observation pin. The browser cases now target application notices and supply the missing pin. A new synthetic browser case exercises licensed historical model/page selection, pending filtering, explicit listening confirmation and the exact saved-decision binding.

Review indexing parses bounded metadata bytes only after checking their digest, instead of hashing and independently rereading the JSON. It distinguishes raw journal `actual_sha256` from audited registry `source_sha256`. Duplicate keys and changed pins still fail closed. Full discovery audits and final metadata rechecks remain mandatory. The new tests have not yet been executed; persistent sharding and measured performance remain outstanding.


### Persistent advisory catalogue shards and benchmark

The historical model selector now reports model-wide eligible and unreviewed excerpt counts, plus unavailable cohorts. Compact per-cohort task-ID projections are stored under the private workspace `librivox-review-catalogue/` directory, keyed by canonical cohort binding and exact plan, journal and model pins. Warm catalogue reads still check the live metadata bytes against their pins but avoid decoding the original journal again. Invalid shard contents fall back to pinned metadata; inaccessible or changed cohort evidence is excluded and reported. These derived counts are advisory, not proof of intact audio, and must never authorize a task, review write or collection feedback. Existing canonical task lookup, selected-cohort audit, cross-cohort decision validation and full feedback audits remain unchanged. The current archive cap of 256 cohorts remains. A structurally valid but locally modified cache can misstate counts; remove derived shard files to regenerate them from the pinned metadata. The cache is not a backup or a trusted evidence store.

Run the reproducible synthetic metadata-only benchmark on the host with:

```sh
uv run python -m gobshite.librivox_review_catalogue --cohorts 256 --excerpts 10 --repeats 3
```

It uses a temporary owned directory and reports cold/warm elapsed seconds, hit/miss counts, bytes read, cache size, platform and Python version. It validates identical eligible-task totals across runs; it never downloads or audits audio. No measured latency claim is made before execution. The browser test suite in [CI 53180127187](https://github.com/kieransimkin/Gobshite/actions/runs/53180127187) passed 8 of 9 cases, including the licensed review regression. The remaining transcript restoration assertion matched both outgoing disabled and incoming controls; assertions now scope to enabled controls. New CI remains necessary.


### Expanded historical archive and CI performance evidence

The historical archive and individual model review stores now admit up to 1,024 cohorts (subject to the existing 8 MiB manifest byte budget), with 32 pages of at most 32 cohorts. The existing schema and stored decisions are retained. Host and browser page selectors accept zero-based pages 0–31. Each task page remains bounded to 320 excerpts. Automatic human feedback selects the latest 256 cohorts by first-review insertion order when a model store exceeds that budget; the store itself is never truncated. Explicitly pinned manifests are copied unchanged and full-feedback validation rejects more than 256 cohorts, requiring an explicitly bounded manifest instead. Acoustic feedback still uses at most 32 cohorts. This limits the cost of the discovery feedback audit independently of the expanded review history.

The Linux Python 3.12 CI job now runs the synthetic catalogue benchmark at 256 and 1,024 cohorts (10 synthetic excerpts per cohort, one cold and three warm measurements) and retains the JSON output as `synthetic-review-catalogue-benchmarks`. Reproduce with `uv run python -m gobshite.librivox_review_catalogue --cohorts 1024 --excerpts 10 --repeats 3`. These are metadata-only synthetic measurements, not end-to-end corpus performance or audio quality. No result is claimed until the job completes. The #236 [panel CI run 53181186409](https://github.com/kieransimkin/Gobshite/actions/runs/53181186409) passed Node tests, production build and typecheck, and eight of nine browser tests. The remaining restoration assertion still encountered two temporarily mounted editor regions; the regression now waits for a single region after both transcript and acoustic restores.


### DECTE independent listening workspace

The `/decte` route uses the existing authenticated DECTE task API, browser-side WAV checksum verification, native-frame waveform seeking, editable single-word boundaries and explicit independent listening confirmation. The page intentionally withholds all model/publisher transcript and quality hypotheses; show these only in a distinct later review stage. The current immutable submission can be retried exactly after an uncertain result, but edits are locked once attempted. Browser state is not durable across refresh or tab closure. The full-panel synthetic Playwright regression captures `decte-independent-listening.png` in the existing CI artifact workflow.

Local component evidence: exact committed review-editor.tsx Git blob `8d76a19131d36366adb100b9cb986f0e773cfb99`, SHA-256 `216e6067011fa913383e8fd04078d7423634d200a7a6c1636f437a67e0d777fa`; five synthetic Chromium interaction groups passed in 8.95 seconds. Screenshot SHA-256 `ef6b03653e8be806dbff8b7fdae16e23922f2b6aaba2bb128d438e1352707ecc`. The offline harness used React 16.0.0, TypeScript transpilation, selected existing panel CSS, synthetic audio and mocked API responses, with SHA-256 supplied by Python where browser Web Crypto was unavailable. Local HTTP and file navigation were blocked; rendered offline in a blank page. This is not a full Next.js build or production backend test.


### Durable DECTE draft recovery

The single-task independent DECTE editor now loads a server-side, package-bound draft automatically after verifying the WAV and task details. Explicit draft save/restore preserves incomplete fields and uses an exact previous-revision digest. Final review records a validated immutable submission intent before sending the review request. A fresh authenticated session restores a saved draft, locks a recovered pending annotation for exact retry, or displays a verified completed receipt. Stored annotations and drafts are kept only in the private host output root; no localStorage, token persistence or client-supplied paths. Existing task, media and request bounds remain. A concurrent differing draft must be explicitly restored rather than silently merged; unsaved browser-only work is not durable. The expanded synthetic Playwright regression exercises draft reload, pending reload and receipt reload and retains screenshot capture in CI.


### Multi-recording DECTE queue

The `/decte` sign-in now loads a host-pinned review queue and shows per-recording status, saved drafts, interrupted submissions, and completed receipts. Select a recording to load and replay its source; changing recording warns before discarding unsaved edits. Queue summaries use publisher regional lead, interview ID and publisher speaker-count band to balance review effort. The regional lead is not accent confirmation, and the count band is not speaker identity. A saved receipt is source-replayed when opened. The queue is a fixed host manifest (1–256 task-config references), not a client path picker or automatic corpus discovery. Build it with `uv run gobshite decte-queue-build TASK_CONFIG_DIRECTORY QUEUE_MANIFEST`; the builder validates every `*.task.json`, enforces one private output root and prints the digest to pin in the existing host environment. Existing single-task host configuration is still accepted. All referenced task configurations must use one private output root.


### Post-listening quality workspace

The independent listening page links to /decte/quality. This separate authenticated page reveals StemLab hypotheses only for packages with a completed independent-review receipt. Its fixed API operations are decte-quality-queue and package-pinned decte-quality-detail; the latter replays the original publisher TEI, native WAV, alignment, analysis receipt and retained package before returning comparison evidence. The browser supplies no paths.

The detail view shows human/ASR word edit alignment and original-clock timestamps, WER, native per-channel measurements, event scores, diarization intervals (including publisher-interval overlap context), and optional uncalibrated P.835-style estimates with provenance. ASR confidence and all model outputs are labelled as observations, not truth. Anonymous diarization clusters are local to an analysis block, not persistent speaker identities. Regional lead remains publisher provenance, not speaker accent confirmation.

The post-listening queue is limited to completed reviews and prioritises uncertain decisions, transcript disagreement, overlap, clipping, event-score cautions, ASR flags and missing quality estimates. It is a transparent follow-up heuristic; it never auto-rejects or admits a recording. The TuneMoves handoff panel is currently blocked because the pinned DECTE publisher alignment and review receipt deny training eligibility/authorisation, and the analysis report is research-only and marks training_authorized=false. No export or training action is available from this page. A future export requires a separately verified rights/permission record and explicit corpus qualification/admission. Training remains TuneMoves-only.
