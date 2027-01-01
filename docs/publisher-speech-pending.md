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


## Combined pending-cohort inventory

The read-only local command `uv run python -m gobshite.pending_speech_inventory /absolute/private/inventory-plan.json` audits up to 32 existing cohorts using the original source-specific auditors before comparing their exact source and prepared PCM SHA-256 values. The private plan has schema `gobshite.pending-speech-inventory-plan/1`, `training_eligible: false` and a `cohorts` array. Each entry requires:

- `kind`: `common-voice`, `librivox` or `slr83`;
- `directory`: the canonical absolute existing cohort directory;
- `fingerprint`: the expected native AST fingerprint;
- `results_sha256`: the exact SHA-256 of that cohort's `results.jsonl`;
- `source_root` for Common Voice or `combined_index` for SLR83, as in their source-specific audit. Neither additional field is permitted for LibriVox.

Use the original receipt fingerprints and journal digests, not new guesses. A missing, repeated or mutated cohort fails the command rather than silently reducing its denominator. Output binds the canonical plan digest and includes aggregate counts and durations by source kind, exact-source and exact-PCM collision counts, acoustic holds and distinct pending counts. All records participating in either collision are excluded from the distinct-pending count, including when a collision involves an acoustically held record. The original journals and decisions are unchanged. Output is counts-only apart from the plan digest and fixed explanatory/schema fields. This conservative screen does not establish independent speakers, near-duplicate exclusion, regional labels, rights or corpus admission. Keep the plan private.


## Bounded acoustic recording-reuse screen

After the exact inventory check, run `uv run python -m gobshite.pending_speech_reuse /absolute/private/inventory-plan.json --private-report /absolute/private/reuse-report.json`. This command re-audits the source cohorts, rechecks the pinned prepared WAV and PCM bytes, and uses the existing StemLab `stemlab-recording-reuse-v1` protocol without reimplementing acoustic fingerprinting. The entire plan must contain 2–71 recordings (at most 2,500 pair comparisons); larger plans fail rather than quietly omitting pairs. Separate batches do not establish independence across batches.

All unordered pairs are screened, including held-acoustic recordings. Exact-source and PCM collisions bypass the acoustic comparison and remain suspected reuse. The private report includes opaque local record indices, comparison status and available match-window evidence; stdout includes aggregate counts, durations, exact-inventory summary and report SHA-256 only. Suspected reuse takes precedence over inconclusive comparisons in pending-record accounting. Short or uninformative audio can be inconclusive, and no detected match is not proof of independence. No recording is deleted, no review decision is changed, and no training eligibility is established. The report must be a new file in an existing private directory; existing reports are never overwritten. Keep both the report and plan private. StemLab must already provide the compatible fingerprint protocol.


## Regional balancing of Common Voice intake

New Common Voice spontaneous-English pending plans now interleave deterministic regional-lead buckets, retaining a separate unassigned bucket. Whole-label matches use bundled regional profile names, identifiers, and a small explicit alias set; conflicting regional labels and broad British/English descriptions are not assigned to a specific region. Conflicting specific labels within eligible rows of a publisher pseudonymous group are kept unassigned. Selection consumes a regional slot only when a distinct train-only group and non-excluded source digest are accepted. Exact aliases also admit specific labels previously missed by the broad UK/English filter. The plan preserves the existing pending receipt schema and records the alias-map digest in its selection description. This is source-lead balancing, not verified accent coverage, and does not use pending seconds to reduce approved-corpus shortfalls. Six new synthetic cases authored; actual corpus distribution and integrated validation remain unmeasured.

The existing `uv run python -m gobshite.licensed_speech_pending plan` command automatically uses the balanced policy. Existing plans remain valid under the expanded eligibility rule; no new acknowledgement or training permission is inferred. LibriVox labels and the broad OpenSLR Midlands designation are not assigned automatically to specific regions by this change.


## Coverage-driven licensed intake planning

New Common Voice pending-intake plans reuse the existing daemon-approved corpus feedback automatically when the host collection plan is configured. The shared snapshot validator checks freshness (seven days), current collection-plan and qualification bindings, complete indexed single-qualification coverage, and nonnegative approved regional duration. The licensed selector uses duration shortfalls only (not YouTube publisher or alias bonuses); the existing discovery target is one approved hour per region. Each nonempty regional bucket gets a base selection slot before bonus rounds. A measured relative shortfall g adds floor(3g) slots per cycle, for one to four slots in total. Unmeasured and unassigned buckets retain one slot; rejected records do not consume a slot. Missing, stale, incomplete or invalid feedback falls back to ordinary round-robin; the manifest selection description retains feedback status and snapshot digest when available. No pending material reduces approved deficits, no permissions change, and no daemon work is launched by this read-only planning step.

Use the existing `uv run python -m gobshite.licensed_speech_pending plan ROOT OUTPUT --count 8` command. If the daemon uses a non-default workspace, supply `--workspace /absolute/workspace` or set the usual `GOBSHITE_WORKSPACE`. The host must expose its existing `GOBSHITE_SYNTHESIS_COLLECTION_PLAN` configuration for automatic feedback; no additional feature switch is needed. A short batch can end partway through the initial round, so the base-slot guarantee applies to complete rounds, not every arbitrary batch size. This policy affects new Common Voice plans, not unattended acquisition, historical plans, or reviewed corpus admission.


## Host-authorized automatic local intake

A host-authorized local Common Voice schedule now shares the ordinary idle daemon worker with other scheduled collection and model work. An explicit private configuration binds the publisher metadata, speech-gate configuration and native model fingerprint, and bounds cadence, timeout and batch count. The worker persists a running reservation before starting a lease-protected subprocess; previous completed batches are re-audited against recorded manifest and result digests. Exact original-source hashes and publisher pseudonymous groups from those batches are excluded from new selection. Coverage-weighted planning is reused, without counting provisional speech as approved regional coverage. A successful batch retains pending/held receipts, while failure, cancellation or uncertain interruption blocks automatic replay. No remote acquisition, model download, training or corpus admission is enabled by the schedule.

Set `GOBSHITE_LICENSED_SPEECH_SCHEDULE` in the daemon environment to the absolute path of a private JSON configuration. Use a dedicated, existing, initially empty output directory separate from the daemon state, source and model inputs. Example structure (replace paths and all SHA-256 placeholders with exact local evidence):

```json
{
  "schema": "gobshite.licensed-speech-schedule.v1",
  "source_root": "/absolute/private/common-voice",
  "output_root": "/absolute/private/scheduled-cohorts",
  "speech_config": "/absolute/private/speech-gate.json",
  "speech_config_sha256": "EXACT_SPEECH_CONFIG_SHA256",
  "readme_sha256": "EXACT_PUBLISHER_README_SHA256",
  "metadata_sha256": "EXACT_PUBLISHER_TSV_SHA256",
  "model_fingerprint": "EXACT_NATIVE_AST_SHA256",
  "acknowledge_source_terms": true,
  "interval_seconds": 3600,
  "batch_limit": 8,
  "max_batches": 16,
  "timeout_seconds": 900
}
```

Limits: 1–8 recordings per batch, 1–32 batches per schedule, 900–86400 seconds between batches, 60–1800 seconds subprocess timeout and a 12 GiB disk reserve plus batch headroom. The maximum is 256 selected records, including acoustic holds. A short batch can end before every regional bucket is served. The scheduler requires a full batch of distinct eligible sources; insufficient inventory blocks the schedule instead of silently reducing the denominator. Prior exclusions cover this schedule's own completed batches, not unrelated/manual cohorts or acoustic near-duplicates. Those still require the combined inventory/reuse audit.

The private daemon state file `.gobshite/licensed-speech-schedule.json` records completed batch pins, last-batch counts and status. Each `batch-NNNN` directory retains its plan and prepared cohort. A completed, blocked or interrupted schedule is not automatically replayed. Inspect status and retained files with the daemon stopped before configuring another independent schedule; do not delete evidence or reset a reservation just to force a retry. No automatic recovery/adoption of pre-existing outputs is provided yet. Restart the daemon after explicitly configuring local source terms and paths. This increment has not been run on the host.


## Cross-cohort exclusions for new intake

Prior licensed speech cohorts can now be declared using a byte-pinned private inventory plan, reusing the existing source-specific audit dispatch. Only after a complete successful audit are exact original-source and prepared-PCM digests collected across sources; Common Voice publisher-group digests are excluded only within its fixed release namespace. Both pending and acoustic-held rows contribute exclusions. New manual plans can exclude prior sources and groups; configured schedules apply these exclusions before selection and reject exact decoded PCM collisions against the declared prior inventory and their own audited history after preparation. A collided or partial batch is retained and the schedule blocks instead of counting success. Prior input trees must remain separate from scheduler writers. The method covers explicitly inventoried cohorts, not unknown recordings or concurrent reservations; no claim of speaker independence, near-duplicate exclusion or training eligibility follows.

For a new scheduled run, add the following binding to its existing authorized configuration:

```json
"prior_inventory": {
  "path": "/absolute/private/prior-inventory.json",
  "sha256": "EXACT_FILE_SHA256"
}
```

Use the existing `gobshite.pending-speech-inventory-plan/1` schema, with canonical paths and exact result-journal/model pins for each completed cohort. The SHA-256 is of the actual inventory file bytes, not its canonical JSON digest. Include the prior completed Common Voice cohorts from older schedules and manual runs, as well as any other audited licensed sources available for exact source/PCM comparison. Each schedule revalidates the prior inventory on each batch. For manual planning:

```sh
uv run python -m gobshite.licensed_speech_pending plan ROOT OUTPUT \
  --prior-inventory /absolute/private/prior-inventory.json \
  --prior-inventory-sha256 EXACT_FILE_SHA256
```

The two manual arguments are supplied together. Manual planning cannot compare newly decoded PCM before preparation; use the combined inventory or acoustic reuse audit after manual preparation. Schedules compare exact PCM hashes after preparation, including previous batches within the same schedule. Do not edit a running schedule's binding or remove prior entries to bypass an exclusion. The configured input is bounded to 32 cohorts of up to 64 records each, and all prior evidence remains private. This is not a persistent global discovery registry or concurrent cross-host reservation mechanism. Independent schedules must be coordinated by the operator and use refreshed prior inventory bindings. Existing configurations without a prior inventory remain valid; they now also screen exact decoded PCM across their own completed batches.


## Persistent workspace collection history

A private workspace-wide append-only licensed collection index stores audited cohort result digests and normalized exact original-source, decoded-PCM and same-release Common Voice group digests. It does not store raw audio, transcripts, raw publisher identifiers or cohort paths. Identical evidence entries are idempotent. The manual Common Voice CLI and scheduled child use the same index automatically; planning excludes historical source and group hashes, and preparation holds a local index lease, checks the current exclusions again, and registers fully audited output. A decoded PCM collision is recorded as historical evidence but still blocks successful completion. Existing completed batches in an active schedule can be adopted after their original pinned history audit; older or externally prepared Common Voice, LibriVox and SLR83 cohorts can be explicitly imported using the existing byte-pinned inventory plan. Historical evidence remains exclusionary even when source files are moved or removed, and is not an assertion of present corpus coverage. The index is bounded to 256 cohorts (up to 16,384 records) and 8 MiB, with capacity checked before new preparation. No remote acquisition, training or corpus admission follows.

The index is automatically used by the existing Common Voice `plan` and `prepare` commands and the daemon's licensed-speech scheduler. Set the existing `GOBSHITE_WORKSPACE` or use the same `--workspace` for the two manual commands when the daemon uses a non-default workspace. The index is stored privately at `.gobshite/licensed-collection-index.json` beneath that workspace. A read-only status command reports counts and the index digest:

```sh
uv run python -m gobshite.licensed_collection_index status
```

To seed historical exclusions from completed, audited cohorts:

```sh
uv run python -m gobshite.licensed_collection_index import-inventory /absolute/private/inventory.json --sha256 EXACT_FILE_SHA256
```

For either index command place `--workspace /absolute/workspace` before the subcommand if needed. Import requires the exact bytes digest of a valid existing inventory plan; it re-audits all entries before publication and never publishes partial audit results. Import identical receipts repeatedly without increasing cohort counts. Keep index and lock private. The index is historical rather than a live audit: later collection choices do not reopen every prior source, and entry digests detect ordinary corruption but are not signatures or protection against a malicious local editor. It is not a cross-host database. A crash between preparation and index publication can leave unregistered artifacts; inspect and import any completed receipts before resuming unrelated work. Partial outputs cannot be registered as completed evidence. Direct library calls to low-level `plan` and `prepare` do not implicitly create or mutate the index; coordinated entry points are the CLI and daemon. No existing on-disk cohorts are scanned without an explicit import or an already-authorized active schedule. Keep the separate acoustic near-duplicate screen for non-exact recording reuse.


## VCTK 0.92 licensed read-speech intake

VCTK 0.92 is a distinct licensed read-speech source, not spontaneous conversation. The publisher repository and README identify 110 speakers with varied accents, approximately 400 read sentences per speaker, and CC BY 4.0; the documented delivered audio is 48 kHz/16 bit [vctk2019; vctk-readme2027]. The new local adapter requires the publisher's exact README checksum, pins local speaker metadata and source/transcript bytes, accepts only an explicitly selected mic2 FLAC with matched text and a verified native STREAMINFO clock, and balances broad publisher accent-label buckets (English, British, Scottish, Welsh and NorthernIrish). One recording per pseudonymous publisher group and a 3–10-second native window are selected per cohort. Local offline decoding and the existing StemLab speech gate prepare pending or acoustic-held receipts; decoded sample count is checked against the original clock. VCTK is integrated into the existing pending inventory and historical collection index; the group namespace is separate from Common Voice, whereas exact source and PCM collision checks span sources. No publisher label is a confirmed regional accent, no official train/evaluation split is invented, and no training or qualification is granted.

Obtain the original archive and separate publisher README from [University of Edinburgh DataShare](https://datashare.ed.ac.uk/items/30e7453c-9ea8-48b4-8e18-f96d0dc62928), DOI [10.7488/ds/2645](https://doi.org/10.7488/ds/2645). The publisher lists the archive as 10.94 GB, MD5 `8a6ba2946b36fcbef0212cad601f4bfa`; README MD5 `31b61beec43565e27237dbb738566a7a`. These are publisher edition/integrity hints, not cryptographic authenticity guarantees. Retain the licence and attribution. Use a canonical, extracted local directory with the exact publisher README.txt, speaker-info.txt, txt/ and wav48_silence_trimmed/. The pending importer itself does not download or unpack archives; use the acquisition command below to provision the source automatically. The expected file layout and mic2 choice follow the independently published TorchAudio/TFDS loader descriptions; the actual archive has not been inspected in this development environment. No fallback to mic1 or missing transcript is allowed.

```sh
uv run python -m gobshite.vctk_speech_pending plan ROOT PRIVATE_PLAN.json --count 8
uv run python -m gobshite.vctk_speech_pending prepare ROOT PRIVATE_PLAN.json NEW_COHORT --speech-config LOCAL_AST_CONFIG --model-fingerprint EXACT_NATIVE_GATE_SHA256 --acknowledge-source-terms
uv run python -m gobshite.vctk_speech_pending audit ROOT NEW_COHORT --model-fingerprint EXACT_NATIVE_GATE_SHA256
```

Use absolute paths and an existing local speech configuration with the pinned native gate. The CLI uses the existing workspace history by default; pass the same `--workspace` to plan and prepare if needed. Pending inventory entries use `kind: "vctk"`, `source_root`, `directory`, `fingerprint` and `results_sha256`. Source/audio/text bytes remain private. Attribution: Yamagishi, Junichi; Veaux, Christophe; MacDonald, Kirsten (2019), CSTR VCTK Corpus v0.92, University of Edinburgh, CSTR, CC BY 4.0. The prepared 16 kHz mono PCM is a converted copy; preserve original 48 kHz FLAC as evidence. Up to eight candidate utterances per group are considered for this bounded pilot; broad English/British labels do not establish fine-grained regional origin. Publisher-reported 110 speakers are the complete international dataset, not a measurement of the eligible UK subset. No daemon acquisition schedule is added for VCTK in this increment. Eight synthetic fixtures authored, not executed; actual model gate, archive format compatibility and corpus yield require host validation.


## Resumable VCTK publisher acquisition

The VCTK 0.92 acquisition path now binds the three official Edinburgh DataShare bitstreams (archive, README and licence) to the publisher's MD5 values and records locally computed SHA-256 digests. Transfer is explicitly authorized, bounded by asset size and disk reserve, restricted to the identified publisher HTTPS endpoints, and resumable using a matching Content-Range response; partial data is retained on failure. Completed files are reused only after their checksum matches. The original archive is retained; extraction rejects unsafe names, duplicate/case-colliding paths, symlinks, special/encrypted members and excessive counts or sizes. It publishes only the adapter's supported metadata, text and mic2 audio subset after successful extraction and metadata validation, preserving the separate README and licence. The resulting corpus can be passed directly to the existing indexed pending intake CLI. Acquisition neither confirms accent nor creates training-eligible data.

Provision a dedicated private acquisition directory on a host with sufficient storage:

```sh
uv run python -m gobshite.vctk_acquisition /absolute/private/vctk-acquisition --acknowledge-source-terms
uv run python -m gobshite.vctk_speech_pending plan /absolute/private/vctk-acquisition/corpus /absolute/private/vctk-plan.json --count 8
```

The first command downloads the pinned publisher archive, README and licence, verifies each publisher MD5, records a SHA-256 and byte count for each asset, and extracts the supported subset into `corpus/`. It retains the ZIP and the two publisher documents. The source has a 12 GiB archive cap and a separate 12 GiB extracted-member cap; allow up to 36 GiB of initial free space to cover these caps and the 12 GiB reserve (plus filesystem overhead). Actual extracted size is not measured. The command uses the existing local OS lease and prints periodic byte/file progress. It does not use credentials or a third-party mirror.

Rerun the same command after an interrupted transfer. A `.part` file is appended only on a matching HTTP 206 response with the complete remaining range and exact length. If the endpoint does not support that contract, the command stops without discarding partial data. A complete checksum-matching file is reused. A mismatched checksum or ambiguous file requires operator inspection rather than silently redownloading. If extraction is interrupted before publication, the verified archive remains available for another extraction attempt. If a published corpus exists without its receipt, or if acquisition already completed, the command refuses to overwrite it. After a successful run, use the existing corpus directory for subsequent plans; the acquisition command does not repeatedly extract it. Do not put unrelated files or other processes' writes in this directory. A power loss may leave a staging directory requiring inspection. Local MD5 verification is publisher checksum matching, not signed provenance; SHA-256 pins the locally received bytes.

The official DataShare record lists the archive as 10.94 GB and publishes separate README, ZIP and licence MD5 values. The original large archive has not been retrieved in this development environment, so actual server Range support, full archive layout and real extraction compatibility are not yet established. The intake adapter's existing publisher metadata assumptions are unchanged. Seventeen isolated synthetic tests passed using mocked HTTP and substituted dependency imports; no live transfer, model or training work was executed.


## Unified licensed acquisition manager

The host-local licensed acquisition manager exposes a common typed inventory and operation interface while preserving source-specific provenance and authorization boundaries. Its bundled catalogue distinguishes publisher-download support (VCTK), locally provisioned spontaneous speech (Common Voice), and existing-cohort audit support (LibriVox and OpenSLR SLR83). Offline status separates absent, partially acquired, uncertain extraction, receipt-present, local metadata-validated, audit-required and invalid evidence states. Explicit verification can rehash retained VCTK publisher assets or invoke the existing source-specific pending audit. A VCTK receipt and retained asset verification do not establish that every extracted audio file is unchanged; Common Voice metadata validation does not establish audio availability. Explicit acquisition dispatches to the pinned VCTK adapter without arbitrary URLs. Planning and preparation reuse the existing coordinated source CLIs, including shared historical exclusions, rather than bypassing their validation or index lock. No automatic network action, new corpus grant, training or model download follows.

Use the host-local module (not a public REST or browser operation):

```sh
uv run python -m gobshite.licensed_acquisition list
uv run python -m gobshite.licensed_acquisition status /absolute/private/sources.json
```

The inventory is a private JSON file with canonical, absolute, non-overlapping source directories and stable local source IDs. Example:

```json
{
  "schema": "gobshite.licensed-acquisition-inventory.v1",
  "training_eligible": false,
  "sources": [
    {"id": "vctk-092", "kind": "vctk", "directory": "/absolute/private/vctk-acquisition"},
    {"id": "cv-en6", "kind": "common-voice", "directory": "/absolute/private/common-voice"}
  ]
}
```

For LibriVox and SLR83, point `directory` at an existing completed cohort and include its exact `fingerprint` and `results_sha256`; SLR83 also requires the canonical `combined_index` file. These are audit adapters, not new downloaders. The VCTK directory is the acquisition directory containing `corpus/` and its receipt, not the corpus directory alone. Source directories may be absent if their parent exists. Keep the inventory separate from source trees and any output outside all protected inputs.

```sh
uv run python -m gobshite.licensed_acquisition acquire /absolute/private/sources.json vctk-092 --acknowledge-source-terms
uv run python -m gobshite.licensed_acquisition verify /absolute/private/sources.json vctk-092
uv run python -m gobshite.licensed_acquisition plan /absolute/private/sources.json vctk-092 /absolute/private/next-plan.json --count 8
uv run python -m gobshite.licensed_acquisition prepare /absolute/private/sources.json vctk-092 /absolute/private/next-plan.json /absolute/private/next-cohort --speech-config /absolute/private/speech-config.json --model-fingerprint EXACT_GATE_SHA256 --acknowledge-source-terms
```

The plan and prepare commands accept `--workspace` for the existing shared collection history. Existing VCTK downloads can be reused after explicit verification. Status checks metadata and small publisher documents, but does not hash the large ZIP; verify explicitly rehashes the retained archive. Verify on Common Voice still only checks local publisher metadata, and verify on either existing-cohort adapter re-audits its pinned artifacts. The manager emits aggregate status and no private source paths; it does not automatically provision Common Voice, invent a LibriVox/OpenSLR downloader, or infer permission from catalogue membership. Eight synthetic cases authored; full tests not run because direct checkout failed DNS. No host acquisition or deployment performed.


## Daemon scheduling of licensed acquisition

The host-local acquisition manager now has an explicit daemon schedule binding the exact inventory bytes and a bounded ordered list of supported publisher-download source IDs. The existing idle worker persists a running reservation before invoking a lease-protected subprocess. The subprocess revalidates authorization and storage capacity, dispatches the existing acquisition adapter and records a completed publisher receipt digest only after the manager confirms the published receipt. The parent checks schedule and inventory bytes during execution, emits elapsed-time heartbeats, enforces a configured timeout and cancels and reaps its owned child on daemon shutdown. Previously completed entries are checked against their recorded receipt pins before advancing. Uncertain, failed or interrupted attempts block automatic replay; retained partial downloads can be inspected and resumed explicitly. No acquisition is authorized merely by catalogue membership. This increment schedules provisioning only; it does not automatically run VCTK preparation or train a model.

Use a private, canonical JSON configuration outside the daemon state and all source directories. Example:

```json
{
  "schema": "gobshite.licensed-acquisition-schedule.v1",
  "inventory": "/absolute/private/sources.json",
  "inventory_sha256": "EXACT_INVENTORY_FILE_SHA256",
  "sources": ["vctk-092"],
  "acknowledge_source_terms": true,
  "interval_seconds": 3600,
  "timeout_seconds": 14400
}
```

Set the daemon's environment variable `GOBSHITE_LICENSED_ACQUISITION_SCHEDULE` to the absolute path of this explicitly authorized schedule and restart the daemon. This is a host permission boundary, not an API operation. The source IDs must exist in the manager inventory and have an actual publisher downloader (currently VCTK only). Use a dedicated acquisition directory for each source. The scheduler processes one source per acquisition-worker turn, with 1–8 sources, a 15-minute to 24-hour interval between successful sources, and a 60-second to 8-hour subprocess deadline. It does not unload the resident model. Acquisition now uses a separate worker (see below), so the ordinary queue need not wait for the download to finish. Shared hardware and network contention remain possible.

For VCTK, initial preflight requires 36 GiB plus 16 MiB of free space, minus at most 12 GiB of already observed download/partial bytes. The underlying downloader still checks the actual remaining response length, extraction size and 12 GiB reserve. This conservative preflight can defer a source even where the actual smaller extraction would fit. Already provisioned sources are explicitly reverified without network instead of downloaded again. Completion pins publisher acquisition receipts; subsequent status checks revalidate small evidence and retained asset sizes rather than rehashing the entire archive every poll. Extracted audio is still subject to source-specific intake checks.

The private state file is `.gobshite/licensed-acquisition-schedule.json`. Its status is waiting, running, blocked or complete, with completed source IDs and receipt hashes. A stopped or failed child retains its partial download and other evidence. No automatic retries occur after a failed or uncertain launch; inspect the retained files and use the existing explicit manager acquisition command to verify or resume a safe partial transfer. Inspect and archive the old scheduler state while the daemon is stopped before deliberately authorizing a new schedule. Do not reset or edit status to conceal uncertain work. A changed inventory/configuration pin or completed receipt blocks advancement. This schedule does not start pending preparation or corpus admission and does not provision unsupported sources.

Twelve synthetic regression cases were authored, including daemon wiring and owned-child cancellation, but not executed; no host download, deployment or real queue latency measured.


## Dedicated publisher acquisition worker

Authorized publisher provisioning now runs in a dedicated, single acquisition thread and its own leased subprocess, independent of the ordinary daemon job/model worker. The acquisition stop event is signalled before daemon shutdown, the owned child is cancelled and reaped, and the acquisition thread is joined before releasing the daemon lease. The existing pinned schedule and running/blocked reservation semantics remain unchanged. The acquisition child uses licensed-acquisition-worker.lock rather than worker.lock; a surviving acquisition child cannot take the ordinary model/job lease or permit another acquisition child to overlap. Source directories selected for acquisition, schedule configuration and inventory must now be outside the ordinary daemon workspace, preventing races with workspace file operations. Download and extraction recheck remaining storage plus reserve periodically (approximately ten seconds during chunk processing); extraction also checks the reserve before publication. This is a protective check rather than a filesystem quota or an absolute resource reservation. Network, CPU and disk contention may still affect ordinary jobs, and no new model inference or preparation runs in this lane.

No new feature switch is needed: the existing explicitly authorized `GOBSHITE_LICENSED_ACQUISITION_SCHEDULE` automatically selects the separate worker on daemon restart. Existing schedules whose source writer directories, configuration or inventory live within the ordinary workspace are deferred; deliberately relocate those inputs and configure a new pinned schedule while stopped, preserving existing receipts and reservation evidence. Do not silently reset a running or blocked schedule. The workspace identity, status schema, completed receipt pins and ordinary job APIs are unchanged. Health adds only `acquisition_worker_enabled` and `acquisition_worker_alive` booleans; a live thread does not imply successful acquisition. The acquisition lease is OS-held; never delete the lock file to bypass another worker.

Four new regression cases authored for workspace isolation, independent lease, concurrent transfer/extraction disk pressure; the existing daemon wiring test now also requires a normal styles job to complete while acquisition is blocked and verifies shutdown. Two isolated tests of the revised fetch/extract function excerpts passed (mocked HTTP, time and disk readings, substituted unrelated helpers, real local file and ZIP operations). Full integration, live acquisition, and queue-latency measurements remain unverified because direct GitHub checkout failed DNS.


## Automatic VCTK preparation after publisher acquisition

The existing licensed speech preparation scheduler now supports VCTK cohorts linked to a completed publisher acquisition reservation. A source-specific configuration binds the exact acquisition configuration digest and source ID. Preparation waits until that source has a completed receipt in the acquisition scheduler's state; a blocked acquisition is reported as a deferred error rather than treated as a completed source. The first pending preparation reservation pins the acquisition configuration, inventory, receipt, README and speaker metadata digests; subsequent batches and restarted schedules require the same binding. The parent rechecks these bounded pins and the speech model configuration while the child is active, and both parent and child revalidate the binding before publishing successful completion. The ordinary model/job worker retains its existing lease and shared collection index; VCTK publisher-group exclusions use their separate namespace, and exact source and PCM exclusions span registered corpora. The VCTK-specific plan, prepare and audit adapters are reused, with 3–10-second duration bounds and immutable batch evidence. The legacy Common Voice configuration and its existing status remain supported. No model download, accent confirmation, human approval, synthesis training or corpus admission follows.

Keep the existing authorized publisher acquisition schedule and set the existing `GOBSHITE_LICENSED_SPEECH_SCHEDULE` variable to a private, canonical preparation configuration:

```json
{
  "schema": "gobshite.licensed-speech-schedule.v1",
  "kind": "vctk",
  "acquisition_config": "/absolute/private/acquisition-schedule.json",
  "acquisition_config_sha256": "EXACT_ACQUISITION_CONFIG_SHA256",
  "source_id": "vctk-092",
  "output_root": "/absolute/private/vctk-pending",
  "speech_config": "/absolute/private/speech-config.json",
  "speech_config_sha256": "EXACT_SPEECH_CONFIG_SHA256",
  "model_fingerprint": "EXACT_NATIVE_GATE_SHA256",
  "acknowledge_source_terms": true,
  "interval_seconds": 900,
  "batch_limit": 8,
  "max_batches": 4,
  "timeout_seconds": 1800
}
```

Create an empty, canonical output root beforehand, separate from all acquisition trees, daemon state, model/configuration inputs and other protected source evidence. Both schedules must refer to the same daemon workspace. Do not pass a separate source_root, README/metadata hash or prior_inventory in this VCTK configuration: the root and initial metadata pins are resolved from the completed acquisition, and prior cohorts can be seeded in the persistent collection index using the existing import-inventory command. The single-schedule configuration remains supported; for multiple sources use the pinned preparation queue below. Switching modes requires preserving and inspecting old status while stopped. The existing Common Voice schema is unchanged.

The ordinary idle model/job worker automatically waits for the acquisition completion record before reserving a batch and releasing the resident model. It runs the existing offline native speech gate in a leased subprocess. At most eight distinct publisher groups per batch and 32 batches are supported. Actual eligible group capacity is unknown; exhaustion of distinct groups or insufficient eligible audio blocks the schedule instead of silently repeating speakers or counting partial success. Audited PCM collisions remain historical exclusions and block successful completion. Pending and acoustic-held outputs remain separate from any approved training corpus. The underlying acquisition receipt verifies retained publisher assets at acquisition time, not the complete current extracted tree; each selected recording and matched transcript is pinned and audited by the source adapter. The new scheduler does not rehash the full archive during each poll.

Six synthetic regression cases were added; they have not been executed. No real VCTK acquisition, native inference, live scheduling or deployment was performed in this increment.


## Multi-source licensed preparation queue

The ordinary daemon worker now accepts an explicitly pinned multi-source licensed preparation queue. Up to eight independent Common Voice or acquisition-bound VCTK schedule configurations are listed with exact file digests and stable local IDs. Queue validation protects every schedule's input and output trees, including pending acquisition destinations and declared prior cohort evidence. The round-robin cursor is persisted before dispatch, and each schedule retains a separate reservation and completed-batch history keyed by the queue digest and local ID. A blocked, interrupted, completed or not-yet-ready schedule does not prevent another eligible schedule from advancing. Each queued child revalidates its queue identity and configuration before acquiring the shared collection-index transaction and preparing one batch, and the parent checks the queue digest during execution. Model work remains serial on the ordinary worker, with the separate publisher acquisition lane unaffected. No approval, new data rights or training authorization follows.

Use the existing single-source configuration files unchanged, with separate empty output roots for each schedule. Create a private queue JSON outside all protected input/output trees and daemon state:

```json
{
  "schema": "gobshite.licensed-speech-queue.v1",
  "training_authorized": false,
  "schedules": [
    {"id": "common-voice", "config": "/absolute/private/cv-schedule.json", "sha256": "EXACT_CV_CONFIG_SHA256"},
    {"id": "vctk", "config": "/absolute/private/vctk-schedule.json", "sha256": "EXACT_VCTK_CONFIG_SHA256"}
  ]
}
```

Set `GOBSHITE_LICENSED_SPEECH_QUEUE` to its canonical absolute path, unset `GOBSHITE_LICENSED_SPEECH_SCHEDULE`, and restart the daemon. Setting both is rejected. Up to eight schedules are supported; preparation is serial rather than simultaneous inference, with one eligible batch per queue tick and a 60-second scan cadence. Per-source interval, batch limit, model pin, timeout, source authorization and global index limits are unchanged. Shared source/model inputs are allowed, but all output trees must be disjoint from all protected inputs, including the other schedules' prior-inventory evidence and acquisition destinations. An invalid or changed pinned queue configuration defers the whole queue; a blocked or uncertain individual reservation does not replay and does not prevent another valid schedule from advancing.

The aggregate state is `.gobshite/licensed-speech-queue.json`; independent schedule state files are named `licensed-speech-QUEUE_SHA256-ID.json`. Aggregate status is a snapshot; individual reservation files are authoritative. A not-yet-provisioned source may remain pending without a reservation. A byte change to the queue or member configuration requires deliberate operator inspection while stopped. No automatic migration/adoption of single-schedule state is attempted: retain old receipts and status, seed the existing historical index as needed, and use fresh output roots for newly authorized schedules. Never discard uncertain artifacts to force a retry. This does not multiply model or index capacity, and VCTK distinct-group exhaustion still blocks its schedule.

Eight synthetic regression cases were authored, including a real acquisition-wait configuration alongside a ready local Common Voice configuration. They have not been executed; no live multi-source collection, model work or deployment was performed.


## OpenSLR 83 publisher provisioning

The OpenSLR 83 Midlands female archive now has a bounded publisher acquisition adapter using the exact HTTPS asset URLs listed by OpenSLR [slr83-acquisition2027]. The adapter downloads the archive, publisher description, separate licence and combined index sequentially, retaining the original archive and computing local SHA-256 hashes. Because the consulted publisher listing does not expose a cryptographic checksum, the receipt explicitly records published_sha256 as null; interrupted or uncertain unsigned transfers are retained for inspection rather than automatically appended or replayed. Archive verification enforces bounded flat regular members, rejects unsafe paths, collisions, encryption and unsupported members, and checks ZIP CRC before retaining the exact embedded licence and archive index. Both licence documents are retained, with the published CC BY-SA 4.0 basis recorded. The receipt preserves the fields required by the existing Midlands pending-cohort auditor. The acquisition manager and dedicated scheduler support a distinct slr83-source adapter, with source-specific storage preflight, without changing the existing slr83 cohort-audit contract. This provisions source files only, not actual prepared speech, accent confirmation or training eligibility.

The [publisher listing](https://www.openslr.org/83/) describes eleven archive groups. This initial adapter intentionally supports only the Midlands female archive (98.3 MiB, publisher-reported 246 utterances); other groups require additional archive/metadata compatibility work. These counts are not an observed local corpus yield. The source is scripted read speech, not spontaneous dialogue.

Use a canonical dedicated acquisition directory outside the ordinary daemon workspace:

```sh
uv run python -m gobshite.slr83_acquisition /absolute/private/slr83-midlands --acknowledge-source-terms
```

Alternatively, add an inventory entry with `"id": "slr83-midlands", "kind": "slr83-source", "directory": "/absolute/private/slr83-midlands"` to the unified manager, and run its existing acquire or verify command for that ID. This kind has no cohort fingerprint or results journal yet. It can also be named in a pinned acquisition schedule, with a conservative 12 GiB + 160 MiB initial free-space preflight. The existing `slr83` kind remains the read-only pending-cohort audit adapter; keep provisioning and cohort-audit inventories separate where their source trees overlap. No new preparation adapter is introduced here.

The acquisition directory contains `midlands_english_female.zip`, `about.html`, `publisher-LICENSE`, `line_index_all.csv`, the embedded `LICENSE` and `line_index.csv`, and `acquisition.json`. Audio remains inside the original archive. The archive is capped at 128 MiB compressed, 256 MiB expanded, 1,024 flat members and 16 MiB per audio member. Each asset has an independent byte cap. Status validates retained metadata and archive size, while explicit verification rehashes the retained archive and reruns CRC and embedded-document checks. A local hash detects changes to recorded bytes; it is not a publisher signature or a guarantee of the archive's origin. No automatic redirect or resume of incomplete unsigned files is accepted. An incomplete destination is retained for inspection; choose a new empty directory for a deliberately authorized retry. Existing completed sources are verified without network.

The separate licence and description were consulted on the publisher-listed mirror, but the actual archive and combined CSV were not retrieved in this development environment. Exact archive layout, contents and live transfer compatibility remain unverified. Ten synthetic regression cases were authored, not executed. No live source provisioning, pending preparation, deployment or training performed.


## OpenSLR Midlands pending preparation

The OpenSLR 83 Midlands female acquisition can now be converted into bounded full-utterance pending cohorts. The planner cross-checks the archive-specific and master three-column indexes against retained source evidence, derives opaque publisher-group and script digests, verifies the 48 kHz mono 16-bit original WAV clock, selects complete 3–10-second utterances, and round-robins available publisher groups while avoiding repeated script identifiers, normalized script text and source hashes within a cohort. Publisher-group labels are provisional grouping evidence, not verified identity or accent. Preparation retains original WAV bytes and exact manifest, uses offline FFmpeg conversion and the existing pinned native StemLab speech gate, checks decoded sample count against the original clock, and writes pending/held receipts compatible with the publisher auditor. Newly provisioned archives require the stronger source-row and metadata audit; older audit receipts retain the legacy contract. The manager dispatches the planner and preparer and the CLI holds the shared collection-index lease, excludes historical source hashes, registers audited cohorts, and blocks cross-corpus exact PCM collisions. No training eligibility follows; the scope remains Midlands female, not all eleven archives. The corpus authors' paper (section 6, p. 6538) supports the index layout, filename components and source PCM format [slr83-format2027].

After acquisition, choose a fresh plan outside the acquisition directory and a fresh `pending-*` cohort directly beneath it. The parent-directory layout is required by the existing publisher audit.

```sh
uv run python -m gobshite.slr83_speech_pending plan /absolute/private/slr83-midlands /absolute/private/slr83-plan.json --count 8
uv run python -m gobshite.slr83_speech_pending prepare /absolute/private/slr83-midlands /absolute/private/slr83-plan.json /absolute/private/slr83-midlands/pending-0001 --speech-config /absolute/private/speech.json --model-fingerprint EXACT_GATE_SHA256 --acknowledge-source-terms
uv run python -m gobshite.slr83_speech_pending audit /absolute/private/slr83-midlands /absolute/private/slr83-midlands/pending-0001 --model-fingerprint EXACT_GATE_SHA256
```

The unified manager's existing `plan` and `prepare` commands also dispatch this adapter for `slr83-source`. The `--workspace` parameter selects the shared historical index; use the same workspace for plan and preparation. Do not include an overlapping legacy `slr83` audit entry in the acquisition inventory. Use the pending inventory separately for the completed cohort with kind `slr83` and combined_index pointing to the acquisition's `line_index_all.csv`. Script deduplication and group balancing apply within each new cohort, whereas exact source and prepared PCM exclusion spans the workspace index. Repeated publisher groups across batches are permitted. The adapter fails on insufficient eligible utterances rather than silently selecting incomplete or repeated scripts. The acquisition worker provisions the source; unattended OpenSLR preparation is now supported as described below.

Five synthetic repository cases authored, including full fixture acquisition, WAV conversion with fake decoder/gate, publisher audit and real index registration. Six isolated tests of copied parser and native-clock function excerpts passed in 0.33 s; the full repository tests and actual archive were not run. Exact real archive/CSV compatibility remains unverified.


## Unattended OpenSLR pending preparation

The licensed preparation scheduler and multi-source queue now accept OpenSLR Midlands through the existing completed-acquisition handoff. The schedule binds acquisition configuration, inventory, receipt, archive and both index digests, and the worker rechecks bounded metadata pins during preparation. The existing publisher auditor requires each prepared OpenSLR cohort to be a direct child of its original archive directory; the scheduler therefore retains independent plan files in a separate output root and writes only deterministic pending-scheduled-CONFIG_SHA256-NNNN child cohorts beneath the acquired source. Cross-schedule validation protects other sources, plans, model configurations and output trees. Restart history checks both locations, re-audits each completed cohort and rejects unaccounted scheduled artifacts. Repeated publisher groups are allowed for OpenSLR, while exact source and PCM exclusions remain workspace-wide; held duration is derived from audited rows. The worker checks storage on both output and source volumes. The preparation remains pending only, uses the existing ordinary worker and does not authorize training.

Use the same acquisition-bound preparation configuration documented for VCTK, but set `"kind": "slr83"` and `"source_id": "slr83-midlands"` (or the exact corresponding ID in the pinned acquisition configuration). That acquisition inventory entry must have kind `slr83-source`. The schedule's output_root must be an existing separate directory outside all acquisition trees. The preparation configuration, speech config, model fingerprint, source terms acknowledgement, acquisition configuration SHA-256 and resource limits remain required.

Use the existing `GOBSHITE_LICENSED_SPEECH_SCHEDULE` for a single schedule, or include the pinned configuration in `GOBSHITE_LICENSED_SPEECH_QUEUE` alongside Common Voice and VCTK. Do not set both variables. The queue accepts an unacquired OpenSLR source without blocking another eligible source. No extra activation switch is necessary.

Plans remain in output_root/batch-NNNN/plan.json; cohorts live in acquisition_root/pending-scheduled-CONFIG_SHA256-NNNN. The deterministic cohort prefix belongs to the exact preparation configuration, not to a speaker identity. Both trees must be preserved with the private reservation status and collection index. Unrelated manual cohorts are not part of the schedule history, although their audited registrations still inform global source and PCM exclusions. Do not rename scheduled cohorts or remove incomplete evidence to force automatic retry. Changing the schedule digest changes its destination prefix and requires deliberate operator inspection of old state. The existing pending inventory accepts each completed cohort as kind slr83 with combined_index pointing at the original acquisition's line_index_all.csv.

The two storage checks reserve 12 GiB plus 32 MiB on the plan volume and 12 GiB plus 64 MiB on the acquisition volume; they are preflight checks, not filesystem quotas. Preparation is serial on the existing model/job worker. Script uniqueness remains per cohort, and the current acquisition/preparation adapter supports only the Midlands female archive. Actual throughput and availability of eligible utterances remain unmeasured.

Six integrated synthetic cases were authored but not executed. Five isolated tests of copied scheduler helpers passed in 0.25 s, using synthetic local manifests, a substituted publisher auditor and disk-space fixtures. Full package and daemon validation remain blocked by direct GitHub checkout DNS failure.


## All eleven regional OpenSLR archive choices

The OpenSLR 83 acquisition and preparation adapters now share a fixed catalogue of the eleven archive filenames listed by the publisher, with broad publisher dialect labels and expected utterance prefixes. An optional archive name in each slr83-source inventory entry selects the exact authorized archive; omitting it preserves the original Midlands female behavior. The acquisition receipt continues to bind locally computed SHA-256 digests, the selected original archive URL, CRC verification and retained licence/index documents, without claiming a publisher checksum. Preparation derives its source archive from the receipt, checks archive/master index agreement and the expected group prefix, and retains the existing distinct-script and whole-utterance selection policy. New non-Midlands plans have a regional policy identifier and explicit archive name; original Midlands plans and older Midlands audits retain their existing formats. The manager and scheduler validate the selected archive against authorization, use source-size-specific storage checks, and support up to sixteen sequential acquisition sources and sixteen preparation schedules. Non-Midlands budgets are two GiB compressed, four GiB expanded, and ten thousand members; Midlands limits are unchanged. Existing pending cohorts remain subject to the shared exact source/PCM collection index and human review. This is configured archive support, not proof of empirical coverage.

The official [SLR83 listing](https://www.openslr.org/83/) reports 17,877 utterances across these archives. The optional `archive` field is a fixed publisher filename, not a URL. For example:

```json
{"id":"slr83-scottish-male","kind":"slr83-source","directory":"/absolute/private/slr83-scottish-male","archive":"scottish_english_male.zip"}
```

The supported catalogue is available through the existing `licensed_acquisition list` command. For a direct acquisition use:

```sh
uv run python -m gobshite.slr83_acquisition /absolute/private/slr83-scottish-male --archive scottish_english_male.zip --acknowledge-source-terms
```

Keep a separate acquisition root and preparation plan-output root per archive. Existing `kind: slr83` preparation schedules select the acquisition source by its pinned source ID; no additional preparation archive argument is needed. Include all desired source IDs in the acquisition schedule and their individual preparation configs in the queue. Both now permit up to sixteen entries. All downloads remain sequential; changing a pinned inventory or queue still requires deliberate inspection of old state while stopped. For larger archives, initial free-space preflight is 12 GiB plus 2 GiB archive allowance plus 32 MiB metadata margin; the actual download rechecks free space. These budgets are deliberately conservative, not measurements.

| Archive | Publisher lines |
|---|---:|
| irish_english_male.zip | 450 |
| midlands_english_female.zip | 246 |
| midlands_english_male.zip | 450 |
| northern_english_female.zip | 750 |
| northern_english_male.zip | 2097 |
| scottish_english_female.zip | 894 |
| scottish_english_male.zip | 1649 |
| southern_english_female.zip | 4161 |
| southern_english_male.zip | 4331 |
| welsh_english_female.zip | 1199 |
| welsh_english_male.zip | 1650 |

The original paper's figure and table provide examples of the three-letter prefix format; not every expected prefix has been verified against original archive bytes. The adapter fails closed if archive names, expected prefixes, index coverage, native WAV layout or metadata differ. It must be qualified against each actual archive before claiming working empirical coverage. The publisher's broad dialect labels are not individual accent confirmations. The original archives were not retrieved in this development environment, and the full test suite was not run due to checkout DNS failure. Existing synthetic corpus fixture tests are parameterized across all eleven archives, and additional tests cover archive authorization and storage preflight. No live download, native inference or deployment occurred.


## LibriVox regional source discovery and acquisition

The LibriVox regional source adapter introduces a fixed seed catalogue of ten publisher-linked chapter recordings from the two Celebration of Dialects and Accents projects. The publisher chapter labels provide unconfirmed leads for Irish English, Received Pronunciation, South-East London, Black Country, Southern English, Northern Ireland, Lancashire, Mid-Atlantic British (mixed) and Mid-England speech. Metadata-only discovery queries the two exact Internet Archive item identifiers using the documented metadata API, accepts only publisher-linked MP3s explicitly marked original with bounded size and MD5/SHA-1 fields, and excludes derivatives and unlisted files. Acquisition requires explicit local-rights acknowledgement, retains the exact metadata snapshots and discovery plan, downloads sequentially with a restricted HTTPS object-specific redirect policy, verifies both archive-published digests, and computes a local SHA-256. The manager introduces a separate librivox-source provisioning kind, preserving the existing librivox pending-cohort audit format; the dedicated acquisition worker applies its bounded storage preflight and existing persistent reservation and cancellation policy. No excerpt selection, acoustic screening, confirmed accent, corpus admission or training authorization follows from the acquisition receipt.

The two publisher catalogues list a total of 55 readings. Ten publisher-labelled chapters are selected as UK/Ireland-related or mixed British leads, not verified accent samples. The public-domain basis is the publisher's US public-domain policy; it explicitly asks non-US users to check the copyright status in their own jurisdiction. No new legal conclusion or rights grant is inferred by this tool.

```sh
uv run python -m gobshite.librivox_acquisition discover
uv run python -m gobshite.librivox_acquisition acquire /absolute/private/librivox-regional --acknowledge-source-terms
uv run python -m gobshite.librivox_acquisition verify /absolute/private/librivox-regional
```

Discovery requests metadata only, with no audio transfer. It may return fewer than ten verified-original leads if a linked file is absent or marked derivative. An explicitly original file with incomplete checksum evidence is rejected. The two metadata snapshots have a 2 MiB cap each; originals are capped at 16 MiB each and 128 MiB total. The initial free-space reserve is 12 GiB plus 128 MiB and 4 MiB for metadata. Each completed transfer is checked against its published MD5/SHA-1 and locally hashed using SHA-256 before publication. These are integrity records, not publisher signatures. Interrupted transfers are preserved for inspection, not automatically resumed. Restricted redirect paths are intentional; actual redirect compatibility must be verified before claiming operational support.

Alternatively include a source entry in the existing manager inventory:

```json
{"id":"librivox-regional","kind":"librivox-source","directory":"/absolute/private/librivox-regional"}
```

The existing acquire, status and verify operations and the explicitly authorized acquisition schedule accept this source. Status checks metadata receipts and file sizes without rehashing all originals; verify rehashes them. Keep source provisioning separate from the legacy librivox pending-cohort auditor. Plan and prepare are supported by the bounded excerpt adapter described below. No YouTube extraction or automatic training. The metadata API documentation and exact publisher catalogue links were inspected, but the two actual metadata responses and MP3 bytes were unavailable to the browsing tool. Eight synthetic regression cases were authored but not executed because direct GitHub checkout failed DNS. No host downloads, inference or deployment performed.


## LibriVox pending excerpt preparation

The LibriVox source provisioning adapter now supports bounded offline excerpt preparation. Planning selects distinct verified original chapters, preferring different publisher dialect leads, and excludes historical source hashes. The original chapter is preserved with the exact acquisition receipt, discovery manifest and metadata snapshots in a self-contained cohort. The preparer decodes at most the first 64 seconds to a 16 kHz mono PCM analysis prefix, tests complete eight-second windows beginning at 8, 24, 40 and 56 seconds when available, and uses an explicit zero-offset fallback only when a shorter chapter has at least eight seconds but no full preferred window. The pinned StemLab speech gate scores each candidate; selection ranks passing windows before non-passing windows, then by clean fraction and earliest start. One excerpt per original chapter is retained, marked pending when passing and held-acoustic otherwise. The audit checks original-file hashes, metadata and plan bindings, prefix identity, candidate sample slices and score receipts, deterministic ranking, selected PCM and timestamps. Offsets refer to the decoded chapter analysis clock, not independently established native MP3 sample timing. The audit does not independently re-decode the prefix or rerun inference. Publisher labels and acoustic scores do not confirm accent, speaker identity, transcript alignment or corpus eligibility. Registration uses the shared historical source/PCM index and preserves the legacy LibriVox cohort audit contract.

After acquiring the source, use a separate private plan and cohort directory outside the source tree:

```sh
uv run python -m gobshite.librivox_speech_pending plan /absolute/private/librivox-regional /absolute/private/librivox-plan.json --count 8
uv run python -m gobshite.librivox_speech_pending prepare /absolute/private/librivox-regional /absolute/private/librivox-plan.json /absolute/private/librivox-pending --speech-config /absolute/private/speech.json --model-fingerprint EXACT_GATE_SHA256 --acknowledge-source-terms
uv run python -m gobshite.librivox_speech_pending audit /absolute/private/librivox-pending --model-fingerprint EXACT_GATE_SHA256
```

The manager's plan and prepare commands also dispatch this adapter for kind librivox-source. Choose a count of 1–10 not exceeding the verified distinct available chapters; the planner rejects an insufficient source pool. Use the same workspace index for planning and preparation. The cohort retains one selected excerpt per original chapter, all tested candidate receipts, a bounded decoded prefix, the original MP3 and publisher metadata copies. Native synthesis audio and transcripts are not created. Unreviewed material remains pending or held; screening cannot prove absence of every undesirable sound. Chapters shorter than eight seconds fail preparation. Disk preflight includes the retained originals and decoded prefixes plus a metadata margin and 12 GiB reserve; each chapter also conservatively rechecks that budget. The copied source evidence allows audit after moving the original acquisition root, subject to preserving the cohort. Unattended daemon excerpt preparation is supported as described below.

Five isolated tests of copied window, WAV and ranking helper excerpts passed in 2.32 s, including a real FFmpeg synthetic MP3 encode/decode and exact eight-second slice. Native gate receipt validation was substituted in these isolated checks. Five repository regression cases were authored, including full synthetic acquisition, preparation, audit, index registration and manager dispatch, but not executed because direct GitHub checkout failed DNS. No live publisher download, native StemLab inference or deployment performed.


## Unattended LibriVox excerpt preparation

Use the existing acquisition-bound preparation configuration with `"kind": "librivox"` and the exact source_id of an authorized `librivox-source` in the pinned acquisition schedule. The preparation configuration fields, pinned native speech model, explicit local-rights acknowledgement, interval, batch_limit, max_batches and timeout remain unchanged. Keep an empty private output root outside every acquisition tree and other protected input trees. Use the single preparation schedule or add its pinned config to the existing multi-source queue; no additional activation switch is required.

The worker waits for a completed publisher receipt and pins the discovery manifest and both original metadata snapshots. Plans live at output_root/batch-NNNN/plan.json, and the portable audited excerpt cohort at batch-NNNN/cohort; its source-plan.json must match the reserved plan. Historic batches are re-audited against the original source receipt before another launch. The conservative disk preflight includes retained MP3 copies, 64-second prefixes and selected eight-second PCM windows, metadata margins and the 12 GiB reserve; it also accommodates the preparer's per-chapter full-budget checks.

Only one eight-second excerpt per verified original chapter may be registered by the shared historical collection index, including acoustic-held results. With the ten seed leads, choose modest batch limits and batch counts according to the verified original-file pool and historical exclusions. If insufficient distinct originals remain for a full configured batch, preparation blocks instead of repeating chapters or silently changing counts. Review and corpus admission remain separate.

Seven synthetic regression cases authored, including a two-batch fixture using actual publisher receipt validation, excerpt audit and historical index with synthetic decode and gate. They have not been executed; direct checkout failed DNS. CI on the merged predecessor (run 53144180179) passed tiny-models but the six main platform test jobs stopped at the paper integrity check. This increment corrects the duplicate evidence ID and six legacy citation groups without discarding evidence; full CI remains to be confirmed.


## Additional LibriVox narrator discovery

The [voluntary accent register](https://wiki.librivox.org/index.php/Accents_Table) identifies reader catalogue pages and self-described accents. Eight verified catalogue links form the initial metadata-only discovery seed. The labels remain provisional; character performance, regional residence and catalogue attribution do not establish the accent of a specific clip.

```sh
uv run python -m gobshite.librivox_reader_discovery /absolute/private/lv-page-0000.json --offset 0 --limit 50
```

To inspect a previously retained official API response without network:

```sh
uv run python -m gobshite.librivox_reader_discovery /absolute/private/lv-page-0000.json --snapshot /absolute/private/api-response.json --offset 0 --limit 50
```

Use a fresh private output file per page. The command fetches at most one page, capped at 50 projects, 10,000 sections and 8 MiB of response data; no automatic bulk scan, redirects or audio download. If the report gives next_offset, the operator can request the next page, observing publisher rate limits and spacing requests. The requested page and SHA-256 are recorded, but local snapshot pagination parameters are operator-supplied and not independently authenticated. The API's listen URL may be a derivative and is not used to authorize original-file acquisition. A further provenance-validation step against Archive.org metadata and explicit source terms acknowledgement will be needed before the new leads can enter acquisition or review. Existing fixed-seed source receipts and automated preparation remain unchanged.

Five synthetic regressions authored; no actual API page retrieved and no new tests executed locally. Post-PR-206 Ubuntu CI confirmed 1,820 passed and 40 skipped on each Python version, with zero paper errors; other platform jobs had not completed at the time of inspection.


## Pinned acquisition of additional LibriVox narrator chapters

An additional LibriVox acquisition adapter now converts bounded narrator catalogue leads into an explicitly pinned original-file plan. It prioritizes distinct reader catalogue IDs within each bounded page, checks at most ten chapter leads and retains the exact private catalogue and Archive.org metadata snapshots. Only exact catalogue filenames marked original with bounded size and published MD5/SHA-1 evidence are eligible; missing and derivative files, duplicate digest pairs and out-of-budget files are omitted with counts. The acquisition command requires the exact plan digest and applicable local-rights acknowledgement, downloads only its authorized objects through the existing restricted HTTPS transport, verifies original bytes against published digests, computes SHA-256 and retains a separate acquisition receipt. A completed acquisition can be checked offline against the retained plan and source metadata; interrupted evidence is not automatically replayed. Metadata agreement and integrity checks do not independently establish voice identity, accent, copyright status or audio suitability. This adapter is separate from the fixed-seed scheduler and pending-preparation contract, which are unchanged.

```sh
uv run python -m gobshite.librivox_reader_acquisition plan /absolute/private/reader-source --offset 0 --limit 50 --count 10
uv run python -m gobshite.librivox_reader_acquisition acquire /absolute/private/reader-source --plan-sha256 EXACT_PLAN_SHA256 --acknowledge-source-terms
uv run python -m gobshite.librivox_reader_acquisition verify /absolute/private/reader-source --plan-sha256 EXACT_PLAN_SHA256
```

The first command fetches metadata only; alternatively supply `--snapshot /absolute/private/catalogue.json` for a retained catalogue response (Archive.org metadata checks still use network). Keep the fresh directory private: the original API snapshots may contain unrelated public catalogue text. The plan retains at most ten selected leads, up to ten 2 MiB archive metadata snapshots and one 8 MiB catalogue snapshot. The original-file allowance is 16 MiB per chapter and 128 MiB total, plus the 12 GiB disk reserve. The plan reports its exact digest and verified original-file lead count; inspect it before consenting to acquisition. Published checksum pairs are early duplicate signals rather than a replacement for the shared PCM index. Explicit verification rehashes all acquired original bytes. If a transfer fails, preserve its partial state and deliberately plan a fresh destination instead of deleting evidence or silently replaying.

The new receipt is now accepted by the unified acquisition manager; scheduled excerpt preparation is supported as described below. This is the next integration step, not an additional optional runtime. No actual narrator archive metadata or audio was downloaded during development. Five synthetic regression cases were authored, not executed locally.

Predecessor CI run 53145796233 passed on both Linux and both macOS Python versions, and the tiny-models job passed. Both Windows versions reported twelve failures: eleven CSV mutation fixtures introduced newline conversion and one VCTK malicious-name fixture was normalized by the platform ZIP writer. This increment preserves exact fixture bytes and rejects ZIP names modified during normalization in both acquisition adapters. The corrected branch has not yet been qualified by CI.


## Scheduled expanded LibriVox narrator acquisition

The unified acquisition inventory now supports a dedicated librivox-reader-source entry carrying the exact SHA-256 of a previously verified catalogue acquisition plan. Inventory loading and local status replay the retained metadata evidence and reject any changed plan digest. A source containing only its expected catalogue, metadata and plan files is ready for provisioning; a source with no eligible originals or uncertain partial files is not scheduled. The dedicated acquisition worker applies the planned byte allowance and existing disk reserve, revalidates reader-plan evidence alongside configuration and inventory pins, and records the completed receipt using its ordinary reservation and restart contract. Explicit local-rights acknowledgement remains required. No new discovery authorization, automatic excerpt preparation or training admission follows from this integration; the fixed-seed LibriVox source and historical cohort formats are unchanged.

After creating and inspecting a reader acquisition plan, add a source to the existing authorized inventory:

```json
{"id":"librivox-readers-0001","kind":"librivox-reader-source","directory":"/absolute/private/reader-source","plan_sha256":"EXACT_PLAN_SHA256"}
```

The directory must already contain its retained metadata and plan. Use the existing manager status, acquire and verify commands, or include its ID in the existing acquisition schedule. Keep the plan and all source files outside the ordinary daemon workspace. There is no new daemon activation switch. The existing schedule acknowledgement and inventory digest cover the exact selected plan; changing the plan or its metadata invalidates authorization. An empty eligible pool or incomplete transfer requires operator inspection. Storage preflight is the planned original-file byte count plus 12 GiB reserve and 2 MiB receipt margin. Preparation for the new source kind is dispatched using a distinct reader-excerpt plan schema, as described below.

Five synthetic integration cases authored; no post-change CI, live transfer or native inference observed. Predecessor PR #208 CI at inspection had passed both Linux jobs, both Windows jobs and tiny-models; macOS remained incomplete. The follow-up branch is based on PR #208 because its merge was not yet reflected in GitHub at branch creation.


## Expanded LibriVox narrator excerpt preparation

Expanded LibriVox reader acquisitions now share the existing bounded StemLab excerpt preparation algorithm. The reader receipt separates metadata validation from checking every original, enabling a portable cohort containing the selected original chapters, the exact acquisition plan and receipt, catalogue snapshot and bounded archive metadata snapshots. The new reader-excerpt plan schema binds the original plan digest and retains chapter-level catalogue attribution and provisional accent labels. Selection prefers distinct reader catalogue IDs, with historical original SHA-256 exclusions and the same eight-second window ranking, held-acoustic accounting and PCM collision checks used for fixed-seed chapters. The unified manager dispatches plan and prepare; the ordinary daemon worker and multi-source queue accept acquisition-bound librivox-reader schedules, wait for completed receipts, pin the catalogue and all archive snapshots, and account for their larger retention budget. The existing portable LibriVox auditor and collection index retain their existing cohort kind. Reader IDs represent catalogue attribution rather than verified voices; no automatic accent confirmation, corpus admission or training authorization is introduced.

Use the same manager plan and prepare commands as for fixed-seed LibriVox, selecting the acquired `librivox-reader-source` inventory ID. For unattended preparation, use the existing acquisition-bound preparation configuration with `"kind": "librivox-reader"` and the corresponding source ID; add that pinned configuration to the existing preparation queue or single schedule. A source must have completed its acquisition reservation before a preparation job is launched. No extra activation switch is introduced. Keep plans and output trees outside source and model trees.

The prepared cohort retains the source acquisition's plan.json, catalogue.json, acquisition.json and archive snapshots alongside its own source-plan.json and selected chapter originals. Non-selected chapter originals need not be copied into that cohort; independent audit checks selected bytes and replays all retained metadata evidence. The scheduler separately checks the live source receipt and metadata pins. The preparation budget includes the maximum bounded catalogue/metadata copies and existing per-chapter storage requirements. The existing one-excerpt-per-original rule remains workspace-wide; catalogue reader attribution is not a verified speaker identity, and repeated readers across different batches are permitted.

Two additional synthetic integration cases cover queue handoff, changed metadata, actual receipt validation and collection registration with substituted decoder and acoustic gate, and portable cohort audit. Not executed locally or post-change CI-qualified. Predecessor #209 CI passed both Linux jobs, macOS 3.12 and tiny-models at inspection, with the other platform jobs still running. #209 merged into #208's branch, which had not yet reached main at branch creation. No live audio, native inference or deployment performed.


## Bounded multi-page narrator discovery

The existing discovery CLI can scan successive catalogue pages in one metadata-only run:

```sh
uv run python -m gobshite.librivox_reader_discovery /absolute/private/reader-scan --offset 0 --limit 50 --scan-pages 16
```

The fresh private directory retains exact response bytes in offset-named files and a final scan.json manifest containing per-page digests, counts by reader lead, total coverage and the next advisory offset. The explicit scan is bounded to 1–16 pages, 50 projects and 10,000 sections per page and 8 MiB per response (128 MiB maximum raw retention). Progress goes to stderr and stdout contains only counts and continuation status. A short page or unavailable continuation ends the scan; visible project or selected-section overlap fails closed, preserving earlier pages without a completed manifest. Offset scans are not exhaustive or consistent snapshots of a moving catalogue. Do not treat distinct reader IDs as independently confirmed voices.

Choose a page with leads and pass its retained file, offset and limit to the existing reader acquisition plan command, for example:

```sh
uv run python -m gobshite.librivox_reader_acquisition plan /absolute/private/reader-source --snapshot /absolute/private/reader-scan/catalogue-0000050.json --offset 50 --limit 50
```

Check the snapshot digest against the private manifest first. Continue a page-budget-limited scan in a new directory using the reported offset; no automatic transfer or plan authorization follows. Existing single-page and offline discovery behavior is unchanged. Four synthetic cases authored; live response and new CI not verified during development.


## Offline cross-page narrator diversity prioritisation

After a completed metadata scan, use the exact scan.json byte digest:

```sh
uv run python -m gobshite.librivox_reader_priority /absolute/private/reader-scan /absolute/private/page-priority.json --scan-sha256 EXACT_SCAN_SHA256 --count 10
```

The command replays every retained page against the pinned completed manifest, including offsets, limits, counts, response hashes and visible overlap. It uses the actual existing acquisition candidate selector (including filename exclusions and the chosen 1–10 candidate limit), not the unfiltered discovery counts. The greedy order maximises newly represented reader IDs, then favours rarer new IDs using inverse page frequency, then minimises additional same-reader candidate pairs, breaking ties by ascending offset. Empty candidate pages are omitted. The private report supplies the exact snapshot, offset, limit and digest for each proposed single-page plan; use the same count in the existing plan command. Stdout reports aggregate counts only. This is an advisory metadata-only ordering across one scan, not an approved regional deficit estimate, verified voice identity, guarantee of final archive availability, or automatic acquisition authorization. It does not rewrite existing acquisition contracts or account for other scans. Four synthetic regression cases authored; live yield and new CI unverified.


## History and approved-duration feedback for narrator prioritisation

The page-priority command now automatically reuses the existing daemon coverage snapshot when configured, with its existing freshness, qualification and collection-plan validation. Use the usual workspace or `--workspace`. Only explicitly mapped single-region provisional leads (South West, Yorkshire and Wales) receive the existing 1–4 regional weights; mixed and broad labels remain unassigned. The primary ordering remains newly represented reader IDs; the next tie-break is the sum of regional weight bonuses for distinct candidate IDs in a page. Rarity, same-reader concentration and offset follow. Missing or invalid coverage gives neutral weights. Proposed or acquired chapters never reduce approved duration shortfalls.

For historical concentration, pass `--history /absolute/private/reader-history.json --history-sha256 EXACT_HISTORY_FILE_SHA256` together. The private manifest format is:

```json
{"schema":"gobshite.librivox-reader-history.v1","training_authorized":false,"sources":[{"directory":"/absolute/private/reader-source","plan_sha256":"EXACT_PLAN_SHA256","receipt_sha256":"EXACT_ACQUISITION_RECEIPT_SHA256"}]}
```

The list is bounded to 32 canonical distinct source directories. The adapter replays each retained reader plan and acquisition receipt, checks the pinned receipt bytes, and counts distinct recorded chapter SHA-256 values by catalogue reader ID. Conflicting attribution fails closed. It does not reopen original audio, certify identity, alter the privacy-preserving collection index or discover sources automatically. A history entry is acquisition evidence, not a live corpus audit; only explicitly listed receipts affect ordering. The v2 private ranking separates historical counts from proposed counts and records coverage status/digest and regional weights. Existing acquisition and scan formats are unchanged. Three additional synthetic tests authored; new CI and actual collection gains unverified.


## Managed narrator history and page ranking

For a completed retained scan and existing licensed acquisition inventory, use:

```sh
uv run python -m gobshite.licensed_acquisition rank-reader-pages /absolute/private/inventory.json /absolute/private/reader-scan /absolute/private/priority.json --inventory-sha256 EXACT_INVENTORY_SHA256 --scan-sha256 EXACT_SCAN_SHA256
```

This is a local advisory operation, not an acquisition job. It uses only registered reader-source entries in the exact pinned inventory. Completed receipts contribute historical counts automatically after existing plan, receipt and original-file size validation. Original audio is not opened or rehashed. Ready or empty sources without receipts are counted separately; uncertain partial sources or invalid evidence block ranking. Non-reader entries do not contribute narrator counts. Receipt pins and the inventory are checked again before writing a fresh private ranking. The report includes the private history source bindings, their canonical digest and the exact inventory digest; stdout contains counts only. Use the optional existing count and workspace arguments to control candidate budget and approved-coverage context. Manual history manifests remain supported by the standalone priority CLI; no change to inventory, source, scheduler, training permissions or acquisition plans is required. This does not discover unregistered sources or establish global corpus completeness. Two synthetic integration cases authored; new CI and actual collection gains unverified.


## Generate acquisition plans from managed catalogue ranking

Use an existing completed scan and pinned inventory to generate up to four new metadata-only plans:

```sh
uv run python -m gobshite.licensed_acquisition plan-reader-pages /absolute/private/inventory.json /absolute/private/reader-scan /absolute/private/new-plans --inventory-sha256 EXACT_INVENTORY_SHA256 --scan-sha256 EXACT_SCAN_SHA256 --max-pages 4 --count 10
```

The fresh private output directory contains the current managed ranking and ordinary reader plan directories in ranked order. Already registered catalogue response digests are skipped, including unprovisioned plans. The existing original-file verification adapter requests only its bounded archive metadata; it never transfers audio during planning. The page-attempt budget is 1–4, with 1–10 candidate leads each, an aggregate metadata storage preflight and sufficient free inventory slots. Empty verified plans retain their evidence but do not become source proposals. Failures preserve partial evidence without a completed batch.json; choose a fresh directory after inspection. The final private batch manifest binds the inventory, scan, ranking and all generated plan digests; it contains proposed source entries for explicit operator review and registration. No existing inventory, schedule, grants, or audio are changed. The command does not claim cross-page original-file deduplication beyond skipping identical registered catalogue responses; later receipt and collection-index checks still apply. Three synthetic integration cases authored, not executed locally.


## Register generated reader plans and prepare a fresh acquisition schedule

Use the reviewed batch digest and its exact original inventory:

```sh
uv run python -m gobshite.licensed_acquisition register-reader-plans /absolute/private/inventory.json /absolute/private/new-plans /absolute/private/registration --inventory-sha256 EXACT_INVENTORY_SHA256 --batch-sha256 EXACT_BATCH_SHA256
```

This local operation reconstructs the ranked page sequence, verifies each generated plan and its summary, excludes already registered snapshots, checks that proposed sources remain unprovisioned, and validates the combined inventory before creating a new private output directory. The old inventory is unchanged. The output inventory.json preserves the original entries and adds only nonempty verified proposals. A final registration.json binds the batch and new inventory digests. Incomplete output without the registration manifest must be inspected rather than reused automatically.

To also generate a standard acquisition-schedule.json for only the newly registered sources, supply `--schedule-state /absolute/workspace/.gobshite --acknowledge-source-terms` (optionally set interval and timeout). The existing schedule validator is reused and the state must not contain a prior acquisition reservation or terminal status. This generates authorization configuration but does not activate it, modify environment variables, or write daemon state. Existing schedules require explicit operator handoff; never remove historical status or reuse an uncertain reservation to bypass the check. The operator may inspect and activate the new configuration through the existing daemon mechanism on a fresh eligible state. No audio transfer, training or automatic rights grant occurs. Three synthetic integration cases authored, not executed locally.


## Succession of completed acquisition schedules

Registration can now prepare a successor schedule against an existing **complete** predecessor using the same `--schedule-state` and explicit source terms acknowledgement, plus `--previous-schedule /absolute/old/acquisition-schedule.json --previous-sha256 OLD_CONFIG_SHA256 --previous-status-sha256 OLD_STATUS_SHA256`. The predecessor inventory must match the original registration inventory. Preparation does not change daemon state.

After reviewing both configurations and stopping the daemon, execute the local handoff:

```sh
uv run python -m gobshite.licensed_acquisition succeed-acquisition-schedule /absolute/workspace/.gobshite /absolute/old/acquisition-schedule.json /absolute/new/acquisition-schedule.json --previous-sha256 OLD_CONFIG_SHA256 --previous-status-sha256 OLD_STATUS_SHA256 --successor-sha256 NEW_CONFIG_SHA256
```

The daemon lease and acquisition-worker lease must both be available. The predecessor must be complete, with its receipt pins still valid. The successor must preserve every prior inventory entry and may not reschedule completed source IDs. The exact old status bytes are retained at `licensed-acquisition-completed-<old-config-sha256>.json` before atomic active-status replacement. A failure between archiving and replacement is retryable only with the same exact archived bytes and predecessor pins. Existing preparation jobs read the completed archive for their original configuration; archived configurations cannot run acquisition again. Waiting, running, blocked or changed predecessor evidence cannot be rotated. This does not start a daemon or update its environment: explicitly select the reviewed successor configuration on restart using the existing environment setting. Retain old configurations, inventories, plans and receipts for historical preparation. Three synthetic integration cases authored; no actual migration or daemon restart performed.


## Queue live acquisition schedule succession

A running acquisition-enabled daemon can accept an explicitly reviewed successor without restarting:

```sh
uv run python -m gobshite.licensed_acquisition queue-acquisition-successor /absolute/workspace/.gobshite /absolute/old/acquisition-schedule.json /absolute/new/acquisition-schedule.json --previous-sha256 OLD_CONFIG_SHA256 --previous-status-sha256 OLD_STATUS_SHA256 --successor-sha256 NEW_CONFIG_SHA256
```

This command requires a complete predecessor and validates the acknowledged successor. It publishes one exclusive private request per predecessor digest, without modifying active state. The daemon acquisition worker processes it on its next eligible tick, under its worker lease, through the same archive-before-replacement handoff. It switches configuration in memory and continues on the next tick. If interrupted after archiving but before replacement, the matching request permits safe retry; if interrupted after replacement, a restart from the original environment configuration follows only exact queued links with validated complete archived statuses to locate the active configuration. The traversal is bounded to 32 links. Retain the immutable requests and original configurations, inventories and receipts. Changed requests or evidence fail closed; no request is overwritten or implicitly authorized. Offline succession remains supported and requires the usual explicit environment change if no queued link exists. This feature does not enable a disabled acquisition worker, automatically create new authorization, or migrate blocked/running state. Three synthetic integration cases authored, not executed locally.


## Recurring metadata-only LibriVox discovery

An acquisition-enabled daemon can automatically prepare reviewable catalogue batches when its active acquisition schedule is complete and no successor is queued. Set `GOBSHITE_LIBRIVOX_DISCOVERY_SCHEDULE` to a canonical local configuration outside the workspace, for example:

```json
{"schema":"gobshite.librivox-discovery-schedule.v1","output_root":"/absolute/private/discovery-output","acknowledge_metadata_requests":true,"start_offset":0,"page_limit":50,"scan_pages":4,"plan_pages":2,"candidate_count":10,"max_runs":16,"interval_seconds":3600,"timeout_seconds":3600}
```

The output root must already exist and remain separate from the ordinary workspace and configuration. The worker persists its bounded attempt count and catalogue continuation offset in private state, reserves each attempt before requesting metadata, and uses an interruptible child with a deadline and the acquisition worker lease. Each attempt retains a separate scan, ranked plan batch and result. It stops at catalogue exhaustion or the configured run limit, and waits at least the configured interval between empty-result attempts. A nonempty proposal batch waits for explicit review, registration, authorization and completion of a successor containing all those proposed sources before another scan is allowed. Use the existing registration and live successor commands on the retained plans directory, using its batch digest and the predecessor inventory/status pins. The current status reports the batch digest and attempt number; the run directory is named discovery-<first-16-config-digest>-<three-digit-attempt>. A failed or interrupted reservation blocks automatic replay; preserve partial evidence for operator inspection. This is metadata-only: no automatic audio authorization, registration, source download, training or daemon startup. Bounds are 16 scan pages, four attempted plan pages, ten candidates per page and 16 attempts; the existing 32-entry inventory cap also applies. Three synthetic cases authored, not executed locally.

### Retained-page backlog

The discovery status now retains the originating scan attempt, exact scan digest and remaining eligible page digests whenever the planning budget leaves pages unattempted. The next eligible attempt replays the original scan and re-ranks only the remaining pages against current acquisition history and coverage, without another catalogue request. The original scan directory remains in its initial attempt; subsequent plan directories record the same scan pin. Already registered pages are skipped, and pages attempted with empty original-file plans are consumed rather than retried indefinitely. The parent and child replay the scan and verify the attempted ranked prefix before updating the backlog. A nonempty proposal still requires explicit registration, authorization and completed acquisition before resuming. Catalogue exhaustion waits for the retained backlog to drain. The existing attempt cap counts backlog planning attempts too; reaching it can leave a retained backlog, visible in status. Old v1 statuses without backlog retain their current cursor and do not reconstruct historically skipped pages. Preserve earlier scans for manual review. Three synthetic integration tests authored, not executed locally.


### Cross-page and cross-scan original-file exclusions

Managed ranked planning now emits replayable v2 reader plans containing a sorted, bounded list of hashed publisher integrity tuples (MD5, SHA-1, byte size) from all registered reader plans and earlier accepted originals in the same batch. A candidate with a matching tuple is omitted before audio transfer, even when its catalogue snapshot or file name differs. Empty duplicate-only plans remain evidence and produce no registration proposal. Registration reconstructs the exact exclusions from the prior inventory and generated sequence, rejecting changed exclusion history or repeated original keys. Existing v1 plans remain readable; older proposed batches with duplicate originals now fail registration instead of authorizing redundant transfers. This is publisher-metadata duplicate screening for managed reader sources, including not-yet-provisioned plans, not actual-byte or acoustic deduplication, and does not cover other publisher adapters or unregistered sources. It intentionally does not backfill candidates excluded within the existing bounded candidate budget. Existing acquisition receipt and pending-cohort contracts remain unchanged. Three synthetic integration cases authored, not executed locally.


### Bounded replacement of rejected original candidates

Managed ranked planning now uses v3 reader acquisition plans. A requested count of 1–10 is an accepted-original target, with a deterministic round-robin reserve of at most twice that count (maximum 20 candidate checks). Duplicate, derivative, missing and out-of-budget candidates can be replaced by subsequent leads. Archive metadata is fetched lazily, once per visited item, and inspection stops on reaching the target or exhausting the candidate reserve. The plan records the candidate budget, actual checks, omission counts, exclusions and exact visited metadata digests; offline replay reconstructs the result without network access. The metadata disk preflight reserves for up to 20 snapshots per page. Registration revalidates the exclusion history for v2 and v3 plans; legacy v1/v2 standalone replay remains unchanged. Invalid integrity evidence still fails closed rather than silently substituting a lead. Catalogue ranking itself remains a provisional estimate based on its original candidate set, and case-insensitive filename collisions are filtered during pool construction. The reserve is not a guarantee of ten usable recordings. Three synthetic unit cases authored, not executed locally.


### Historical metadata acceptance feedback

Managed ranking automatically replays all registered reader plans, including not-yet-provisioned plans, to derive per-reader checked/accepted catalogue-lead counts. Only actually checked candidates contribute; unused reserve leads do not. Repeated observations of the same reader, archive item and filename are counted once, with acceptance winning over context-dependent rejection. Plan and catalogue digests are validated and private ranking records retain the exact source bindings, counts and smoothed estimates. The Beta(2,2) smoothing prior gives unseen narrators a neutral 1/2 rate. Candidate-weighted average acceptance is a late tie-break after marginal narrator diversity, approved regional shortfall, scarcity and repetition penalties, before catalogue offset. This measures metadata-plan acceptance, not audio quality, independent speaker identity, calibrated probability of useful training data or actual download success. The registered inventory is the observation scope: unregistered empty plans and discarded proposals do not yet contribute, and the resulting selection bias is explicitly acknowledged. Three synthetic tests authored, not executed locally.


### Completed discovery feedback ledger

Recurring discovery now commits an ordered, bounded ledger of completed attempt numbers and exact batch digests to its persistent status. Subsequent ranking derives additional replay-validated metadata planning observations from those batches, including empty and rejected-only plans, and deduplicates registered and discovery evidence by canonical plan directory and candidate locator. No unrestricted directory scanning or partial attempt admission occurs. Historical batch and plan digest changes block further planning; older status without a ledger does not reconstruct previously unpinned history. The cap is 16 completed attempts with at most four plans each, plus the 32 managed registered plans. Restored retained-scan helpers and status fields ensure the backlog worker can actually advance. These observations still measure metadata acceptance, not acoustic quality or training yield. Three integration cases authored, not executed locally.


### Audited reader acoustic feedback

Managed `rank-reader-pages` and `plan-reader-pages` accept paired `--acoustic-history /absolute/private/acoustic-history.json --acoustic-history-sha256 EXACT_SHA256` arguments. Use an exact, private manifest:

```json
{"schema":"gobshite.librivox-acoustic-history.v1","fingerprint":"EXACT_MODEL_SHA256","training_authorized":false,"cohorts":[{"directory":"/absolute/private/reader-cohort","source_plan_sha256":"EXACT_SOURCE_PLAN_SHA256","results_sha256":"EXACT_RESULTS_SHA256"}]}
```

At most 32 reader-attributed excerpt cohorts are admitted. The existing portable publisher audit verifies original bytes, selected PCM and native score evidence; one model fingerprint is required across cohorts. The reader ID is joined through the pinned source plan and chapter SHA-256; repeated consistent chapter observations count once and conflicting observations fail closed. Smoothed gate acceptance (Beta(2,2)) is a late ranking tie-break after diversity, coverage, scarcity and repetition, ahead of metadata acceptance. Without an explicit manifest the acoustic estimate is neutral. No new model inference, human approval, identity/accent confirmation or training admission occurs. Daemon discovery does not yet automatically assemble or refresh this manifest. Separate acoustic passage from metadata acceptance; neither is a calibrated prediction of training utility. Only the retained screened prefix contributes and exact-source deduplication is not near-duplicate screening.


### Automatic scheduled acoustic feedback

Recurring discovery now derives its acoustic history automatically from the already configured `GOBSHITE_LICENSED_SPEECH_SCHEDULE` or `GOBSHITE_LICENSED_SPEECH_QUEUE`. Only reader-attributed schedules in a committed terminal complete state contribute; running, waiting, blocked and absent schedules are not treated as negative observations. The worker verifies preparation configuration, acquisition binding, reservation, completed batch pins and matching reserved and portable cohort manifests. It selects the model fingerprint of the most recently completed schedule (configuration digest breaks timestamp ties), then retains up to 32 cohorts of that fingerprint, newest schedule and batch first. Other fingerprints are not pooled. The fresh private discovery attempt retains its `acoustic-history.json`, and ranking uses the existing portable publisher audit and pins the manifest digest. The parent checks the snapshot and ranking binding before advancing discovery. No configured completed reader cohorts means neutral acoustic feedback. A malformed or changed committed receipt fails closed. No new model inference or training authorization is created; this is feedback from previously screened excerpts, not human review or confirmed accent. Older schedules removed from the configured queue are outside automatic discovery scope.


### Human usefulness feedback for licensed excerpts

A private operator-reviewed manifest may provide explicit usefulness judgments for audited reader excerpts. The manifest is separate from native synthesis corpus review and grants no rights or training eligibility. Use paired `--review-history /absolute/private/review.json --review-history-sha256 EXACT_SHA256` arguments with managed rank/plan commands, or set `GOBSHITE_LIBRIVOX_REVIEW_HISTORY` and `GOBSHITE_LIBRIVOX_REVIEW_HISTORY_SHA256` in the discovery daemon environment. The recurring worker retains an exact snapshot and binds its digest to the ranking and result.

```json
{"schema":"gobshite.librivox-human-review-feedback.v1","fingerprint":"EXACT_MODEL_SHA256","training_authorized":false,"cohorts":[{"directory":"/absolute/private/cohort","source_plan_sha256":"EXACT_PLAN_SHA256","results_sha256":"EXACT_RESULTS_SHA256","decisions":[{"id":"OPAQUE_EXCERPT_ID","pcm_sha256":"EXACT_PCM_SHA256","decision":"useful","evidence_sha256":"PRIVATE_REVIEW_EVIDENCE_SHA256"}]}]}
```

Use only actual human judgments; the evidence digest is an operator attestation, not independently verified review evidence. Each listed decision must bind the exact audited passing excerpt. The supported decisions are useful and not-useful; absent decisions and acoustic holds are not counted as human rejections. Consistent repeated chapter judgments are counted once; conflicts fail closed. Up to 32 cohorts under one model fingerprint are accepted. Beta(2,2) smoothed usefulness breaks ties after diversity, regional shortfall, rarity and repetition, ahead of acoustic and metadata acceptance. If the selected acoustic fingerprint differs, human feedback is retained in the report but not used for ordering. This measures provisional human-perceived usefulness conditional on acoustic passage, not corpus admission or calibrated training success. Automatic export from the existing native synthesis review journal and a review UI for this specific licensed-excerpt contract are not implemented; do not infer unrelated corpus decisions.


### Committed-prefix acoustic feedback

The shared scheduled-cohort selector now accepts previously committed batch pins in waiting, running and blocked schedules as well as fully complete schedules. It validates the count against the configured batch limit and terminal state, rechecks the exact status and source evidence, and never scans uncommitted output directories. The latest committed timestamp determines model selection; new attempts retain that timestamp until another batch commits. Legacy in-progress receipts use their attempt-start timestamp as an ordering proxy. This makes both acoustic ranking and the automatic review queue responsive to incremental preparation, without classifying a failed attempt as an acoustic rejection. The reader preparation storage reservation and live metadata-pin guard also now account for the existing twenty-candidate backfill ceiling rather than the former ten-lead limit.


### Persistent committed cohort index

The shared reader selector retains parent-committed cohort directory, exact plan/result digests, model fingerprint, preparation configuration digest and first observed committed time in a bounded append-only workspace index. Preparation workers archive after status publication and recover previous prefixes before new work; the queued worker also recovers terminal/interrupted prefixes. Panel and discovery refreshes adopt committed prefixes of currently configured schedules. New discovery feedback uses the newest model's latest 32 archived cohorts, with unchanged portable audit and human-judgment separation. Archived bindings remain accessible independently of schedule removal, provided the original cohort evidence is retained. No new audio, training grant or corpus admission is created. The index refuses additions at 256 entries, and explicit historical model/page review selection is documented separately. Status and archive publication are separate atomic operations: recovery requires the old configuration/status to remain accessible if interruption occurs between them.


### Model-matched human feedback

Recurring discovery now selects the human-review store matching the acoustic snapshot's exact model fingerprint. A compatible legacy base store is retained; other model populations are written to deterministic sibling files. The human feedback manifest admits up to 256 cohorts per model, rather than the former 32, while the acoustic ranking snapshot remains bounded to 32 cohorts. Missing matching evidence is neutral. Existing explicitly pinned feedback manifests retain their previous compatibility behavior. Full-model review audit cost has not been measured.


### Review indexing and strict feedback audits

Review-store publication now combines one complete selected-cohort audit with a digest-bound metadata index for the entire proposed decision manifest. The metadata path validates chapter attribution and PCM identity against pinned journals and rejects conflicting repeated judgments. The ranking feedback path deliberately retains full publisher audits for all contributing cohorts. Metadata-only indexing does not attest that historical audio is intact. A synthetic audit-call and corruption regression was authored; latency improvement has not been measured.


### Independent historical capacity and feedback budget

The committed archive and per-model review stores now support up to 1,024 cohort bindings, preserving the existing 8 MiB metadata bound and 32-cohort acoustic snapshot limit. Automatic human feedback snapshots retain no more than 256 cohorts selected by first-review insertion order; every retained observation still undergoes full audio audit. All other decisions remain stored and reviewable. Explicit manifests exceeding the full-audit budget are rejected rather than silently subsampled. This changes the feedback sampling population for stores beyond the former capacity and does not claim representativeness. Linux CI now executes synthetic catalogue scalability measurements at 256 and 1,024 cohorts and preserves its JSON results.


### Coverage-aware bounded human feedback

For model review stores larger than 256 cohorts, automatic feedback now validates every cohort's exact metadata bindings and cross-cohort chapter consistency before selecting a bounded subset. Selection first covers distinct regional lead buckets and readers, then uses diminishing marginal credit for unique chapters, weighted by existing approved-duration shortfalls (1–4). Mixed or broad catalogue attribution stays in a separate unknown bucket; it never confirms an accent. Repeated chapters earn no extra credit. Judgment outcomes are not input to selection, and newer insertion order breaks otherwise equal scores. The retained snapshot preserves original manifest order and receives the existing full audio audit before use. A digest-bound `review-selection.json` records population and selected reader/region counts, indices, weights, coverage status and source-store and selected-manifest digests. No review decision is discarded. Explicit pinned manifests and stores within the audit budget remain unchanged. Missing or changed metadata in an oversized population fails closed; cohort granularity and historical collection bias prevent claiming representative sampling.


### Novel narrator exploration

Recurring catalogue discovery now publishes a separate, replay-checked `novel-narrators.json` alongside the existing acquisition proposals. It examines the exact retained catalogue pages for English projects and single-reader English sections with safe publisher, archive and filename locators, including readers outside the frozen eight-reader register. Each research task retains one example and the number of distinct observed projects, ordered by descending project count then numeric reader ID. At most 64 candidate reader IDs are retained per scan; the report counts omitted candidates. A candidate is unresearched, with no regional label or original-file verification. No extra HTTP requests, audio downloads, acquisition registration or training permissions are introduced. The parent verifies the report digest and replays its contents before committing progress. Existing scans, acquisition plans and regional evidence remain unchanged.

To reproduce the exploration independently:

```sh
uv run python -m gobshite.librivox_narrator_exploration /absolute/private/reader-scan /absolute/private/novel-narrators.json --scan-sha256 EXACT_SCAN_SHA256
```

The next research stage must verify explicit attribution evidence for new narrator IDs before they can enter region-directed acquisition; catalogue activity and residence alone are not accent evidence. No actual new narrator claims were researched in this implementation increment.


### Publisher-linked narrator attribution

The recurring discovery worker now generates a separate `narrator-attribution.json` using the immutable `celebration-accent-projects-v1` registry. Five catalogue IDs were verified through reader links in the publisher's dedicated accent demonstration projects. The registry retains section ordinals (not API section IDs), normalized descriptions of recording labels, exact publisher URLs and reader catalogue links. Specific regional leads include the West Midlands (Black Country), North West (Lancashire), and Northern Ireland. Broader Irish and Midlands labels are intentionally left without a specific UK region. All remain provisional recording-specific leads, not confirmed accents of the readers' other recordings.

The report automatically matches the novel shortlist by exact ID, retains researched leads not yet observed in that shortlist, and ranks specific leads using existing approved-duration coverage weights. It records registry, scan and exploration digests and coverage inputs; the parent verifies exact report replay using retained inputs. No new network calls are made by this stage, and new IDs do not alter the historical eight-reader acquisition registry. Automated live discovery of new declarations, registration and recording-level review remain future work.

Research sources (accessed 2027-01-01):

- LibriVox, *Celebration of Dialects and Accents, Vol 1 (The North Wind and the Sun)*, catalogued 2009-09-21, https://librivox.org/celebration-of-dialects-and-accents-vol-1/ — section-specific accent descriptions and direct reader links: https://librivox.org/reader/4218, https://librivox.org/reader/1790, https://librivox.org/reader/2588.
- LibriVox, *Celebration of Dialects and Accents, Vol 2.*, catalogued 2013-12-04, https://librivox.org/celebration-of-dialects-and-accents-vol-2-by-aesop/ — section-specific descriptions and direct reader links: https://librivox.org/reader/3470, https://librivox.org/reader/8691.
- LibriVox Wiki, *Accents Table*, https://wiki.librivox.org/index.php/Accents_Table — voluntary self-description register explicitly distinguishes residence from accent; contextual evidence, not the source of the five new labels.


### Recording-specific narrator acquisition v4

The reader acquisition adapter now supports `gobshite.librivox-reader-acquisition-plan.v4`, a separate exact-demonstration policy. It binds the five researched reader IDs to the corresponding publisher project URL, Archive.org item and MP3 filename already present in the fixed-seed source catalogue. The matching API section must be English and attribute the file to exactly one matching reader. Unrelated chapters from the same reader are not eligible under this policy. Original-only archive metadata, size, integrity digests and exact plan replay remain mandatory. Existing v1–v3 plans and scans retain their original candidate policy.

Create a v4 plan from a retained API page containing the relevant demonstration project:

```sh
uv run python -m gobshite.librivox_reader_acquisition plan /absolute/private/demo-plan --snapshot /absolute/private/catalogue-page.json --offset PAGE_OFFSET --limit PAGE_LIMIT --demonstrations
```

The plan operation checks archive metadata only. A subsequent acquisition still requires the exact plan SHA-256 and explicit source-terms acknowledgement. The existing reader-source inventory entry, receipt and excerpt-plan contracts can carry these v4 bindings. Planning, acoustic and human-review history validators and review catalogue projections recognize the recording-specific evidence; coverage sampling can account for the additional regional leads. The recurring page-selection policy still generates legacy v3 plans; automatic discovery of targeted demonstration pages and further declarations remains separate work. These five recordings were already in the fixed-seed catalogue; they are not five newly discovered audio files. Check existing original inventories to avoid reacquiring them. The v4 route deduplicates within a plan, not across fixed-seed and reader-source inventory types.

Publisher evidence rechecked 2027-01-01: LibriVox, *Celebration of Dialects and Accents, Vol 1 (The North Wind and the Sun)*, 2009-09-21, https://librivox.org/celebration-of-dialects-and-accents-vol-1/ (sections 2, 11, 31); *Celebration of Dialects and Accents, Vol 2.*, 2013-12-04, https://librivox.org/celebration-of-dialects-and-accents-vol-2-by-aesop/ (sections 8, 20). The publisher labels establish provisional demonstration-specific leads only.


### Reuse an existing fixed-seed original

For a v4 demonstration plan whose exact originals are already present in a fixed-seed acquisition, use the local-only acquisition route:

```sh
uv run python -m gobshite.librivox_reader_acquisition acquire /absolute/private/demo-plan --plan-sha256 PLAN_SHA256 --acknowledge-source-terms --reuse-fixed-source /absolute/private/fixed-source --fixed-receipt-sha256 FIXED_ACQUISITION_JSON_SHA256
```

Both the fixed source receipt digest and the destination plan digest are required. All planned files must match the fixed receipt by publisher, archive object, filename, original identity, size and published checksums. The copied bytes must additionally match the fixed receipt's actual SHA-256. A missing or conflicting original fails closed without falling back to network transfer. Independent destination copies (not hard links to the original) retain the existing reader receipt and preparation interfaces. This avoids redundant audio downloads, not duplicate storage; it does not automatically select demonstration plans, count these recordings as newly collected, or authorize corpus admission. Existing receipts and acquisition workflows remain compatible. The local source receipt pin is supplied by the operator, not added to the unchanged destination receipt schema.


### Recurring exact demonstration targeting

Each authorized metadata discovery attempt now writes `demonstration-targets.json` beside the narrator attribution report, including for retained backlog scans. It examines all retained scan pages for the five exact demonstration tuples, not just the novel-reader shortlist or legacy ranked pages. Unregistered exact matches rank first, followed by specific regional coverage shortfall weights, fixed-seed receipt availability and stable reader ordering. Broad labels remain unassigned.

The report identifies the retained page snapshot, offset and limit for the existing v4 planning command. It flags already registered exact demonstration plans and lists matching fixed-source receipt candidates, with their inventory IDs, receipt pins and original identity/checksums, for the explicit local-reuse command. A receipt candidate is not proof of current audio availability or a match to newly retrieved archive metadata; acquisition must still perform the full #242 checks. No audio is read, no additional HTTP requests are made, and no new plan, registration, successor schedule or rights grant is created by this report. The parent independently replays it against the retained scan and current pinned inventory before committing the discovery result. Fixed sources without receipts are listed separately.


### Automatically prepared local demonstration proposals

On a fresh recurring scan, Gobshite now writes `demonstration-plans/proposals.json` and, where eligible, ordinary replayable v4 plan directories. It uses only the exact retained catalogue page and fixed-seed archive metadata whose digest matches the fixed discovery receipt. Every candidate on the page must be unregistered and covered by one common fixed-source receipt; the page must fit the configured candidate count. The entire resulting plan must match the fixed originals and must not repeat a published-digest key already present in registered reader plans or the current legacy batch. Eligible pages are considered in ranked target order, with at most two additional local-only proposals and sufficient remaining inventory capacity. The existing legacy network planning budget is unchanged.

Each proposal identifies the exact fixed source ID and receipt SHA-256 for the local reuse command. The parent independently reconstructs the plan from retained bytes and verifies the proposal artifact before committing the discovery result. Retained backlog attempts do not regenerate proposals for the same scan. The report records reasons for deferred pages, including absent common receipts, existing registration, duplicate originals and budget limits. No additional HTTP requests or audio reads are made. These are separate operator-reviewable proposals, not part of the legacy registration batch; review/registration integration and automatic local acquisition remain outstanding. No new rights, audio acquisition or training authorization is created.


### Register and acquire local demonstration proposals

The ordinary `register-reader-plans` command now accepts `--demonstration-proposals-sha256` with the exact SHA-256 of the sibling `demonstration-plans/proposals.json` artifact. This explicitly selects the local proposals alongside the existing `plans/batch.json` binding; a demonstration-only registration is also supported when the legacy batch is empty. All existing schedule acknowledgement and predecessor handoff requirements apply.

Registration replays every proposed v4 plan, validates fixed-source metadata and receipt pins, checks duplicates across both batches and the registered inventory, and writes a new inventory. The local reader entries retain `fixed_source_directory` and `fixed_receipt_sha256` as a paired binding to a registered fixed-seed source. The existing acquisition worker passes this binding to the local-only copy route; it does not fall back to network transfer. Actual audio checksums are verified during acquisition, not registration. Older inventory entries remain compatible. Independent acquired copies retain the existing preparation and review interface. A schedule is never activated by registration alone. Recurring discovery's awaiting-review gate still tracks legacy batch proposals; local proposal selection remains an explicit operator decision.


### Unified recurring proposal review gate

New recurring discovery attempts commit the local demonstration proposal digest alongside the ordinary batch digest in the durable discovery state and completed-attempt ledger. Either nonempty proposal population now produces `awaiting-review`, including when the ordinary batch is empty and the catalogue has ended. To proceed, explicitly register the pinned bundle(s) using the normal registration command and complete the authorized successor acquisition schedule. Discovery checks the exact registered entries, plan pins, fixed-source directory/receipt bindings and completed source IDs. Missing, modified or unacquired proposals prevent cursor advancement; the gate does not implicitly reject or approve a proposal. Historical local proposal artifacts and plan pins are checked before using the committed discovery history. Local proposals are not added to the legacy planning-yield ledger, as successful registered local sources already enter managed reader history and the offline selection is not equivalent to a network metadata attempt.

Existing status files and completed ledgers without a local proposal pin retain their historical legacy-only gate; this change does not retroactively authorize or adopt unpinned proposals from earlier runs. The operator should inspect those retained artifacts separately.


### Additional self-described regional reader policy v5

The v5 plan policy admits four additional verified catalogue IDs from the voluntary LibriVox Accents Table: 2198 (South-East English), 2623 (Welsh), 296 (mixed Northern English/Welsh) and 12075 (broad Southern English). Only the first two receive specific regional lead buckets. The wiki's location and acting capabilities are not accent evidence. These are provisional narrator self-descriptions, not verified labels for individual recordings. The live table identified revision 33187; the revision-specific URL itself could not be opened during this research pass.

```sh
uv run python -m gobshite.librivox_reader_acquisition plan /absolute/private/expanded-plan --snapshot /absolute/private/catalogue-page.json --offset PAGE_OFFSET --limit PAGE_LIMIT --expanded-readers --count 10
```

Supply repeated `--exclude-original ORIGINAL_KEY` arguments for known registered originals. The v5 policy uses the existing bounded backfill, sole-reader English catalogue constraints, original-only archive metadata and exact receipt verification; the frozen registry digest is retained. v1–v4 replay remains unchanged. The ordinary acquisition authorization and existing reader-source inventory contract apply; recurring v5 ranking and automatic proposal registration remain outstanding. No new recordings were acquired by this research pass.


### Recurring combined regional reader policy

Fresh recurring scans now automatically rank the original eight reader leads together with the four additional v5 reader leads. The original retained scan manifest is replayed unchanged; the combined ranking has its own v3 schema and produces v6 acquisition plans with a digest binding both frozen reader registries. Expanded-only and mixed catalogue pages are eligible, subject to the same configured page and candidate limits, original-only metadata backfill, duplicate exclusions and review gate. Legacy standalone v1–v5 plans retain their replay behavior. In-flight legacy backlogs finish with their original policy; new backlogs persist the combined policy alongside their page digests. Local v4 demonstration proposals remain separate. No automatic audio acquisition or training authorization is introduced.


### Revisit retained catalogue pages under the combined policy

A previously registered v1–v5 plan does not establish coverage under the combined v6 reader policy. Combined ranking now uses a new v4 ranking schema, whose planner and registration checks skip pages only if a v6 plan is already registered for that exact snapshot. All previous reader-plan original digest keys still participate in exclusion. A new `reader-v6-<scan-prefix>-<offset>` source ID prevents collisions with the older `reader-<scan-prefix>-<offset>` ID for the same retained scan. Previous ranking schemas preserve their historical coverage and naming semantics.

For an earlier retained scan, explicitly use the same inventory and scan SHA-256 bindings with the existing commands:

```sh
uv run python -m gobshite.licensed_acquisition rank-reader-pages /absolute/inventory.json /absolute/retained/scan /absolute/new-ranking.json --inventory-sha256 INVENTORY_SHA256 --scan-sha256 SCAN_SHA256 --combined
uv run python -m gobshite.licensed_acquisition plan-reader-pages /absolute/inventory.json /absolute/retained/scan /absolute/new-plans --inventory-sha256 INVENTORY_SHA256 --scan-sha256 SCAN_SHA256 --combined --max-pages 4
```

Ranking is offline; planning may request bounded archive original-file metadata but does not refetch the catalogue or download audio. Register the resulting nonempty batch and authorize acquisition through the normal workflow. Fresh recurring attempts automatically use the policy-aware ranking; retained scans from earlier completed attempts can be explicitly replanned without rewinding the active scheduler. Older pages without new eligible leads may consume a metadata attempt; a registered combined plan still counts as page coverage even when its original budget omitted other candidates. Automatic enumeration/revisiting of all historical scans is not yet implemented.


### Automatic retained-scan revisit

When no ordinary backlog is pending, the recurring scheduler now examines the bounded committed-attempt ledger for retained catalogue scans containing unattempted additional reader leads. It validates the historical batch and ranking digests, replays the retained catalogue bytes, and chooses the earliest qualifying scan. A registered v6 plan or any committed combined-policy attempt (including an empty plan) excludes that exact page from automatic revisit. Existing legacy backlogs drain first. This is bounded to the current discovery configuration's ledger; arbitrary directories, missing historical scan trees and other schedules are not imported.

Historical revisits use the existing page/candidate and total-attempt budgets, preserve the live catalogue cursor even at catalogue exhaustion, and use the ordinary proposal review and successor authorization gate. Archive original-file metadata may be requested under the existing metadata acknowledgement; no catalogue refetch or audio acquisition occurs. The historical backlog flag persists across attempts. Tampered retained evidence blocks the reserved attempt before any new network scan. An exhausted schedule with unused attempts is periodically eligible for this check; reaching the configured attempt limit remains terminal.


### Community narrator research leads

Recurring discovery now publishes `community-narrator-research.json`, independently replayed by the parent and bound to the discovery result digest. Seven catalogue IDs are tracked separately from acquisition eligibility: five Scottish and one Welsh community-directory leads, and one work-specific Cockney-performance lead for Don W. Jenkins in *Adventures of Bindle*. The third-party directory and review are research leads, not self-descriptions or verified accent labels. Exact English sole-reader metadata is matched independently of the generic novel-narrator shortlist, retaining section counts, distinct projects, up to three examples and approved-duration shortfall weights. The Cockney lead is restricted to the publisher work URL. No existing acquisition policy, plan registry or historical scan format is changed; no additional HTTP requests, audio downloads or training authorization are introduced. Review individual recordings before deciding whether to create any further versioned acquisition policy.


### IViE research catalogue and additional regional corpora

Oxford's Intonational Variation in English (IViE) catalogue contains Liverpool, Newcastle and Belfast varieties, in addition to six others. The original search results page reported 4,484 records on 2027-01-01. These are catalogue records, not verified usable clips, unique independent recordings or training hours. The corpus was recorded from adolescents; the original site states academic research use only, excluding commercial use. Keep this source research-only unless the precise proposed use and necessary permissions are independently established.

Save the original search results HTML privately (not a text rendering), then run:

```sh
uv run python -m gobshite.ivie_catalogue_audit /absolute/ivie-results.html /absolute/ivie-audit.json --snapshot-sha256 SNAPSHOT_SHA256
```

The importer reads a bounded pinned local snapshot, checks the catalogue header and declared count, rejects duplicate filenames or inconsistent speaker variety assignments, and reports aggregate catalogue counts by variety and speech style, including distinct catalogue speaker counts. No individual file links, speaker codes, initials, audio or training grants are emitted. `--workspace` can supply existing approved-duration coverage feedback for ordering the report; without it the existing unconfigured coverage behavior applies. No network request is made.

Other verified publisher leads:
- [DECTE](https://research.ncl.ac.uk/decte/corpus.htm), Newcastle University: historical and later Tyneside interviews with audio and TEI transcripts; access application required, noncommercial terms. Prioritize an approved local-provisioning adapter once files and permitted uses are known.
- [National Museums NI Sound Archive](https://www.nationalmuseumsni.org/sound-archive): Hiberno-English survey, local Ulster accents and oral histories; contact archive for item-level access and rights. Do not treat the all-Ireland survey as entirely Northern Irish.

No corpus acquisition, audio verification or training authorization is implemented for these new sources.


### Local DECTE interview alignment import

Newcastle University's DECTE publisher documentation specifies 20-second alignment anchors in the DECTE orthographic transcription (not word or utterance timing). The corpus is access-controlled and supplied for approved noncommercial use. Obtain access from the university and check that the intended local transcript processing is permitted before importing.

For one individually provisioned interview, prepare a self-contained UTF-8 TEI XML document, with any required publisher entities resolved by an authorized local preparation process. Retain the original source privately and record the preparation procedure. This importer deliberately rejects DOCTYPE and entity declarations, and does not expand the integrated corpus master document. Supply the corresponding WAV or MP3 separately.

```sh
uv run python -m gobshite.decte_alignment_import /absolute/interview.xml /absolute/interview.wav /absolute/private/alignment.json --interview decten1tlsg01 --xml-sha256 XML_SHA256 --audio-sha256 AUDIO_SHA256 --acknowledge-source-terms
```

The importer binds both files by SHA-256, selects the documented DECTE orthographic representation, validates speaker references, and retains only closed publisher-anchor intervals with original text fragments and interview-scoped pseudonymous speaker keys. Mixed-speaker, interrupted, unclear and unsupported markup is flagged. Unbounded prefix/suffix text is counted, not assigned fabricated timing. WAV header duration is checked against closed intervals; MP3 duration is not checked. Neither source pairing nor actual acoustic alignment is independently verified. The private output may contain restricted transcript content; do not commit, share or export it. Stdout contains counts only. No clip extraction, speaker isolation, age/consent qualification, corpus admission or training is authorized. Native interview files and other orthographic representation variants have not yet been qualified against the parser.


### Local native-clock analysis of DECTE intervals

After importing a permitted interview's self-contained TEI and corresponding WAV, the local analysis command replays the original TEI interval manifest and verifies both input file digests. It reads up to five explicitly selected closed intervals of at most 30 seconds from a native mono/stereo PCM16 WAV (8–96 kHz), without replacing the original audio with an analysis copy. MP3 analysis is not supported by this adapter. Reuse a private scratch directory separate from the interview, manifests, output and model inputs.

Provide a local JSON configuration with `device` (cpu or cuda) and these pinned provider settings, using existing provisioned StemLab-compatible models:
- `events`: config (existing speech-event config path), expected_fingerprint.
- `asr`: model (local CTranslate2 snapshot directory), expected_fingerprint.
- `diarizer`: segmentation, embedding, segmentation_sha256, embedding_sha256, runtime_version.

```sh
uv run python -m gobshite.decte_interval_analysis /absolute/interview.xml /absolute/interview.wav /absolute/alignment.json /absolute/private/analysis.json --alignment-sha256 ALIGNMENT_SHA256 --interval 0 --scratch-root /absolute/private-scratch --providers /absolute/providers.json --providers-sha256 CONFIG_SHA256 --acknowledge-source-terms
```

The shared native-audio observation pipeline derives one analysis copy, uses pinned speech/music event detection, VAD-assisted ASR and anonymous diarization, and maps their observations back to original recording frame coordinates. The private result binds publisher intervals by hash, preserving their speaker counts and flags separately from model hypotheses. The provisional proposal policy groups consecutive high-confidence, non-edge ASR words wholly within a single detected anonymous cluster, splitting at gaps of at least 250 ms and enforcing 3–20 seconds. All overlapping event windows must meet speech score >=0.65 and music/singing score <=0.20. These are uncalibrated heuristics, not proof of isolation, quality or alignment. The output contains only proposal coordinates and native slice digests, not exported audio. Publisher words are never assigned model timestamps or cluster identities automatically. The restricted model transcript and analysis receipt must remain private; stdout is counts-only. Independent acoustic/transcript review, rights, age and consent qualification, and held-out validation remain required before any corpus admission. No actual DECTE data or model inference has been qualified.


### DECTE quality evidence and independent native clip review

The existing interval-analysis provider configuration also accepts a `quality` object with `model_path`, `model_sha256` and `runtime_version` for the provisioned shared StemLab DNSMOS model. When supplied, quality observations are generated automatically from the same analysis copy as the ASR, events and diarizer, validated against the native clock and included in the pinned receipt. Old provider configurations remain readable and explicitly lack quality evidence. Insufficient context is distinct from an estimate. These are overlapping context-level estimates, not calibrated clip-local scores or proof of clean speech.

For one selected provisional interval/proposal, locally extract the exact original PCM16 segment for independent listening (separate permission to retain the clip is required):

```sh
uv run python -m gobshite.decte_native_review extract /absolute/interview.xml /absolute/interview.wav /absolute/alignment.json /absolute/analysis.json /absolute/private-package --alignment-sha256 ALIGNMENT_SHA256 --analysis-sha256 ANALYSIS_SHA256 --interval 0 --proposal 0 --acknowledge-source-terms
```

The fresh private directory contains `clip.wav` and the commit-marker `package.json`. Extraction replays the publisher alignment, the selected acoustic observation and provisional proposal; verifies the exact original slice digest; retains sample rate and channels without filtering; and records the quality context status/count/digest without including machine or publisher transcript text. A failed extraction without a valid manifest is incomplete evidence, not a usable package. Keep the directory private.

Independently listen and record a separate JSON annotation before viewing the machine transcript. Schema `gobshite.decte-independent-review.v1` has exactly these fields: `schema`, `package_sha256` (package.json file digest), `listening_evidence_sha256` (digest of the private documented listening evidence), `independent_of_asr` (true, operator attestation), `decision` (usable-for-further-review, reject, or uncertain), and `words` (ordered objects with integer `start` and `end` in original recording frames and one spoken token `text`). A usable review needs at least one word. Do not copy the ASR transcript or timestamps into this reference. Do not claim independent verification solely from the attestation.

```sh
uv run python -m gobshite.decte_native_review review /absolute/interview.xml /absolute/interview.wav /absolute/alignment.json /absolute/analysis.json /absolute/private-package /absolute/annotation.json /absolute/review.json --alignment-sha256 ALIGNMENT_SHA256 --analysis-sha256 ANALYSIS_SHA256 --package-sha256 PACKAGE_SHA256 --annotation-sha256 ANNOTATION_SHA256 --acknowledge-source-terms
```

Review replays original source and proposal bytes and the retained WAV, checks nonoverlapping native word bounds, and computes reference-normalized word error rate against the selected ASR hypothesis when a reference exists. The output receipt retains decisions, counts and digests, not reference or ASR text. This is an operator-attested independent annotation workflow, not an automatic forced aligner, held-out qualification or independently verified consent. No training, export or corpus admission follows from an apparently usable decision. Real corpus access and calibration remain outstanding.


### Authenticated DECTE review-panel backend

The existing loopback-only, same-origin bearer-authenticated Next.js review API now supports a single host-configured independent listening task. Set `GOBSHITE_PANEL_DECTE_TASK` to the canonical absolute path of a private JSON task configuration, and `GOBSHITE_PANEL_DECTE_TASK_SHA256` to its exact file digest. Use the existing configured Python executable and panel authentication. The task has exactly these fields:

- `schema`: `gobshite.decte-panel-task.v1`; `acknowledge_source_terms`: true, only for authorized research listening, processing and retention.
- `xml`, `audio`, `alignment`, `receipt`: canonical absolute paths to the original TEI, native WAV, alignment and analysis receipt.
- `package`: canonical absolute directory of the previously extracted listening package.
- `output_root`: existing private writable directory separate from all inputs and task configuration.
- `alignment_sha256`, `analysis_sha256`, `package_sha256`: exact file digests (the package digest is of package.json).

The authenticated POST endpoint accepts `decte-task` (operation only), `decte-detail` and `decte-audio` (operation and package_sha256), and `decte-submit` (operation, package_sha256 and annotation conforming to the independent-review schema documented above). Audio and waveform requests replay exact source and proposal evidence before serving bytes; the API returns native frame coordinates, bounded waveform envelope, and the WAV without publisher or machine transcript or model quality hypotheses. Submission writes a package-keyed immutable annotation and review receipt in the configured output root. Exact retries are accepted; differing annotations are refused, and an annotation-only interrupted attempt can be retried. The browser response withholds the reference WER and transcript text. The local receipt retains WER for later analysis.

No browser-supplied paths, arbitrary commands, corpus approval or training are supported. The existing 8 MiB media and 256 KiB request bounds apply; packages too large for the panel are rejected. A single task is configured per host; separate independent reviewer access roles, multi-task queue, visible Next.js editor and screenshot verification remain outstanding. Authentication is not proof of reviewer independence. The original source replay hashes the recording on requests, so interactive latency remains unmeasured.


### Independent DECTE waveform editor

Open `/decte` from the Next.js panel sign-in page and enter the local access token. The host's single configured task loads automatically after authentication: task/detail pins must agree, and the browser verifies the complete returned WAV digest before creating an in-memory audio URL. The waveform shows the playhead and typed word bounds; seek by clicking, add blank words at the playhead, enter exact original-frame boundaries or set them from playback, and play each selected word. Select a provisional disposition, supply the digest of privately documented listening evidence and explicitly confirm independent listening. Model and publisher transcripts and estimated quality contexts remain hidden. Quality visualisation belongs in a subsequent, non-blind workspace rather than this independent editor.

An attempted immutable submission locks the exact annotation; only a receipt matching the package, annotation digest, word count and decision clears the pending state. A lost or ambiguous response permits an identical retry within the current browser session, not overwriting the annotation. Unsaved or unconfirmed navigation triggers a best-effort warning. There is no persistent browser draft or multi-task queue yet. The API's native-audio limits and source replay checks remain unchanged, and an accepted review is not corpus admission or training approval.


### Durable DECTE independent drafts

The existing authenticated `/decte` workspace automatically restores the selected package's saved draft, immutable pending submission or completed review receipt when opened. The **Save private draft** action preserves unfinished words, native coordinate strings, decision and listening-evidence digest in the host's existing private output root. **Restore saved draft** explicitly replaces unsaved local edits after confirmation. Browser storage is not used; the access token and unsaved edits remain in memory.

The new fixed API operations are `decte-draft-load` (operation and package_sha256) and `decte-draft-save` (operation, package_sha256, expected_sha256 and draft). The draft schema is `gobshite.decte-panel-draft.v1` with exactly schema, package_sha256, words (text, start and end strings), decision, evidence and pending. A null expected digest creates a first revision. Subsequent writes compare the previous file digest, accept identical retries and refuse conflicts. The package-keyed draft file, OS-held lock file, immutable annotation and immutable review receipt stay in the configured local output root; do not remove lock files or modify the store concurrently through other tools.

Final submission first durably records a validated pending intent, then submits the exact annotation. Reloading after an ambiguous response reconstructs the same intent from the draft or committed annotation, checks any completed receipt against source replay, and allows the identical retry or displays completion. A recorded pending intent is immutable; conflicting submissions or drafts are refused. A lost response before an intent has actually been persisted cannot be recovered from the server; unsaved local edits still require saving. Multiple browser tabs have revision conflict protection rather than automatic merge. The panel continues to withhold model and publisher text, model quality estimates and reference WER. No corpus approval or training authorization is introduced.


### Multi-recording DECTE review queue

The authenticated DECTE panel accepts either the original single-task configuration or a host-pinned queue manifest using schema `gobshite.decte-panel-queue.v1`:

```json
{
  "schema": "gobshite.decte-panel-queue.v1",
  "tasks": [
    {
      "task": "/absolute/private/path/task-one.json",
      "task_sha256": "64-character-lowercase-sha256"
    },
    {
      "task": "/absolute/private/path/task-two.json",
      "task_sha256": "64-character-lowercase-sha256"
    }
  ]
}
```

Generate the manifest from a directory of individually validated `*.task.json` files with `uv run gobshite decte-queue-build /absolute/private/task-configs /absolute/private/review-queue.json`. The command validates every task, requires a shared private output root, refuses an existing output and returns the manifest SHA-256. Set the existing host-side `GOBSHITE_PANEL_DECTE_TASK` and `GOBSHITE_PANEL_DECTE_TASK_SHA256` values to the queue manifest path and digest. Each referenced task remains a separately pinned `gobshite.decte-panel-task.v1` config. The queue contains 1–256 tasks; task paths must be canonical local files, package pins unique, and every task must use the same private output root. The manifest and all task configs are host-owned; no client-supplied paths or dynamic corpus discovery are accepted. Existing single-task deployments continue to work.

The fixed `decte-queue` operation returns package IDs, interview IDs, duration, publisher interval speaker-count strata, publisher flags, saved-draft/submission/receipt state and coverage counts. It never returns source paths, audio, or transcripts. Coverage dimensions are the explicit publisher `regional_lead`, interview ID and publisher-reported speaker-count band. The regional lead is source provenance, not an assertion that the recorded speaker has that accent; the speaker-count band is not a persistent speaker identity. Coverage ratios are calculated from locally recorded review receipts. A receipt is labelled saved and its complete source is replay-verified when the task is opened.

Priority order is interrupted submission recovery, saved draft continuation, then the lowest-coverage groups across region, interview and publisher speaker-count band; already recorded reviews are last. This is a workload-balancing heuristic, not a statistical sampling guarantee or an accent-coverage estimate. Queue listing reads only pinned metadata and private review state; it does not decode or re-hash source WAVs. Opening an item performs the existing full source replay and WAV verification before audio is served. Completion is persisted by each package's immutable annotation and review receipt, so reopening the same manifest restores progress. Adding/removing tasks changes the queue denominator and should be treated as an explicit operator-controlled study-design change.


### Post-listening quality and evidence workspace

Open /decte/quality from the authenticated Next.js panel. This is a separate, post-listening stage: the decte-quality-queue operation lists only packages with a committed independent-review receipt. The decte-quality-detail operation accepts only a package SHA-256 already present in the host-pinned queue, source-replays the original TEI/WAV/alignment/analysis/package evidence, verifies the retained clip, and rechecks the review receipt before returning any StemLab hypotheses. The browser cannot supply paths or request an unreviewed package by filename. Machine hypotheses remain hidden from the initial human annotator.

The workspace presents a deterministic word-level edit alignment between the independently entered reference and selected StemLab ASR words, retaining each side's native source-clock bounds and ASR confidence. The reported WER uses the existing Gobshite token normalisation. It also displays native-rate channel measurements (RMS/peak, clipping, zero-frame and spectral diagnostics), StemLab speech/music/singing event scores, anonymous diarization intervals including overlap outside the selected single-speaker proposal, and available P.835-style quality contexts with their model provenance. These are separate observations, not a verified transcript, calibrated MOS, speaker identity, accent confirmation, or automatic quality/admission gate. The overlap timeline includes publisher-interval context; the selected proposal itself was drawn only from a single-cluster interval.

The follow-up queue prioritises uncertain human decisions, human/ASR disagreement, detected speaker overlap, clipped native frames, event-score caution intervals, ASR flags and missing perceptual estimates. It uses the entire publisher interval for context, not just the selected clip. The deterministic score adds 100 for an uncertain human decision or 30 for a usable-for-further-review decision; WER contributes 10/25/40 at 10%/25%/50%; any overlap contributes 10, or 20 at 10% of the publisher interval; clipping contributes 5, or 20 at 1%; event-score caution contributes 5, or 15 at 20%; ASR flags contribute 15; and a missing/insufficient perceptual estimate contributes 5. Rejected items are marked as not needing further review and score zero. Ties are resolved by interview ID, interval index and proposal index. This deterministic score is a triage heuristic, not a statistical confidence measure or an automated accept/reject rule. A human rejection is not promoted by an automated score.

A contextual TuneMoves handoff preview is deliberately blocked for these DECTE records: the publisher alignment and independent review receipt explicitly mark training eligibility/authorisation false, while the analysis report is research-only and marks training_authorized=false. The workspace does not generate a training export, alter corpus status, or send audio to TuneMoves. A future handoff requires a separately verified source-rights/permission record, independently qualified alignment and speaker evidence, explicit corpus admission, and a new governed export contract. Actual synthesis model training remains exclusively in TuneMoves.
