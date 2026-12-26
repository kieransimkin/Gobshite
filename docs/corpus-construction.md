# Corpus construction (M6)

## What exists now

- **120 original AI-assisted source fixtures**, 10 each in 12 genres: engineering,
  everyday conversation, workplace, community, narrative, dialogue, explanation,
  instructions, notices, verse, criticism and multi-paragraph prose. The deck is
  distinct from the eight M4 benchmark sources. All text is fictional and made for
  this project, not transcribed from UK speakers or copied from a corpus.
- **144 original AI-assisted candidate rewrites** for 44 source/style target sets,
  including 12 Brighton/East End target sets with two distinct crude alternatives
  each. All 144 are pending and output training rights are unverified. 23 dialect
  profiles are represented in this starter contrast pack; the full plan covers 79.
- **176 lexical suggestions**, including 36 additional dated dictionary-edition
  observations (Grose 1811 and Hotten 1860) and 22 new illustrative/invented
  contemporary suggestions. All 79 targets have some suggested vocabulary; many
  are shared, non-exclusive cues rather than local evidence. Only 12 targets have
  sourced observations. No claim of native-speaker certification.

These are curated starter fixtures, not a bulk teacher-generated training dataset.
No model training, provider calls or corpus downloads have occurred in M6. Review
meaning, humour, dialect, era and legal rights before use. In particular,
AI-assisted output must not be approved merely because its source is original.
Historical rewrites are period-inspired, not translations of modern objects into
historically attested facts; retain modern referents when required for fidelity.

## Get the fixtures

```sh
gobshite corpus-sources > runs/sources.jsonl
gobshite corpus-seed > runs/m6-pending.jsonl
gobshite review-init runs/corpus-review.sqlite
gobshite review-import runs/corpus-review.sqlite runs/m6-pending.jsonl
gobshite review-gui runs/corpus-review.sqlite
```

Create `runs/` first (e.g. `mkdir -p runs` in POSIX shells or `New-Item -ItemType
Directory -Force runs` in PowerShell). Use UTF-8 redirection; in Windows
PowerShell 5 use `Out-File -Encoding utf8` (UTF-8 BOM is accepted). The review
interface requires an explicit reviewer and rights assertion for each approval.
For ChatGPT-assisted candidates, check your actual service terms for use of
outputs to train the intended model before declaring `licensed-for-training`.
This is not a determination that the service grants that permission.

## Default full corpus plan

```sh
gobshite corpus-plan runs/corpus-plan
```

| Axis | Request rows |
|---|---:|
| Contemporary: 79 targets × 16 independent sources × 3 levels | 3,792 |
| Historical/decade: 18 non-contemporary eras × 12 sources × 3 levels | 648 |
| Brighton + East End priority: 2 × 24 extra sources × 3 levels | 144 |
| Shakespearean/modern fusion: 7 regions × 8 sources × 3 levels | 168 |
| Independent technique on/off: 8 × 8 sources × 2 levels | 128 |
| **Total** | **4,880** |

Every contemporary target gets matched neutral/playful/crude requests. Brighton
and East End get 40 distinct contemporary sources each (120 requests each,
excluding fusion). General British is used for period presets, rather than
assuming a modern regional dialect existed unchanged in 500 AD. Explicit fusion
uses historical general British plus one contemporary target. Technique pairs
vary only one of stupidity, vulgarity, absurdity, metaphor, rhyme, alliteration,
invented words or simplification. Other controls are kept low, including
vulgarity zero when appropriate. Genres are sampled by deterministic round-robin,
then the plan is mixed across shards using a seed. A partial shard is not
necessarily perfectly balanced. Counts describe planned requests, not completed
inference or trainable examples.

The planner creates a fresh directory with `shard-NNNN.jsonl` files, each at
most 1,000 rows. The final manifest inventories SHA-256 hashes, coverage, source
and prompt environment hashes. A directory without the final manifest is not a
complete plan. Use a new directory for a changed plan/lexicon. No overwrite.

For a smaller pipeline trial:

```sh
gobshite corpus-plan runs/trial --per-dialect 1 --per-era 1 --priority-extra 1 --per-fusion 1 --per-technique 1 --max-rows 400
```

To plan a larger corpus, adjust the explicit quota flags (`--per-dialect`,
`--per-era`, `--priority-extra`, `--per-fusion`, `--per-technique`), `--max-rows`
(up to 50,000) and optionally use `--sources path/to/licensed-source-deck.jsonl`.
There must be enough distinct source families to fulfil the requested quotas;
technique pairs deliberately use disjoint source sets across technique axes. A
source deck contains `source`, `category`, `provenance` (`origin`, `rights`,
optional namespaced `source_family`, mandatory `rights_note` for non-original
sources), optional `source_id` and optional `style` limited to source-specific
register, protected terms and lyric/rhyme constraints. See `corpus-sources`.
Only permissioned/rights-reviewed texts should be added; the CLI checks fields,
not the underlying licence. It refuses duplicate or near-duplicate deck sources
and benchmark overlaps. For imported editions, keep source URLs, licences and
permission records in provenance; remove personal data before hosted calls.

## Prepare teacher journals without making calls

Create a local JSON array of teacher configurations using the M3
`examples/teachers.example.json` schema. Choose actual approved provider/model
IDs; the example placeholder is rejected. For two teachers, one candidate each,
the full plan needs at most 9,760 submissions. Set an explicit aggregate limit:

```sh
gobshite corpus-teachers runs/corpus-plan my-teachers.json runs/corpus-journals --max-jobs 9760
```

This freezes M1 journals per shard per teacher through the existing ensemble
planner. It rejects a changed lexicon, regional catalogue or system prompt;
keep the active pack fixed. No models are loaded, no secret is resolved, no
provider is called. A failed preparation leaves a visibly incomplete directory
without the root manifest: do not run its journals. Do not create another copy
of a partially executed plan without reconciling provider submissions first.
The cap is a count, **not a spending cap or promise of free quota**. Review
provider/output terms before execution. Each `batch-run` separately requires
explicit hosted consent and a small call cap; failed/inflight requests are not
retried. Run locally on the target hardware for local teachers.

```sh
gobshite batch-status runs/corpus-journals/shard-0001/teacher-01.sqlite
gobshite batch-run runs/corpus-journals/shard-0001/teacher-01.sqlite --max-calls 10 --allow-hosted
gobshite batch-export runs/corpus-journals/shard-0001/teacher-01.sqlite runs/shard1-teacher1.jsonl
gobshite review-import runs/corpus-review.sqlite runs/shard1-teacher1.jsonl
gobshite corpus-coverage runs/corpus-plan runs/corpus-review.sqlite
```

Omit `--allow-hosted` for local teachers; `--download` is separate permission.
Use `corpus-coverage` to see unique planned versus imported/approved request
coverage by dialect, era, genre, intensity and target axis. Alternative outputs
for the same source/style count once toward coverage; candidates not matching
this plan are counted separately. This is not an automatic humour score. Export
reviewed training pairs only using `review-export`; the earlier pipeline-smoke
seed is not a substitute for a rights-reviewed corpus.

## Split guard

New exports link exact source IDs, punctuation/Unicode-normalised token-identical
texts, explicit `provenance.source_family` labels and lexical near-duplicates
using 0.75 Jaccard similarity over combined word unigrams and bigrams (minimum six
words for fuzzy matching). Connected components remain intact across SFT/DPO
train/eval. Use a namespaced family label for known paraphrases, different
editions, translations and excerpts from one underlying passage. Clusters are
transitive; boilerplate may over-group. Short paraphrases, reordered claims and
semantically equivalent text with different words can still be missed; this
is a deterministic heuristic, not semantic deduplication. Benchmark overlap
uses the lexical guard independently. Existing manifests remain readable, but
training now rechecks lexical leakage; regenerate any failing split. New
review exports include `source_clusters`, algorithm and per-row cluster IDs.
Do not directly edit hashes or force split exceptions to pass.
