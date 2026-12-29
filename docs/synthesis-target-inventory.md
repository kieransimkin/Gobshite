# Research-backed speech collection target inventory

The offline compiler bridges Gobshite's existing regional evidence pack to the
adaptive collection planner. It does not generate text-training examples, open
streams, download models or approve corpus clips.

```sh
uv run --no-sync python -m gobshite.synthesis_target_inventory --region north-east --region east-midlands --region yorkshire --pitch
```

The output is a reviewable JSON inventory with `linguistic_targets` in the exact
shape accepted by the collection plan's `adaptive` object, plus a separate evidence
map. Use `--targets-only` to emit just the object for the plan; preserve the complete
report privately alongside the pinned plan. Select the same canonical region names
as the collection plan, or leave duration-only targets for regions without evidence.
The compiler does not mutate the live plan or its recovery state.

Add `--phone-lexicon examples/regional-phone-lexicon.json --phone-word bath
--phone-word putt` for cross-regional comparison of the existing pronunciation
alternatives, or `--pack /private/reviewed-extension.json` for a separately curated
version-1 lexical pack. Each alternative is retained, not assigned categorically
to one region. Current phone targets detect a sequence within a word, not the
identity of the reference word. The report preserves that distinction. Generic
rise/fall targets are optional acoustic diversity hints rather than dialect traits.
The default target is five clips per feature; adjust with `--min-clips`.
If the scheduler's 32-per-region or 128-total cap would be exceeded, narrow the
selection; the compiler refuses to silently discard targets.

The compiler validates the bundled lexicon, the small supplemental reference
pack and optional local pack using the existing lexical evidence validator.
It selects only contemporary, referenced or attested entries attached to
explicitly regional profiles; illustrative, invented, creative-only and
historical-only entries are excluded. Undated references remain undated.
Explicit spelling variants are considered as separate match targets.
Stable IDs are derived from kind and token sequence, and duplicate forms
retain distinct source/sense evidence instead of inflating target counts.
The report records canonical pack/profile digests and the optional phone
lexicon byte digest. Missing regional lexical evidence is reported explicitly,
even when generic acoustic targets are present.

## Supplemental research leads

Thirteen lexical leads from six reference-only sources expand the target
inventory for Tyneside, Nottingham, Yorkshire and the West Midlands. These
are independently paraphrased lexical facts or short search forms, not
imported source transcripts, audio or a licensed speech dataset. The
supplemental pack is intentionally separate from the text-generation
lexicon. Its sources and per-entry locators are in
`src/gobshite/data/synthesis-lexical-leads.json`.

- Warren Maguire, [Geordie](https://wmaguire.ppls.ed.ac.uk/Geordie.html),
  University of Edinburgh: Tyneside vocabulary/constructions and variation.
- Newcastle University, [Geordie dictionary guide](https://belong.ncl.ac.uk/blog/geordie-dictionary-guide):
  student-facing vocabulary leads.
- Natalie Braber, [Nottingham Word Of The Week](https://nottinghamcityofliterature.com/blog/nottingham-tabs/):
  discussion of local lexical forms, including forms shared elsewhere.
- Nottingham Trent University, [Ay up me duck](https://www.ntu.ac.uk/studenthub/news/2025/01/ay-up-me-duck%2C-want-to-learn-about-the-local-nottingham-dialect):
  introductory local vocabulary.
- University of York, [Yorkshire Historical Dictionary: ginnel](https://yorkshiredictionary.york.ac.uk/words/ginnel):
  continuing usage and snicket comparison.
- Birmingham City University, [Birmingham dictionary](https://www.bcu.ac.uk/student-info/preparing-for-university/birmingham-dictionary):
  local colloquialisms in its language section.

Sources consulted 29 December 2026. These references do not establish
exclusive geography, current frequency, individual pronunciation or speaker
consent. Keep the evidence as research leads pending regional listener review.
Actual recordings still require their own active collection/retention grants
and independent synthesis-use rights. Matching an ASR form is not confirmation
of its intended meaning, regional identity or word boundary. Do not use the
inventory as an accent classifier or automatic corpus approval rule.

Run `python -m pytest tests/test_synthesis_target_inventory.py
tests/test_synthesis_target_inventory_bundled.py`. The compiler tests use
synthetic lexical and phone fixtures; the bundled test checks real pack
validation and CLI integration. No speech inference is performed.

For a balanced shortlist of existing regional audio publisher leads, use the
[non-commercial research source worklist](synthesis-source-worklist.md).
