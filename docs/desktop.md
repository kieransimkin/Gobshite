# Creative workbench and local integrations (M5)

The desktop is a local, single-model-session UI, separate from the blinded
corpus reviewer. There are no Gobshite trained weights shipped. The screenshots
below show the running Tk application using fixed, original test fixtures, **not**
actual model-generated rewrites or verified linguistic accuracy.

## Desktop

Install the core package, Python Tk support (on Linux this may be a separate
system package), and the optional compatible local model dependencies.

```sh
python -m pip install -e ".[local]"
gobshite desktop
```

![Voice controls and two alternatives](screenshots/workbench.png)

Choose one of 79 editorial dialects, any historical preset or compatible year,
register and authenticity mode. Secondary era/dialect choices require `fusion`.
Quick presets change the target without resetting the ten comedy sliders.
Open or paste source text, select 1–8 alternatives and click **Gobshite it!**.
The model loads lazily on a worker thread; later requests reuse it until settings
change or you unload it. The source and style snapshot travel with the results.
Inspect every candidate including failures, copy or explicitly save a rewrite,
and view the captured source/settings. Saving is a normal local file-dialog
operation, not an automatic rewrite of the original. The UI remains responsive
while inference runs; there is no mid-generation cancellation yet. Close or
unload after the request finishes. A model may still consume GPU memory while
cached; do not start another heavy workload without checking available memory.

![Local model controls](screenshots/workbench-model.png)

The default GUI settings select Qwen3-4B and 4-bit CUDA. Choose a smaller causal
or FLAN-T5 model from the registry, or a local Hugging Face directory; turn off
4-bit for FLAN-T5. Downloads are disabled unless explicitly selected and confirmed.
Choose a local PEFT adapter directory, completed training run or a Gobshite export.
Hub adapters require the correct base ID and a pinned revision. The export
selector checks the complete local manifest inventory and file hashes, and
checks them again when loading a new model session. This detects accidental
changes, not maliciously replaced manifests; use trusted local artifacts only.
The session does not rehash loaded weights each request; unload before changing
files. Merged HF exports use their local model directory, not a hidden base-model
fallback. Hardware, model suitability, actual weight loading and quality still
require qualification on the intended machine. Do not enable downloads for an
untrusted model; remote custom code is disabled by the underlying runtime.

**Queue for review** explicitly stores the original snapshot and every alternative
in a new or existing local SQLite review journal. They are all pending with
unverified rights. Launch `gobshite review-gui JOURNAL` to edit, review, and record
comparative preferences. No creative output is automatically approved or used for
training. Keep these journals private: they contain the source and rewrites.

## Lyrics and rap

![Lyric-mode structural and approximate prosody diagnostics](screenshots/workbench-lyrics.png)

Lyric mode forces paragraph, line, stanza and section-label preservation and asks
for syllable and rhyme-scheme preservation. Section labels such as `[Verse]` and
`[Chorus]` must remain in place. The diagnostics compare line syllable estimates
and, when evidence is available, source rhyme pairs and stress strings. A PASS
means structural validation passed; it is not a declaration of metric, semantic,
historical or dialect accuracy. Spelling estimates can be wrong for elisions,
acronyms, names, historical words or any regional pronunciation. No spelling-based
rhyme guess is treated as a phonetic fact. A spoken or sung review is essential.

Provide a locally curated JSON dictionary keyed by spelling, with `syllables`,
optional phonetic `rhyme` (consistent rhyme class), and optional `stress` (one
0/1/2 digit per syllable). The readings are user-supplied and are not automatically
verified for the selected accent. The example is illustrative RP-like annotation,
not a universal British pronunciation dictionary. Unknown rhyme/stress remains null.

```sh
gobshite prosody --file original.txt --output-file rewrite.txt --pronunciations examples/pronunciations.json
```

## Batch mode

```sh
gobshite rewrite-batch examples/creative-batch.jsonl runs/creative-output.jsonl --model google/flan-t5-base --max-jobs 10
```

Requires the selected model already cached unless `--download` is explicitly
provided. Input rows contain `source`, optional `style`, `lyrics`, `candidates`.
Output retains source, style, resolved model identity, alternatives, validation and
optional prosody. All requests are preflighted before loading a model; one session
is reused. Publication is atomic and no-clobber; if any generation fails no final
file is published. This is an interactive-size **local-only** batch (maximum 1,000
candidate jobs, 20,000 source characters per row, 8 alternatives per row), not the
resumable teacher journal. Token budget/context can be more restrictive. No output
is approved for training.

## Native API (v1)

The server binds **only 127.0.0.1**. It is not an internet-facing service. Configure
a randomly generated secret of at least 32 ASCII characters in the environment
before starting; keep it out of logs and Git. Do not port-forward, tunnel or put it
behind a reverse proxy. Native clients require the literal loopback Host header
and bearer token. Browser Origin headers are rejected; CORS is not supported.
The server serializes generation; health checks wait behind active requests.
There is a request-body cap (256 KiB), source and candidate limits, no request
logging, no client-side model selection, no hosted provider dispatch, no automatic
persistence, and no silent model downloads. Configure the model at server startup.

PowerShell:

```powershell
$env:GOBSHITE_API_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
gobshite serve --model google/flan-t5-base --port 8765
```

POSIX shell:

```sh
export GOBSHITE_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
gobshite serve --model google/flan-t5-base --port 8765
```

Pass the same token securely to the client process. A local client can call
`GET /health` and `POST /v1/rewrite` with JSON `source`, `style`, `lyrics`,
`candidates`. See `examples/local_client.py` for an executable stdlib example.
HTTP 200 contains all candidates, including validation failures; invalid payloads
are 400, unauthorized 401, forbidden 403, oversized 413, wrong media 415, local
model failure 500. The client must inspect each result's `validation.passed` and
must not equate it with semantic accuracy. The API never chooses paid services.
External teacher generation continues through the existing FlowProviders path.

## Screenshot and test evidence

```sh
xvfb-run -a -s '-screen 0 1600x1000x24' python scripts/capture_workbench.py
xvfb-run -a python -m pytest
```

Screenshot script requires optional Pillow/X11 support, not part of runtime.
The test suite exercises model-session reuse with a fixture backend, lyric
annotations and unknowns, verified manifest/adapter checks, HTTP authorization,
request limits, batch output and review import. Linux Xvfb exercises actual Tk;
Windows desktop, large real model inference, GPU training, actual exported weight
reload and DanceFlow/Potbot application integration are still outstanding.
