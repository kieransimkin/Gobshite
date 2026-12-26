# Corpus review and multi-teacher experiments (M3)

The Gobshite desktop review workstation and CLI work entirely offline with a local SQLite journal. They do not load models, contact a teacher, resolve provider credentials, publish data, or train on approval. The journal contains original text, candidate outputs, reviewer names, rights evidence and review history: keep it on a private local filesystem. Protect the exports in the same way.

![Running Gobshite review workstation showing the Brighton town-boy demonstration queue](screenshots/reviewer.png)

The screenshot is from a running Tk 8.6 application on Linux/Xvfb, using the bundled original demonstration records (not a mock-up or trained model output). Native appearance may vary on Windows and macOS; the desktop test was run on Linux only.

## Try the workstation without an AI model

From the project checkout, install the core package in the repository's own environment (`python -m pip install -e .`). Tkinter is provided by typical Windows and macOS Python installers; Linux distributions may require their matching system Tk package (for example, `python3-tk`). Use a graphical desktop or a configured WSL GUI display. The core CLI has no Tk dependency; it imports Tk only when launching the workstation. A 1320 × 890 or larger display area is recommended.

```sh
gobshite review-init runs/review.sqlite
gobshite review-import runs/review.sqlite examples/review-demo.jsonl
gobshite review-gui runs/review.sqlite
```

There are 12 original demonstration candidates across four source/style groups (Brighton town-boy, East End Cockney, Scouse and Shakespearean-inspired). Some are deliberately unfaithful. These are illustrative, not independently authenticated regional speech or qualified training examples. Importing reinitialises every candidate's review status to **pending** even if an incoming file claims approval. This also applies to the bundled M0 seed if imported. Reimporting the same candidate skips it without changing its current decision.

For all 45 M2 contrast records, run `gobshite regional-seed` and save the UTF-8 output to a JSONL file, then use `review-import`. The candidate group key includes the exact source and every normalised style field. A group may have only one candidate; generate or import more alternatives with the exact same source/style to enable comparisons. The normalized source ID, used for splitting, intentionally groups even case/whitespace variants.

## Generate matching alternatives with multiple teachers

1. Create a balanced matrix from rights-cleared source texts with `regional-plan`; split large matrices explicitly (up to 1,000 input rows per ensemble).
2. Copy `examples/teachers.example.json` to a private configuration file. Replace its placeholder with an explicit model ID and verify model availability, source disclosure permission, output training rights and potential billing. Do not add credentials to the file; use FlowProviders' approved credential mechanism. An optional local adapter/revision/quantization setting is available only for local teachers. Pin a known revision for qualification.
3. Freeze one existing M1 batch journal per teacher. Every teacher receives the same source/style rows and candidate count. The total job limit is checked before allocating journals. No provider calls or credentials are involved during planning.

```sh
gobshite regional-plan examples/sources.jsonl runs/priority.jsonl --dialect brighton-town-boy --dialect east-end-cockney
gobshite ensemble-plan runs/priority.jsonl runs/teachers.json runs/ensemble --candidates 2 --max-jobs 100
```

Only plan with a completed configuration, not an unresolved placeholder. Inspect the manifest and each journal's `batch-status`. The manifest is written last; absence means planning did not complete. The plan is an upper bound on submissions, **not** a price guarantee. Identical frozen requests within a journal collapse. Two journals with different teacher configurations intentionally produce contrasting candidates. Run each journal separately with its own approved cap. For example, after checking the selected teacher and its rights/budget:

```sh
gobshite batch-run runs/ensemble/teacher-01.sqlite --max-calls 2 --download
gobshite batch-run runs/ensemble/teacher-02.sqlite --max-calls 2 --allow-hosted
gobshite batch-export runs/ensemble/teacher-01.sqlite runs/local-candidates.jsonl
gobshite batch-export runs/ensemble/teacher-02.sqlite runs/hosted-candidates.jsonl
gobshite review-import runs/review.sqlite runs/local-candidates.jsonl
gobshite review-import runs/review.sqlite runs/hosted-candidates.jsonl
```

The local `--download` flag is an explicit model-download authorization; omit it for cached weights. Hosted calls use FlowProviders and require `--allow-hosted` each invocation. Failed or uncertain claims are not automatically retried. To import a later snapshot of the same batch, export to a new filename; duplicate candidates are skipped. The output licence does not automatically follow from a source text's licence, free quota or hosted access.

## Review and prefer

- Choose any of the 79 dialect profiles, an era and review status. East End Cockney and Brighton town-boy have one-click priority queues. The queue is a filtered snapshot; click Refresh to update it, especially after reviews or concurrent imports.
- Inspect the read-only source and two alternatives. The candidate order is pseudorandom and stable for the selected seed; teacher identity is hidden by default. Use the candidate selectors to compare other alternatives in the group. Full style / checks displays every style setting and structural validation for the current edit without exposing teacher identity. Reveal provenance separately for the rights check. This is not a double-blind scientific experiment: text or metadata can indirectly reveal a teacher.
- Edit the selected rewrite, identify the reviewer and record rights evidence. Confirm all three manual checks: meaning/facts, dialect/era, and requested style/humour (including serious neutral variants). Approve the selected edit. Approval requires deterministic validation too; rejecting does not require the candidate to pass validation. Reject original explicitly with a reason (e.g. changed facts, anachronism, stereotyped dialect or lazy profanity). Unapproved edits are not saved; refreshing, selecting another group or saving a review reloads text from the journal. Save one edit at a time.
- Original/public-domain material requires a rights assertion with evidence. Synthetic teacher output may be approved only as `licensed-for-training` with evidence, and its nested source provenance must establish training rights. These are operator declarations; the application is not a legal or native-speaker verifier. Rejections can remain `unverified`; such outputs cannot become DPO negatives.
- Once both alternatives have current decisions, record A over B or B over A with a reviewer and a reason. The preferred output must be approved, the other can be approved or rejected, and both need explicit training rights. They must have identical exact source and complete style settings, with distinct outputs. A rejected output remains excluded from SFT. Preference decisions never automatically approve any candidate. A later edit/rejection creates a new immutable decision revision and supersedes comparisons that depended on the old revision. Refresh and re-label if appropriate.

The CLI equivalents are `review-list`, `review-decide`, `review-prefer`, `review-status` and `review-export`. `review-list` shows full private records and their current revision IDs. For a first decision omit `--expected-revision`; for a later decision supply the current integer revision. Concurrent changes fail rather than overwrite another review. See each command's `--help` for exact flags.

## Export a joint SFT and preference dataset

```sh
gobshite review-status runs/review.sqlite
gobshite review-export runs/review.sqlite runs/training-v1 --seed 42 --eval-fraction 0.2
```

The export takes a consistent snapshot, needs at least two distinct approved normalized sources, and refuses to overwrite an existing directory. A complete export contains:

| File | Contents |
|---|---|
| `approved.jsonl` | Current approved rewrites with source, style, validation, provenance and human review |
| `preferences.jsonl` | Current explicit chosen/rejected pairs and both outputs' provenance |
| `train.jsonl`, `eval.jsonl` | SFT prompt/completion rows from approved records only |
| `dpo-train.jsonl`, `dpo-eval.jsonl` | Conversational prompt/chosen/rejected rows using the same source assignment as SFT |
| `manifest.jsonl` | Counts, source-to-split assignment, seed and limitations; written last |

Identical preference text pairs deduplicate; contradictory active labels for the same text pair stop export instead of training against one another. Superseded preferences remain in the journal but not in exports. Empty DPO splits are valid as snapshots, not sufficient to train a DPO model. A directory without its manifest is incomplete and must not be used. Treat the manifest and files as a versioned set; do not combine independently prepared splits. Adding new sources may change assignments in a new export; freeze an independent evaluation set before running experiments. M6 links exact IDs, explicit source families and lexical near-duplicates before joint splitting. Semantic paraphrases still need manual family labels, teacher terms verification, native-speaker review, and independently authored evaluation examples. See [corpus construction](corpus-construction.md).

Use the existing local SFT command with `train.jsonl` and `eval.jsonl` after GPU qualification. The M4 `train-dpo` runner accepts the completed joint export and a completed SFT run whose train/eval hashes match. Export manifest version 2 additionally hashes every dataset file. See [M4 training](model-training.md). No hosted calls or pretrained GPU training were performed during the offline implementation checks.
