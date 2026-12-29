# Contributing to Gobshite

Contributions should preserve the project's factual-fidelity, regional authenticity,
privacy and reproducibility requirements. Read [AGENTS.md](AGENTS.md) for the
full engineering and research rules; these apply equally to human and automated
contributions.

Keep changes focused and reviewable, preserve existing user modifications, and
document actual validation. Use the project's Python 3.12+ environment and run
the relevant regression tests; before release, run `python -m pytest`,
`python scripts/check_checkout.py` and the packaging checks. Distinguish offline
fixtures from live service, hardware and model qualification. Follow the existing
authorization and ownership boundaries: Gobshite collects, qualifies, reviews
and exports speech data, StemLab supplies reusable analysis, and SonicMoves
owns speech-synthesis model training and inference.

## Manuscript maintenance

The [living academic manuscript](docs/paper/manuscript.md) is maintained alongside
the software. Assess manuscript impact for every contribution. Research-relevant
changes must update the appropriate paper sections and supporting records in
the **same pull request**, rather than waiting until submission or a release.

| Change | Expected research documentation |
| --- | --- |
| Research question, hypothesis, method, algorithm, collection or annotation policy | Update the relevant manuscript sections and describe the change and limitations. |
| New or revised source, dataset, paper, model or publisher evidence | Update the [bibliography and source register](docs/paper/references.md); cite relevant claims in the manuscript. |
| Training, evaluation, benchmark, calibration, or collection experiment | Update the [experimental evidence register](docs/paper/evidence.md), including failed, blocked and negative results; update manuscript results, tables and figures when affected. |
| Bug fix or change to a previously described method or result | Correct affected claims, preserve earlier evidence and record the reason and provenance of the correction. |
| Routine refactor, formatting or unrelated infrastructure change | No manuscript edit required if methods, results and reproducibility claims remain accurate; explain the lack of impact in the PR. |

### References and evidence

Give each consulted source a stable citation key, authors/title/year, venue or
version, DOI or canonical URL, access date, verification status, supported
claim and limitations, as available. Record unresolved details explicitly.
Do not present search leads as reviewed literature, model cards as independent
evaluation, or source availability as permission to record, train or redistribute.
Retain earlier source records and superseded references.

Record research runs with exact code/model/data revisions, configurations,
environment and hardware, seeds, grouped splits and artifact hashes, metric
definitions, denominators, uncertainty, missingness and failure status where
available. Distinguish proposed work, inspected implementation, synthetic
fixtures, CI, reported experiments and independently reproduced measurements.
Use actual recorded results in figures and tables; label illustrative values
clearly. Do not claim speech-synthesis results from text-training experiments.

Do not commit restricted recordings, private transcripts, personal identifiers,
consent proofs, credentials, weights or private run artifacts. Use permitted
aggregate evidence and appropriate access statements. Updating the manuscript
does not authorize submission, publication, disclosure, data release or training.

### Figures, charts and diagrams

Maintain publication-quality visual communication throughout development. Add
or revise meaningful graphics in the same PR as research changes, not only
during final manuscript preparation. Use diagrams for architecture, data
flow, permissions, algorithms and study design, and charts for meaningful
measured distributions, comparisons, trends and negative findings.

Keep [the figure register](docs/paper/figures.md), editable assets under
`docs/paper/figures/`, manuscript captions and accessible alternative text
synchronised. Record stable IDs, evidence/citation keys, data and source
revisions, plotting inputs and a generator or explicit plotting specification.
Mark schematic, illustrative, reported, independently measured and planned
graphics distinctly. Never invent results, intermediate values or error bars;
include units, denominators, sample counts, uncertainty and missingness as
appropriate. Check legibility at publication size, accessible contrast and
privacy. Where no figure adds value, explain that in the PR's manuscript
impact assessment rather than adding decorative graphics.

### Pull request review checklist

Include a **Manuscript impact** section in every PR description:

- [ ] Manuscript assessed against the proposed changes.
- [ ] Relevant methods, results, limitations, tables and figures updated, or a specific no-impact reason supplied.

- [ ] Figure register, captions, alt text, editable assets and evidence-backed plotting data updated where relevant, or no visual impact explained.
- [ ] New consulted sources and citations recorded, where applicable.
- [ ] Experimental evidence and reproducibility details recorded, including failures and missing evidence, where applicable.
- [ ] Claims, references and evidence are consistent; private material is excluded.

For example, a documentation-neutral refactor may state:

> Manuscript impact: none. Renamed internal helpers without changing the
> described algorithm, inputs, outputs, results or reproducibility procedure.

A collection-policy change should instead identify the exact affected sections,
citation keys and evidence entries, and indicate whether new empirical evaluation
is needed. The checklist remains a contributor/reviewer requirement. Run
`python scripts/check_paper.py` before submitting; CI checks the structure and
resolution of manuscript citation keys and evidence IDs. It does not judge
scientific claims, source validity, or whether a particular PR needs a paper update.
