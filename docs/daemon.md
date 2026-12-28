# Persistent local REST daemon

Gobshite can be run as a user-mode daemon instead of loading a model for each
command. `serve` is the foreground service entrypoint; `daemon-start` detaches
it, `daemon-status` inspects it and `daemon-stop` requests a graceful stop.
The standard-library HTTP server and SQLite journal require no ML packages until
a model operation needs them. The existing CLI and standalone desktop/reviewer
remain available. Do not run standalone GPU jobs concurrently with daemon jobs.

## Start and stop

Install the core package (and `.[cpu]`, `.[local]` or `.[train]` for the chosen
model runtime). Configure one random token in the environment of the server and
all authorised clients. Never pass tokens as command-line arguments or put them
in Git. Use a persistent workspace that is writable only by the service user;
it holds your inputs, models, outputs and private job journal.

PowerShell:

```powershell
$env:GOBSHITE_API_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
gobshite daemon-start --workspace "$env:LOCALAPPDATA/Gobshite/workspace" --port 8765 --model google/flan-t5-small --device cpu
gobshite daemon-status --port 8765
gobshite daemon-stop --port 8765
```

POSIX shell:

```sh
export GOBSHITE_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
gobshite daemon-start --workspace "$HOME/.local/share/gobshite/workspace" --port 8765 --model google/flan-t5-small --device cpu
gobshite daemon-status --port 8765
gobshite daemon-stop --port 8765
```

The model is loaded lazily, so readiness does not certify that weights are
installed or inference works. Use `model-load` to verify actual model loading.
`daemon-start` confirms authenticated readiness and is idempotent for an already
running daemon with the same workspace and token. It never kills arbitrary PIDs.

Detached startup waits up to 60 seconds by default; choose a bounded timeout with
`daemon-start --startup-timeout 120` (1–300 seconds). Startup progress goes to
stderr, keeping the JSON response on stdout. The private `launch-*.log` records
initialization phases, including workspace lease, registry, database, collection,
training, listener and workers. Literal private IPv4 binds do not require reverse
DNS. Readiness polling reports safe probe states and requires a matching workspace
and listener configuration. An uncertain pre-existing listener is not treated as
vacant. A readiness timeout does not terminate the child: inspect the launch log
and authenticated status before retrying.

`daemon-stop` acknowledges shutdown: the current job finishes, queued jobs are
retained, and the listener then stops. Check status before restarting. For
supervised services use `gobshite serve ...`, not `daemon-start`.

The managed Linux installer `./scripts/install-linux-services.sh --enable`
creates private configuration and enables the REST service. See
[Linux startup services](linux-services.md) for complete setup, both services,
and boot-time lingering. A manual user unit example is in `examples/gobshite.service`. Adapt its
absolute executable and workspace paths and provision the protected token file
before enabling it. On Windows, use Task Scheduler, **At log on**, run as the
same user with no elevation, and select the venv's `gobshite.exe` with `serve`
arguments. Provision the token in the task's user environment or a trusted local
launcher; do not put it in the task command line. Set the multiple-instance rule
to not start a new instance. Installation as a Windows SCM service is not
provided. No OS service is installed by the package. Use an appropriate stop
timeout; forced termination is not a graceful shutdown.

## REST contract v1

The daemon binds only `127.0.0.1` by default. An explicit `--lan-address`
may add a second listener on an assigned RFC1918 IPv4 address; its source peer
CIDR is configured with `--lan-subnet` (default /24). Both listeners require a
literal matching Host header and `Authorization: Bearer <token>`. Browser Origin
headers are rejected. This is a trusted, single-operator interface, not a
multi-tenant security sandbox. LAN mode uses plaintext HTTP; restrict it to
trusted hosts, never expose it to the internet, and prefer an SSH tunnel over
untrusted networks. See [Linux services](linux-services.md#optional-trusted-lan-listener). Keep
all workspace files, imported datasets, model weights and credentials trusted.
All external teacher calls still use FlowProviders. Hosted dispatch and model
downloads are disabled by default: opt in on daemon startup (`--allow-hosted`,
`--allow-downloads`) and in each applicable job (`allow_hosted`, `download`).
Credentials stay in the inherited environment/vault. Do not put them in a job.
The startup `--download` switch explicitly enables downloads for the default
resident model as well as authorising that operation class.

| Method and route | Purpose |
|---|---|
| `GET /health` or `/v1/health` | Readiness, worker status, loaded-model flag, default model, queue counts and policy. |
| `GET /v1/operations` | Discover all operation names and typed parameter descriptions, defaults and required arguments. |
| `GET /v1/catalog/styles`, `/dialects`, `/models`, `/lexicon-sources` (each under `/v1/catalog`) | Immediate read-only catalogues. |
| `POST /v1/jobs` | Submit one typed operation; returns HTTP 202 and a job ID. |
| `GET /v1/jobs?after=0&limit=100` | Paginated job history (`next_after` cursor). |
| `GET /v1/jobs/{id}` | Job metadata and status. |
| `GET /v1/jobs/{id}/result` | Terminal result envelope, `format` and `value`. |
| `GET /v1/jobs/{id}/logs?stream=stdout&offset=0&limit=65536` | Byte-offset log pages; streams `stdout`, `stderr`, `result`. |
| `DELETE /v1/jobs/{id}` | Cancel a queued job. Running work cannot be cancelled through v1. |
| `POST /v1/rewrite` | Legacy convenience rewrite; returns a result on completion within 30s, otherwise HTTP 202 with job ID. |
| `GET /v1/files?path=outputs/example.json` | Download raw file, or list a directory (omit path for workspace root). |
| `PUT /v1/files?path=inputs/example.json` | Atomic, no-clobber binary upload (`application/octet-stream`). |
| `POST /v1/shutdown` | Graceful shutdown with empty JSON object. |

JSON POST bodies use `Content-Type: application/json` and explicit
Content-Length. JSON size is capped at 2 MiB; one upload at 16 MiB. For larger
files use the local workspace directly; prepare them before starting a job.
File API requests require an idle queue. Downloads are streamed by the server;
use a streaming HTTP client for large weights. Paths are canonical relative
POSIX paths within the workspace, even on Windows. Absolute paths, traversal,
links, private `.gobshite` paths and overwrite uploads are rejected. Local
model identifiers may be a workspace directory or a Hub model ID. Filesystem
checks do not constitute a sandbox against malicious local users or model data.

Every non-GUI CLI operation is explicitly registered; GUI launch, service
management and stdin are not remote jobs. Input paths are relative to the
workspace, and inline CLI text uses the `text` argument, not stdin. CLI parameter
names use underscores rather than hyphens, choices and types are validated, and
repeatable arguments use arrays. The discovery endpoint is the authoritative
schema, including `rewrite-cli` for the original CLI rewrite (e.g. hosted
inference). No arbitrary shell or argv is accepted. In total there are 48 job
operations, including all of the following groups:

- Style/dialect/lexicon catalogs, prompt, validation and prosody.
- Native rewrite, resident model load/unload, batch rewrite, review queueing.
- Corpus planning, import/export, source and teacher planning, batch and
  ensemble generation, coverage and lexical audit.
- Human review, decisions, preference recording and export.
- Hardware probes, qualification, SFT, DPO, experimental seed training/reload,
  benchmark planning/runs/comparison and adapter export.

The job JSON shape is:

```json
{
  "operation": "rewrite",
  "idempotency_key": "song-verse-001",
  "parameters": {
    "source": "The equipment is malfunctioning again.",
    "style": {"dialect": "brighton-town-boy", "vulgarity": 85},
    "candidates": 2
  }
}
```

Use `model` inside native rewrite parameters for explicit overrides, e.g.
`{"model":"google/flan-t5-small","device":"cpu","download":false}`.
`model-load` accepts the same nested `model` object; on success it updates the
running daemon's default. Default startup settings are used after restart.
Each native job freezes its effective settings at submission. `model-unload`
releases the resident model. `queue-for-review` takes `job_id` (a successful
rewrite) and `journal` (workspace-relative review DB); it never approves data.

Training example (use an existing approved dataset and compatible cached model):

```json
{"operation":"train","idempotency_key":"sft-run-001","parameters":{"train":"corpus/train.jsonl","eval":"corpus/eval.jsonl","output_dir":"runs/flan-sft","model":"google/flan-t5-small","device":"cpu","qlora":false,"max_steps":20}}
```

The server serialises resource operations in one worker, retaining the native
model between rewrites and releasing it before separate model/training workers.
Training and other CLI jobs run in subprocesses; health and job inspection stay
responsive. This is one daemon/worker per workspace, not a global GPU scheduler.
Statuses are `queued`, `running`, `succeeded`, `completed_with_issues`, `failed`,
`cancelled`, `interrupted`. `completed_with_issues` represents CLI exit code 2;
inspect the output/validation rather than assume quality. Inline results are
capped at 4 MiB; larger results can be read from logs or workspace artifacts.
A job can be terminal without a result. Logs can be read as work progresses.

SQLite records jobs and idempotency keys in `.gobshite`. Reusing a key with the
same operation/parameters returns the original job, including after restart;
using it with different parameters gives HTTP 409. If interrupted, previously
running jobs become `interrupted`, never replayed automatically; queued jobs
resume on restart. Inspect outputs and teacher journal before explicitly retrying
an uncertain operation. A surviving subprocess holds an independent workspace
lease and blocks normal daemon startup. An operator should verify child process
state after an abrupt OS-level kill, especially for tools that spawn descendants.
Do not delete lock files or edit the job journal while a daemon is running.
Local storage retains job requests and results: secure and back it up as needed.

## Quick resident CLI: say

On a managed Linux installation the client reads the private REST token and
configured port automatically (XDG configuration is respected). It does not
start a second model or daemon. For an unmanaged daemon provide
GOBSHITE_API_TOKEN and optionally --port.

```sh
uv run --no-sync gobshite say --dialect scouse "Everything is going horribly wrong."
uv run --no-sync gobshite say --dialect brighton-town-boy --vulgarity 85 --all "This is ridiculous."
cat lyrics.txt | uv run --no-sync gobshite say --dialect cockney --lyrics --stdin
uv run --no-sync gobshite say --style examples/scouse.json --file input.txt --json
```

The default prints the first structurally passing candidate; --all prints all
passing candidates, --json includes validation and model metadata. Exit status
2 means no candidate passed, 1 means operational failure. Structural validation
is not proof of semantic or dialect quality. Jobs use the daemon's resident
model configuration; no implicit downloads or hosted requests are made.

The client prints a request key and job ID to stderr. If the wait times out,
resume without submitting again using `gobshite say --job JOB_ID --json`.
For uncertain submission outcomes, repeat the same request with the printed
--request-id to use the daemon's idempotency contract. Requests are retained
in the private daemon journal. The command is client-only and is not an API
job operation.

## Python client

```python
from gobshite.client import DaemonClient

client = DaemonClient()  # reads GOBSHITE_API_TOKEN
job = client.submit("rewrite", {
    "source": "The equipment is malfunctioning again.",
    "style": {"dialect": "east-end-cockney"},
}, idempotency_key="my-rewrite-001")
state = client.wait(job["id"], timeout=600)
if state["status"] == "succeeded":
    print(client.result(job["id"])["value"])
```

Save your key before making a submission, particularly for hosted jobs. Client
timeout does not stop the job; poll its ID. No automatic paid retry or fallback
is performed. Native rewrite returns all candidate validation results; always
inspect them. Human quality and authenticity review remains necessary.

## Verification and remaining work

Daemon tests cover the operation registry, real HTTP requests, resident fixture
model reuse, review queueing, job recovery, idempotency, queued cancellation,
path/policy rejection, file transfer and detached start/stop. An optional actual
CPU seed experiment and independent reload runs through the daemon. That small
experiment is not a pretrained Gobshite model. Local Linux tests do not certify
native Windows deployment, CUDA or live hosted calls. The existing desktop
applications remain standalone clients of the local Python engine, not REST
frontends; connecting them to this API is a future integration step. Active-job
cancellation, larger streamed uploads and multi-GPU coordination remain open.

## Certified Geezer registry resources

`GET /v1/geezers/schema` exposes the private transcript registry API; see
[Certified Geezers](certified-geezers.md) for certification, consent, ingest, review,
export and snapshot audit. These synchronous resources do not add queued CLI
operations or automatically collect anyone's speech.

### M10 public publication intake

The authenticated `/v1/geezers/intake/*` resources manage official public
profile leads, persistent watches, publication references, attributed transcript
batches and linguistic review suggestions. `geezer-transcribe` is a new native
local-ASR job, now routed through StemLab. `geezer-propose-pairs` adds
local neutral-pair proposals (50 headless operations in total). The profile
coverage, proposal queue and proposal retrieval resources are also discoverable. See
[the intake guide](geezer-intake.md) for schemas, examples and access boundaries.

M12 adds `geezer-acquire-media` and `geezer-transcribe-turns` (52 headless
operations), plus private media receipt listing and deletion. See
[approved media and connectors](geezer-media.md).

## Regional source scheduler and audio evidence

The daemon also owns the opt-in regional publisher scheduler, with a research
catalogue, approved RSS/Atom discovery, manifest intake, idle-worker scheduling,
optional reviewed-speech pair proposals, and a private reference-only WAV clip
library. There are now 54 headless operations; use `/v1/operations` and
`/v1/geezers/schema` for discovery. See [regional intake and clip retention](regional-intake.md)
for exact configuration, source identity and permissions. The catalogue itself
activates no watches, and clips are not audio training material.

M14 adds `audio-clip-analyse` and persistent `/v1/geezers/clips/settings` for
optional StemLab acoustic delivery candidates. There are 55 headless operations.
See [regional intake](regional-intake.md#optional-acoustic-vocal-flourish-analysis-m14).

## Scheduled native speech synthesis discovery

The host-only opt-in `GOBSHITE_SYNTHESIS_SCHEDULE` shares the ordinary idle
job worker and runs bounded permissioned native stream screening. It publishes
local aggregate counts only, with no remote operation, raw broadcast archive,
corpus approval or training. See [synthesis scheduling](synthesis-schedule.md).
