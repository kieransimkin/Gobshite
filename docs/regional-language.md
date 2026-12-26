# Regional language and historical evidence (M2)

Gobshite supports **79 explicit selectable speech/style targets** across the UK.
These are editorial targets, not an exhaustive scientific dialect taxonomy.
Neighbouring dialects and sociolects overlap. A target can be used immediately
for prompted generation; that does not mean it has been trained or validated by
local speakers. `gobshite dialects` exposes each target's region, description,
review status, priority, lexical coverage and evidence count. All profiles
currently await native-speaker review; zero entries are reported as zero rather
than silently presented as local evidence.

## Priority voices

`east-end-cockney` and the backwards-compatible `cockney` preset are distinct
from Estuary English, modern London MLE and other London English targets.
The lexicon includes referenced rhyming-slang expressions and their shortened
forms; don't force them into every sentence. Dialect is not a measure of IQ.

`brighton-town-boy` is a creative, modern urban Brighton target requested by the
project owner, not a formal dialect classification. It favours natural southern
coastal colloquial conversation and dry banter, without assuming every speaker
uses London slang, rural Sussex words, or particular class/ethnic markers.
Illustrative cues are not asserted to be unique to Brighton. A local-history
reference discusses *twitten*, including disagreement over its usage in Brighton;
this is not evidence of contemporary youth usage. Keep `brighton`, `sussex`,
`estuary`, `mle` and `brighton-town-boy` separate. Collect volunteered, permissioned
local speech and contemporary phrase/sense judgements; preserve speaker anonymity
and record time/place at a non-identifying granularity. Native review should
include natural grammar, shared vocabulary and whether an expression is actually
used locally, not just whether it sounds "British".

```sh
gobshite dialects
gobshite prompt --style examples/brighton-town-boy.json --text "The software is unreliable."
gobshite prompt --style examples/east-end-cockney.json --text "The software is unreliable."
gobshite lexicon --dialect east-end-cockney
gobshite lexicon --dialect brighton-town-boy
gobshite lexicon --era georgian --year 1811 --authenticity strict
gobshite lexicon-sources
```

A regional profile is independent of era, register, phonetic spelling and
comedy intensity. Older eras paired with a contemporary urban target are
creative stylisations unless actually supported by evidence; Scots varieties
require linguistic competence, not just phonetic English spellings. `fusion`
remains available for deliberate mixing. No implicit historical claims.

## Evidence pack contract

The local version 1 JSON pack has `sources` (stable ID -> source metadata) and
`entries` (individual senses with region/era labels). Source rights are `original`,
`public-domain`, `licensed-for-training`, or `reference-only`. Reference-only
material is used as a pointer to evidence and for original, independently
paraphrased lexical facts; it is not a licence to copy or train on a corpus.
Do not scrape dictionaries, modern editions, archives or recordings without
checking their licences. A rights field is an operator assertion, not an
automatic legal determination. Original or permissioned offline observations
can have a null URL and an identifying non-private edition/entry locator.

`status`: `illustrative` (suggestion), `invented` (creative construction),
`referenced` (has a source, but no necessary dated evidence), or `attested`
(has at least one dated observation). An observation records source ID, locator,
start/end and evidence kind; a dictionary edition date or approximate play
composition date is not the word's earliest or latest use. Neither continued
usage nor exclusive geography follows from an observation. Optional `not_before`
is a conservative lower compatibility bound with a source; it is not a claim
of first attestation. The original `first_attested`/`last_attested` placeholders
are null. The schema deliberately rejects unsupported non-null first/last claims.

The first pack uses original illustrative vocabulary and modest, manually
curated lexical evidence from the original *King Lear*, the 1811 Grose dictionary,
London Museum/Open University, Sussex/Brighton local history, Liverpool University
Press, VisitScotland and the Ulster-Scots Agency. Source IDs and locators are in
the data. No bulk proprietary text, modern dictionary entries, audio or
transcripts have been imported. See the source registry for references and rights.

`strict` retrieval requires exact dialect and compatible era plus a dated
observation overlapping the requested year/range. It intentionally excludes
undated and neighbouring-regional cues. A source-observation date is not a
certification that a model can recreate that era. In strict mode validation
reports introduced known expressions lacking compatible evidence or potentially
anachronistic. The audit is surface-form matching, not word-sense disambiguation;
unknown phrases, grammatical errors and anachronisms may escape it. Existing
source words are not treated as newly introduced. Warnings require review and
are not hard rejections of an otherwise faithful source transformation.

Import a curated extension without making a network request. Use the following
schema as an illustrative template, replacing the placeholder data with verified
facts or original material; do not present invented observations as genuine.

```json
{
  "version": 1,
  "sources": {
    "local-notes": {
      "title": "Permissioned local vocabulary notes",
      "url": null,
      "rights": "licensed-for-training",
      "note": "Record permission scope and version locally; no personal identifiers."
    }
  },
  "entries": [
    {
      "expression": "example phrase",
      "meaning": "illustrative meaning",
      "dialects": ["brighton-town-boy"],
      "eras": ["contemporary"],
      "registers": ["street-pub"],
      "vulgarity": 0,
      "status": "illustrative",
      "sources": [],
      "observations": []
    }
  ]
}
```

```sh
gobshite lexicon-import my-reviewed-extension.json runs/lexicon-v2.json
export GOBSHITE_LEXICON_PACK=runs/lexicon-v2.json
```

In PowerShell: `$env:GOBSHITE_LEXICON_PACK = 'runs/lexicon-v2.json'`. The import
validates sources/rights, dialects, date ranges, evidence status and duplicate
senses; conflicts fail rather than overwrite. Output is an atomic no-clobber
merged pack. To switch back to bundled data, unset the environment variable.
Use a fixed reviewed pack revision for planning, execution, preparation and
evaluation; record its SHA-256 alongside results. The M1 batch journal freezes
actual prompts, but later audits/training prompt construction read the active
pack. The pack must therefore not change mid-experiment.

## Coverage-balanced teacher generation

`regional-plan` builds a complete source × dialect × era × comedy-level matrix
without inference. Defaults: every target, contemporary era and three levels
(neutral, playful, crude). Neutral examples isolate dialect from humour. The
plan requires rights for every source and rejects matrices over 1,000 rows;
split deliberately rather than silently omit dialects. Exact duplicate sources
collapse; conflicting normalised source IDs are rejected.

```sh
gobshite regional-plan examples/sources.jsonl runs/regional-plan.jsonl
gobshite batch-plan runs/regional-plan.jsonl runs/regional.sqlite --limit 1000 --backend flowproviders --provider YOUR_PROVIDER --model YOUR_APPROVED_MODEL
gobshite batch-status runs/regional.sqlite
```

For higher-priority extra coverage, generate separate batches using more diverse
original source texts and `--dialect east-end-cockney --dialect brighton-town-boy`.
Use `--era` or `--level` repeatedly to select subsets. Each target is represented
in the matrix, but model quality and actual native-speaker representativeness
remain to be measured. Use M1 explicit hosted-call authorization and call caps;
no calls are made by the planner. All teacher outputs are pending review. Track
per-profile approval rates, source counts and common errors, and target gaps
rather than using overall accuracy to hide poor smaller-region performance.

`gobshite regional-seed` emits 45 original pending contrast rows. These focus on
Cockney and Brighton town-boy with additional major-family contrasts. They are
illustrative and not native-certified; no new regional seed is approved for
training automatically. The 49 original M0 pipeline smoke pairs remain unchanged.
Preserve all variants of each source in one split. Increase context length if
new profile/evidence hints exceed the real tokenizer's budget; no truncation.

## M6 expanded suggestions

The new evidence pack adds independently paraphrased headwords from Grose (1811)
and the verified 1860 second edition of [Hotten](https://www.gutenberg.org/cache/epub/47018/pg47018-images.html),
including London rhyming-slang glossary entries. Dated observations refer to the
particular edition, not first use; London historical street cant is not evidence
of exclusive East End usage. Shared southern/other contemporary cues now cover
all 79 profiles, labelled illustrative (or invented), not authenticated dialect
features. Twelve profiles have sourced entries. See [corpus construction](corpus-construction.md).
