# Regional speech research source worklist

The regional synthesis effort is non-commercial research. The offline worklist
prioritises existing publisher leads for investigation rather than assuming
a commercial licence is required for every research activity.

```sh
uv run --no-sync python -m gobshite.synthesis_source_worklist
uv run --no-sync python -m gobshite.synthesis_source_worklist --region london --region south-east --limit 5
```

The report covers the canonical regions, using the existing source catalogue
and editorial dialect profiles. It favours publisher evidence, then adds
uncovered candidate dialects and source genres, preferring recorded/catch-up
leads over less resolved access routes when otherwise equal. It lists missing
dialect leads separately from those omitted by the shortlist limit. A
deduplicated round-robin queue starts with the sparsest regions; it does not
estimate actual hours, local speakers or source availability. The report
pins both inputs and preserves programme names, provenance and rights notes.
Use it alongside the linguistic target inventory, not as a live schedule.

## Research-use basis

In the UK, [CDPA section 29A](https://www.legislation.gov.uk/ukpga/1988/48/section/29A)
provides an exception for computational analysis of lawfully accessible works
solely for non-commercial research, subject to its conditions including
acknowledgement where practicable. A corresponding
[recorded-performance exception](https://www.legislation.gov.uk/uksi/2014/1372/regulation/3/made)
exists in Schedule 2. See the
[IPO guidance](https://www.gov.uk/guidance/exceptions-to-copyright).
References checked 29 December 2026. Whether a particular acquisition,
retention or synthesis training operation falls within an exception must
be assessed in context; non-commercial intent alone is not proof.

Record the actual publication/episode and access route, applicable
jurisdiction and provision, research purpose, acknowledgement, retention
limits, transfer restrictions and reviewer decision. Keep exception-based
material distinct from licensed, public-domain or consented material.
Account separately for privacy and personal-data processing. Do not assume
permission to redistribute recordings, imitate an identifiable speaker or
release a model. Keep the original evidence private. Existing
[documented-exception intake](geezer-intake.md) is restricted to reviewed
speech research exports; it does not authorize ordinary paired SFT.

This worklist does not change the live capture or corpus grant schemas,
generate grants, enable watches, record audio, or admit clips for training.
It is a planning step towards a separately reviewed purpose-restricted
research lane. Gobshite still owns corpus preparation, StemLab analysis,
and SonicMoves synthesis training. Existing live grant checks remain intact.

```sh
python -m pytest tests/test_synthesis_source_worklist.py
```

Tests cover shortlist diversity, gaps, cross-region deduplication, invalid
inputs and integration with the bundled catalogue. No media or network
access is needed.
