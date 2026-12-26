# Linux startup services

Use the installed Gobshite virtual environment and two foreground systemd
**user** services. No root-owned installation, automatic privilege escalation,
model downloads, API calls or public posts are made by the installer itself.
These instructions target a native Linux machine with a working systemd user
manager (systemd 240 or newer). WSL needs systemd enabled and its distribution
must actually be running; enabling a Linux service does not start WSL at
Windows boot.

## Install and enable the REST service

From the Gobshite checkout, as the Linux account that should run the services:

```sh
# If not already installed, create a venv with Python 3.12+ and install the
# appropriate runtime. CPU is the conservative example; use your qualified GPU
# environment for CUDA instead. This explicit pip step may download packages.
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[cpu]'

./scripts/install-linux-services.sh --enable
```

For an existing environment elsewhere, use
`GOBSHITE_PYTHON=/absolute/path/to/venv/bin/python ./scripts/install-linux-services.sh --enable`.
The installer preserves the venv interpreter rather than resolving its symlink
into a system Python. Omit `--enable` to prepare files without contacting systemd.
There is no automatic model download: configure an already cached or local
model (or explicitly opt in to downloading in `rest.json`). The generated
units have no inline credentials. The service is ready before it loads a model;
run a model qualification or load job to confirm that inference works.

The following paths use XDG defaults (respect `XDG_CONFIG_HOME` and
`XDG_DATA_HOME` if set):

| Path under your home | Purpose |
| --- | --- |
| `.config/systemd/user/gobshite.service` | REST service unit |
| `.config/systemd/user/gobshite-xbot.service` | X worker unit |
| `.config/gobshite/rest.json` | Shared port, model, workspace, device and runtime options |
| `.config/gobshite/xbot.json` | Account ID, polling, preview/live and style-pool options |
| `.config/gobshite/api-token` | Random shared local REST token |
| `.config/gobshite/x-oauth.json` | Managed OAuth credentials after login (private; never commit or share) |
| `.config/gobshite/x-access-token` | Legacy user-context token fallback |
| `.config/gobshite/x-approval-reference` | Initially empty live-mode approval reference |
| `.local/share/gobshite/workspace/` | Private persistent REST state |
| `.local/share/gobshite/xbot/` | Per-account, per-mode persistent X journals |

Config and data directories must be owned by the service user with no
access for group/other (0700); credential/config files must be 0600 or stricter.
If migrating a previous workspace with broader permissions, inspect it and
restrict its permissions yourself before starting the service. The installer
never changes permissions on existing configuration, never regenerates an
existing token, and refuses to overwrite manually installed unit files. Back
up old hand-written units, disable/stop them and remove the unit files before
using the managed installer. Do not run detached/manual daemons on the same
port or workspace concurrently.

The default configuration is **FLAN-T5 Small, CPU, unquantized, port 8765**;
it is an example, not a claim of model qualification. Edit `rest.json` using
an ordinary editor (`nano`, for example). Use absolute local model/adapter
paths or explicit Hub IDs; download flags default to false. Change `device`
to `cuda` only with a compatible installed runtime and available GPU, and
`quantize` only for a supported causal model. Both units read the same REST
configuration and token. A changed model, port, workspace, or token requires
restarting the REST service (the bot's `PartOf=` dependency propagates a
systemd restart to the active bot).

## Configure and enable the X answer worker

Follow [the X bot setup and qualification guide](xbot.md). Configure the app's
OAuth 2.0 callback as `http://localhost:8080/callback`, then sign in as the
bot account from your Linux terminal (replace `Gobshite` with the actual handle):

```sh
systemctl --user stop gobshite-xbot.service
.venv/bin/gobshite-xbot login --username Gobshite --headless --configure-service --allow-api-reads
.venv/bin/gobshite-xbot auth-status
```

The hidden prompts accept the OAuth client ID and secret (add `--public-client`
for a native app with no secret). Open the printed authorization URL, approve,
and paste the resulting callback URL. No `xurl` or static token copy is needed.
The verified numeric account ID and read authorization are saved into `xbot.json`.
The existing live/preview choice is never changed by login. Credentials live in
`x-oauth.json` (0600); token renewal is automatic. If a refresh response is lost
or the account grant is revoked, stop the worker and repeat login. Legacy private
`x-access-token` files still work when no managed OAuth file exists.

```sh
./scripts/install-linux-services.sh --enable-xbot
```

This validates both configurations and enables/starts both services. The X
worker waits for the authenticated REST service, checking API version and
workspace identity before accessing X. It uses the same configured port,
regardless of whether the REST service uses the default. Preview makes X reads
and submits local model requests, but cannot post. After approval and output
qualification, put the actual approval reference in `x-approval-reference`,
change `live` to `true` in `xbot.json`, and restart only the bot. This selects
a separate live journal; don't delete it to retry an uncertain send.

The launcher passes secrets only to their respective processes, not in unit
files or command-line arguments. The X access token is read from its private
file on each request, refreshing managed credentials before expiry. Preview output may contain user-supplied/generated text;
restrict journal access and retention appropriately. The REST API stays
bound to loopback and has no LAN or public endpoint.

## Start at boot, before log-in

Enabling a systemd user unit starts it with the user's systemd manager. On a
normal Linux server, enable lingering for that user if the services must run
without an interactive login:

```sh
loginctl enable-linger "$(id -un)"
loginctl show-user "$(id -un)" -p Linger
systemctl --user is-enabled gobshite.service gobshite-xbot.service
```

`Linger=yes` confirms the setting. The command may require local administrator
approval depending on Linux policy. The installer does not change lingering
or escalate privileges itself. If `systemctl --user` cannot connect to the
user manager, sign in normally or ask the machine administrator to provision
it; do not install as root as a workaround. Actual startup must be verified
on the target machine.

## Service management

```sh
systemctl --user status gobshite.service gobshite-xbot.service
journalctl --user -u gobshite.service -u gobshite-xbot.service -f
systemctl --user restart gobshite.service
systemctl --user restart gobshite-xbot.service
systemctl --user stop gobshite-xbot.service gobshite.service
systemctl --user start gobshite.service gobshite-xbot.service
systemctl --user disable --now gobshite-xbot.service gobshite.service
```

To use the existing authenticated CLI from your shell without copying the token:

```sh
config="${XDG_CONFIG_HOME:-$HOME/.config}/gobshite"
export GOBSHITE_API_TOKEN="$(cat "$config/api-token")"
.venv/bin/gobshite daemon-status --port 8765 # use the port in rest.json
unset GOBSHITE_API_TOKEN
```

Under systemd, use `systemctl` to manage processes, not `daemon-start`. REST
shutdown allows up to 300 seconds for active work to finish before systemd
may forcibly terminate remaining processes. For lengthy training, drain the
queue first or set a larger `TimeoutStopSec` in a systemd drop-in. The bot stops
first when both units are stopped. An interrupted public send is handled by
the bot's existing uncertain-send journal and must not be automatically retried.
Failure restarts are bounded and use backoff; the bot does not restart the model
service on API failure. If a service reaches its start limit, inspect the logs,
fix the problem and use `systemctl --user reset-failed UNIT` before starting it.

Re-running the installer updates only its managed unit files and preserves
existing JSON, token files and journals. If its executable changes, explicitly
restart the services after the update. To uninstall, disable both units using
the command above, remove only the two managed unit files, and run
`systemctl --user daemon-reload`. Keep state and credentials unless you have
explicitly decided to delete them. No destructive uninstall is automated.

## Verification

Linux tests exercise idempotent unit generation, private permissions, explicit
X read/live gates, preservation of operator settings, service relationships,
`systemd-analyze verify`, and authenticated readiness over a real local HTTP
server. Actual boot with lingering, pretrained-model inference, CUDA and live
X API access require qualification on the target machine. This is a supervised
local deployment, not a production Internet-facing service.

## Optional trusted LAN listener

By default the service still listens only at `127.0.0.1`. To enable the same
authenticated API on a private IPv4 interface, set these additional keys in
`rest.json` (keep the other settings):

```json
"lan_address": "192.168.1.42",
"lan_subnet": "192.168.1.0/24"
```

Replace the example address with an actual address assigned to the Linux host.
The subnet is the allowed source-address range, not a bind address; it defaults
to the interface's /24. Use a fixed DHCP reservation or static LAN address.
`systemctl --user restart gobshite` applies the settings; the X worker retains
its localhost connection. Old JSON files without these keys remain valid.
The foreground and detached CLI accept `--lan-address` and `--lan-subnet`.
Two separate listeners share one authenticated job service. No wildcard/public
binding or forwarded-client headers are accepted. Native clients must use the
literal listener address; `DaemonClient(host="192.168.1.42", ...)` is supported.

**Security:** this is plaintext HTTP with a full-operator bearer token, not a
public or multi-tenant service. Limit access with the host firewall to trusted
LAN clients (e.g. `sudo ufw allow from 192.168.1.0/24 to 192.168.1.42 port 8765 proto tcp`
if UFW is your existing firewall). Never forward this port through your router.
On a shared or untrusted network, leave LAN mode disabled and use an SSH tunnel
(`ssh -N -L 8765:127.0.0.1:8765 user@192.168.1.42`) or an appropriately secured
VPN instead. The bot's existing token remains private on the host; only share
its local REST API token with trusted operators, using a secure transfer.


## Installation doctor and regional research plan

After updating the checkout and reinstalling its entry points into the existing
environment (e.g. `.venv/bin/python -m pip install --no-deps -e .`):

```sh
.venv/bin/gobshite-doctor
.venv/bin/gobshite-doctor --repair
.venv/bin/gobshite-doctor --repair --enable-rest
.venv/bin/gobshite-research-plan --limit 20
```

The first command reports private token/config validity, workspace space,
dependency discoverability, systemd user-unit state, authenticated worker
readiness, regional collection status and failing watches. It also ranks the
ten least-covered research targets using enabled watches where available.
It does not load models or contact external publishers or X. A missing optional
dependency is not a failure, nor is an intentionally disabled X service.
Dependency discoverability is not proof of runtime or GPU qualification.

Repair can prepare a missing configured workspace, create a missing managed
REST unit and start an inactive enabled REST service after checking the local
port. The additional --enable-rest flag explicitly permits enabling the REST
service. It does not restart a running daemon, overwrite existing units,
rotate credentials, activate X or publisher watches, install dependencies,
change permissions on existing files, or delete state. Review JSON checks
and rerun the read-only doctor after repairs. For missing initial configuration
use the existing installer; for an unmanaged service, repair it manually.
The doctor exits nonzero on errors. Service status is not model qualification.

The offline research planner lists all 79 dialect targets, ordered by candidate
publisher coverage, with unmonitored source IDs and four search queries per
target (radio/podcasts, local news, oral histories, slang corpora). The doctor
adds live watch coverage when reachable. These are research leads, not
confirmed dialect attribution, new automatically acquired sources or training
permission. No web searches are automatically performed by this milestone.


### Start public publisher discovery with uv

The managed REST launcher now defaults to the private config directory's
`regional-feeds.json` unless an explicit GOBSHITE_REGIONAL_FEEDS override is set.
After updating, restart the service only when its work queue is idle.

```sh
uv sync --extra local --extra asr --extra acoustic --extra hosted
systemctl --user restart gobshite.service
uv run --no-sync gobshite-doctor --setup-collection
```

The last command previews catalogue-derived exact YouTube channel feed
candidates and any existing private approved inventory. Review publisher
ownership and permitted metadata access before approving the candidates.
To explicitly approve those reviewed candidates and enable discovery:

```sh
uv run --no-sync gobshite-doctor --apply-collection --approve-catalogue-feeds
uv run --no-sync gobshite-doctor
uv run --no-sync gobshite-doctor --json
```

To add other reviewed RSS/Atom feeds, edit the private regional-feeds.json
using the schema in regional-intake.md, then run --apply-collection alone.
Existing enabled watches are not duplicated; previously disabled watches
remain disabled unless --enable-existing is explicitly passed. If a previous
service environment override points at a different inventory, reconcile it
manually; the daemon independently checks the approved feed mapping.

This first setup workflow discovers feed candidates from exact publisher
channel URLs already present in the catalogue, not arbitrary websites or a
search engine. It collects publication metadata, not transcript or audio,
and does not enable personal social profiles, paid APIs, or training.
The compact doctor separately reports social watch activity and a bounded
publication count. ASR model availability still requires qualification.
Missing optional dependencies are reported; use uv sync with the chosen
extras to install them explicitly. No dependency installs are automatic.
