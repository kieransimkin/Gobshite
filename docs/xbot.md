# Gobshite on X — user-invoked answers

Gobshite's X worker is an optional client of the authenticated loopback REST
service. It does not host a second model, use keyword search, follow users,
like posts, send DMs, mention unrelated users, or submit public requests to
training. It only answers explicit mentions of its own public account.

## Interaction

Use the account's actual handle (the examples assume `@Gobshite`):

- `@Gobshite This plan is complicated.` transforms the supplied text.
- Reply to a post with just `@Gobshite` to transform that immediate parent.
- If a summon includes its own message **and** replies to a post, the message
  wins. Parent text is never concatenated with the supplied message.
- A bare tag without a readable public parent is ignored. Quote posts and
  entire conversation histories are not used as substitute parents.
- `@Gobshite STOP` opts the requesting account out; `@Gobshite START` opts it
  back in. These commands don't generate posts.

The result is posted as one threaded reply to the **summoning post** with its
requester's handle. The parent author and other known mentioned participants
are excluded from implicit reply mentions; generated handles are not allowed.
Other handles in the source are converted to ordinary non-clickable text.

The worker randomly selects a dialect from all 79 Gobshite targets, an era
from the existing catalogue (weighted towards contemporary speech) and one
of six independent settings profiles: `pub-banter`, `absurdist`,
`rhyming-rascal`, `deadpan`, `filthy-figurative` and `polite-pillock`.
The selected style and job ID are persisted before attempting a post. All
historical combinations are period-inspired, not historically certified.
Use repeatable `--dialect`, `--era` and `--profile` options on `run` to restrict
the pools, e.g. for initial testing of Brighton and East End Cockney.

The daemon produces three candidates with the same randomly chosen style;
the worker selects the first fitting candidate that passes structural checks.
The result including the requester's handle must fit a conservative 280-character
weighted budget. It does not truncate, send a multi-post thread, or retry with
altered facts. Links, generated mentions, control/bidi characters, and posts
marked sensitive, withheld or non-public are excluded. These checks are not
semantic moderation or a guarantee of meaning preservation: the operator
must qualify public-output safety on the chosen model before enabling live
posting. Crude wordplay itself is not prohibited by this filter.

## X setup (operator-owned)

Review the current [X automation rules](https://help.x.com/en/rules-and-policies/x-automation)
and [automated account labels](https://help.x.com/en/using-x/automated-account-labels).
The user summons the answer service explicitly; X recognises intentional
mentions as opt-in. X's separate AI-reply provision still calls for prior
explicit written approval for AI reply bots, even with opt-in. Document the
requester's experience, one-response behaviour, filtering, no unsolicited
engagement and STOP/START opt-out when applying via the developer portal.
Enable the automated account label and associate the operator account.
The approval reference is an operator attestation, not independent verification
by Gobshite. Do not set it until approval exists.

1. Create or provision a dedicated public bot account and developer app in the
   [X Developer Console](https://console.x.com/). X also documents project-owned
   bot account provisioning in its [Bots API](https://docs.x.com/xdks/python/reference/clients/bots).
   This worker does not create accounts or mint/revoke tokens.
2. Configure OAuth 2.0 with `tweet.read`, `users.read`, `tweet.write` and
   `offline.access`. Register the exact loopback callback
   `http://localhost:8080/callback`. On Linux use Gobshite's built-in PKCE login
   described below. An app-only bearer token is not a substitute. Legacy static
   user-context tokens remain supported for other environments.
3. Choose the numeric account ID, a private journal path and a dedicated
   Gobshite daemon workspace. Do not use a person's normal account token.
4. Publish a clear account bio explaining the summons and STOP mechanism.
   Set the account's API spend limits and rate limits in the developer console.
   Preview mode still performs potentially billable X reads.

API contract references: [Get Mentions](https://docs.x.com/x-api/users/get-mentions),
[Get Post by ID](https://docs.x.com/x-api/posts/get-post-by-id),
[Create or Edit Post](https://docs.x.com/x-api/posts/create-post).
The default `post` read schema uses `post.fields` and documented expansions;
`--api-schema tweet` selects legacy `tweet.fields` and referenced-tweet names
for accounts using that schema. The write endpoint remains `/2/tweets`.
No browser scraping or API fallback is attempted.

## Run the daemon and the worker

Install the existing package into a virtual environment with the appropriate
local model runtime. Start Gobshite normally, selecting a **qualified** local
model and adapter. The worker uses the daemon's default model, not its own
model; see `gobshite daemon-start --help` and [daemon.md](daemon.md).
Keep `GOBSHITE_API_TOKEN` configured for both processes.

### Built-in Linux OAuth login (recommended)

Install the Linux services first. Stop the worker before login or credential
repair. Substitute the actual handle without `@`:

```sh
systemctl --user stop gobshite-xbot.service
.venv/bin/gobshite-xbot login --username Gobshite --headless --configure-service --allow-api-reads
.venv/bin/gobshite-xbot auth-status
./scripts/install-linux-services.sh --enable-xbot
```

The hidden prompts request your OAuth client ID and secret; `--public-client`
skips the secret for a native app. Headless mode prints the normal X
authorization URL and accepts the full callback URL in a hidden terminal
prompt (the browser may report a failed localhost connection; copy the URL).
Without `--headless`, a bounded loopback callback listener is used. For SSH,
use a local port forward or headless mode. PKCE and one-time state bind the
callback, and `/2/users/me` verifies the intended public account before saving.

Managed credentials are a private POSIX file `~/.config/gobshite/x-oauth.json`
(respecting XDG_CONFIG_HOME). It contains secrets; do not print or share it.
The worker renews tokens before expiry, atomically saves rotated refresh tokens,
and stops on an uncertain refresh rather than reusing a possibly spent token.
Use `auth-status` for redacted offline status. Re-login after an interrupted
refresh or revoked grant. Legacy token files are retained; an explicit managed
file and a legacy token must not both be selected. The login command does not
change live mode or bypass the approval gate. This is official OAuth plus the
X API; charges and app access requirements still apply. See
[X OAuth PKCE](https://docs.x.com/fundamentals/authentication/oauth-2-0/user-access-token).

Windows PowerShell example (substitute the real account ID and private path):

```powershell
# This file contains only the bot's OAuth access token; protect it with user ACLs.
$env:GOBSHITE_XBOT_ACCESS_TOKEN_FILE = "C:\Private\Gobshite\x-token.txt"
# Start the model daemon separately with your tested model configuration.
gobshite daemon-status
# Preview a single polling cycle. This can read X, but cannot post.
gobshite-xbot --account-id YOUR_NUMERIC_ID --state runs/xbot-preview.sqlite run --once --allow-api-reads
```

A first invocation sets a start time and deliberately ignores earlier history.
`run --once` submits jobs but might report `generating` before they finish;
run the same command again with the same journal to obtain the preview. Omit
`--once` for continuous polling. The default interval is 60 seconds. Review
the actual outputs and configure the model before live use.

Only after account setup, written approval and output qualification:

```powershell
$env:GOBSHITE_XBOT_APPROVAL_REFERENCE = "YOUR_ACTUAL_X_APPROVAL_REFERENCE"
gobshite-xbot --account-id YOUR_NUMERIC_ID --state runs/xbot-live.sqlite --live run --allow-api-reads
```

The approval reference and access token stay in the host environment/private
file. They are never sent to the Gobshite daemon or saved in its job database.
If a project-owned bot token does not support the required identity, mentions
or posting endpoints, stop and qualify an authorised token; no automatic
account or auth-type substitution is performed.

The managed [Linux startup installer](linux-services.md) creates both systemd
user units, common REST credentials and persistent per-account journals.
After configuring the account, run `./scripts/install-linux-services.sh --enable-xbot`.
Alternatively, use `examples/gobshite-xbot.service` as a systemd **user** service template on
Linux/WSL; edit the executable, account ID, environment file and journal paths.
For Windows, run the foreground worker under Task Scheduler at logon, using
the same venv executable and private environment provisioning. Do not put
secrets in command-line arguments or the Task Scheduler action. The worker
is separate from the daemon so an X error or service restart does not cause
the model daemon to reload or accept external inbound connections.

## Persistence and bounded work

One private live journal per bot account is mandatory. Preview and live modes
must use separate state files. A process-held advisory lock prevents two
workers using the same journal. Never delete/reinitialise a live journal just
to retry an interaction: a crash after sending may have produced a real post.

- Mention pagination completes before advancing the stored high-water ID.
  A truncated scan fails closed and retains the cursor.
- New visible STOP/START commands are handled before older pending answers.
- Stable daemon idempotency keys and persisted random settings avoid regenerating
  the same request after a restart or lost local HTTP response.
- A request in flight remains pending until its daemon job finishes. The
  source/parent is fetched again before sending; changed, missing or restricted
  content is discarded, not published from cached text.
- A send attempt is journalled before POST. If the outcome is unknown, mark it
  `uncertain` and do not retry; inspect the original X conversation manually.
  The optional API idempotency header is additional protection, not a guarantee.
- The default local cap is 25 send attempts per UTC day, 60 seconds per
  requester, five pending requests per poll, five mention pages, and maximum
  request age of 24 hours. Skipped over-budget interactions do not become
  delayed public replies. API errors with rate-limit headers extend the poll
  delay. Authentication/permission failures stop the worker. Preview reads,
  pending rechecks and per-request API calls can incur API charges; use the
  X console's spend controls. No automatic billing plan change is made.

Status and manual opt-out work even while the poller holds the journal lock:

```sh
gobshite-xbot --account-id YOUR_NUMERIC_ID --state runs/xbot-live.sqlite --live status
gobshite-xbot --account-id YOUR_NUMERIC_ID --state runs/xbot-live.sqlite --live opt-out REQUESTER_NUMERIC_ID
```

The bot journal stores identifiers, source hashes, job IDs, settings, state,
opt-outs and send receipts, not source text or generated text. The existing
Gobshite job service **does retain request/result text** in its private durable
workspace, and preview output contains draft text. Use a separate private
workspace, limit local log access and apply an operator retention/deletion
policy appropriate to X's developer agreement and data-protection rules.
No automatic erasure/compliance-stream synchronisation is implemented in this
patch. No training/review import is performed by the worker.

## Qualification

`python -m pytest tests/test_xbot.py` tests synthetic public posts and a real
loopback Gobshite HTTP server backed by a deterministic fixture recogniser.
Tests exercise both summons, original-vs-parent selection, opt-outs,
restart recovery, random settings, pagination, endpoint request construction,
length checks and the live approval gate. Fixture outputs are not proof of
pretrained model quality or live X access. Account provisioning, OAuth token
issuance/refresh, platform approval, real posting and actual model quality
are not tested or claimed by this implementation.
