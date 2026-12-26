# Project contribution rules

- Preserve meaning, facts, negation, chronology and structure; never conflate dialect with stupidity. Clearly label invented language and unverified historical claims.
- Any new UI feature or UI change must include at least a screenshot, ideally a screen-recorded video demonstration. Do not claim UI functionality without evidence.
- All external hosted model services go through FlowProviders, with explicit model/provider, authorization, no silent billing/fallback and no secret logging. Use only approved/licensed data. No automatic publication or training on unreviewed outputs.
- Keep core runtime dependency-light and offline by default. Optional heavyweight runtimes belong in extras. No implicit model downloads, GPU-driver installs, global Git changes or privilege escalation.
- Preserve LF text and CRLF batch scripts via .gitattributes. Keep patches, releases and unrelated changes separate. Tests use dedicated owned scratch trees; never delete a shared temp parent, grant broad ACLs or change global environment. Close child writers before cleanup. Prefer destination-local atomic writes. Exercise Windows/Linux/macOS and Unicode/space paths.
- Run `python -m pytest`, `python scripts/check_checkout.py` and packaging checks before release. Separate offline mocked tests from GPU qualification and live service results. Document actual command, environment, logs and known limitations. Do not invent passing CI runs.
- Do not commit weights, caches, generated training datasets, secrets, credentials or transient results. Use reviewable patches, explicit migrations and versioned configuration.
- Preserve user modifications and do not publish repositories/releases or push branches unless explicitly authorized.
