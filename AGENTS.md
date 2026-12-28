# Project contribution rules

- Preserve meaning, facts, negation, chronology and structure; never conflate dialect with stupidity. Clearly label invented language and unverified historical claims.
- Any new UI feature or UI change must include at least a screenshot, ideally a screen-recorded video demonstration. Do not claim UI functionality without evidence.
- All external hosted model services go through FlowProviders, with explicit model/provider, authorization, no silent billing/fallback and no secret logging. Use only approved/licensed data. No automatic publication or training on unreviewed outputs.
- Keep core runtime dependency-light and offline by default. Optional heavyweight runtimes belong in extras. No implicit model downloads, GPU-driver installs, global Git changes or privilege escalation.
- Preserve LF text and CRLF batch scripts via .gitattributes. Keep patches, releases and unrelated changes separate. Tests use dedicated owned scratch trees; never delete a shared temp parent, grant broad ACLs or change global environment. Close child writers before cleanup. Prefer destination-local atomic writes. Exercise Windows/Linux/macOS and Unicode/space paths.
- Run `python -m pytest`, `python scripts/check_checkout.py` and packaging checks before release. Separate offline mocked tests from GPU qualification and live service results. Document actual command, environment, logs and known limitations. Do not invent passing CI runs.
- Do not commit weights, caches, generated training datasets, secrets, credentials or transient results. Use reviewable patches, explicit migrations and versioned configuration.
- Preserve user modifications and do not publish repositories/releases or push branches unless explicitly authorized.


## Observable long-running operations

- Announce remote-host operations, model loads/downloads/inference, heavy CPU/GPU work, subprocesses and disk-intensive scans/copies/hashes before starting. Provide elapsed-time heartbeats during indeterminate waits and actual counts when available; never invent percentages or claim completion prematurely.
- Keep CLI progress on stderr and structured stdout protocol-only; retain job IDs, existing callbacks, bounded retries, timeouts and cancellation. GUI workers must keep the UI responsive and safely marshal progress. Never expose private text, credentials, signed URLs or raw sensitive provider errors. Do not add billable retries or implicit downloads for diagnostics.
- Separate synthetic contract checks from actual model qualification. Held-out transcription evaluation must preserve reference independence, exact source/model/receipt bindings and explicit rights, report incomplete coverage, and never authorize training automatically.
- Keep radio transcript review and import local-only. Explicitly exclude held-out audio and attest source/speaker-group independence. Preserve the original ASR hypothesis and receipt identity; human corrections require confirmed whole-clip attribution, exact-source active training rights and an existing certification. Import to the ordinary pending registry, never to approved training data. Do not attach ASR timestamps to corrected words. Include new local-only commands in the daemon CLI inventory exclusion test.
- Refresh private review queues into a new manifest only, preserving every previous human decision and exact input bindings. Never silently drop a missing prior receipt or reapprove a changed plan.
- New radio ASR plans must be immutable and source-bound, exclude held-out and previously planned audio, and require separately documented transcription/retention permission. A capture-plan grant is scoped to its exact bytes and verified programme window; monitoring timestamps alone do not establish programme permission. Never activate or rotate an existing schedule silently.
- Collection-side review discovery is host-opt-in, read-only and bounded. Publish local counts and elapsed progress only; never expose private transcripts through remote jobs or mutate human review files, create grants, import samples or start training during discovery. Keep all protected input trees separate from the status writer.
