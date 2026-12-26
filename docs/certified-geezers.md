# Certified Geezers (M9)

The [research register](certified-geezers-roster.md) nominates 116 figures and
archive leads across all 79 dialect targets. The bundled JSON is offline metadata,
not a training corpus. A nominee is never automatically certified or licensed.
Certification means an operator has reviewed actual linguistic evidence for the
specific speaker and target. It is not a claim about intelligence, endorsement,
gender or social status. Each target should have diverse speakers across ages,
registers and natural speaking situations. Prefer original unscripted speech to
performed roles. For a literary writer or reconstruction, record that context;
never label it spontaneous historical speech.

## Pipeline

1. Nominate a named public reference or an opt-in volunteer (a pseudonym is fine).
   For archive collections, first select a specific speaker or archive speaker ID.
2. Certify the speaker for a nominated dialect. Record reviewer and actual
   linguistic evidence: attribution, dated example, context and dialect features.
3. Independently record explicit training rights for a particular `source_key`:
   a licensed recording, transcript, or defined opt-in contributor feed. A
   publicly accessible interview, podcast or social post is not automatically
   licensed. Confirm speaker, recording, transcript, third-party material and
   reuse rights; honour source terms. Do not collect private conversations or
   incidental speakers without permission. Only collect necessary text. Redact
   unrelated private details before ingestion. Keep consent/evidence records
   under operator control; do not enter contact details or secrets into the API.
4. Feed attributed, permitted transcript segments via REST. Stable segment IDs
   make repeated deliveries idempotent; changed payloads conflict. Both an active
   grant and a certification are required. Each segment enters pending review.
5. Review the actual text for attribution, dialect, context, rights and privacy.
   Approve or reject; use optimistic revision checks to avoid stale decisions.
   For a paired rewrite, provide a neutral equivalent, its own training rights
   and all ten observed style-control scores, not defaults. The pair must pass
   structural checks. Review semantic equivalence manually; structural validation
   is not semantic proof. Never rewrite a transcript and claim the speaker said it.
6. Export approved speech to JSONL for future corpus analysis/continued pretraining,
   or export paired rewrites to the existing review journal. Pair exports are
   still **pending** for normal Gobshite meaning/dialect/humour review. Raw speech
   is not an SFT input and the raw-speech trainer is not implemented here.

Each pair uses `geezer:<speaker-id>` as the source family, which the existing
lexical/family split uses to hold a speaker's paired examples together. Maintain
separate neutral/serious speech and comedy examples rather than teaching that
speaking a regional dialect is inherently stupid. Aggregate across speakers;
this is dialect style transfer, not impersonation or voice cloning. Do not
attribute generated text to a real person. Do not infer a historical era from
an artist's birthdate: label the recorded language's actual era and year.

## REST resources

Use the existing authenticated loopback daemon. `GET /v1/operations` advertises
`resources.geezers`, and `GET /v1/geezers/schema` lists the routes. The existing
48 queued operations are unchanged. Registry calls are synchronous, transactional
SQLite operations separate from the job queue and logs. The operator token is
privileged across the daemon; never give it to contributors or expose it on the
internet. A future capture/client gateway should use narrowly scoped contributor
credentials. This release implements an ingest endpoint, not a microphone,
transcription pipeline, scraper, scheduled crawler or automated feed poller.

| Method and route (under `/v1/geezers`) | Parameters |
|---|---|
| GET `/` (omit trailing slash) | Optional `dialect` query. Returns bundled/local nominations and current certification summary. |
| POST `/` (omit trailing slash) | `id`, `name`, `dialects` array, `note`. |
| GET `/certifications` | Optional `speaker` query. Up to 1,000 records. |
| POST `/{speaker}/certifications` | `dialect`, `reviewer`, `evidence`. |
| DELETE `/certifications/{id}` | Withdraw; old samples stay ineligible even after recertification. |
| GET `/grants` | Optional `speaker` query. Up to 1,000 records. |
| POST `/grants` | `speaker`, `source_key`, `rights` (`consented`, `licensed-for-training`, `public-domain`), `evidence`, `reviewer`, `allow_training: true`, optional future timezone-aware `expires_at`. |
| DELETE `/grants/{id}` | Revoke; no reactivation of this grant. |
| GET `/samples` | Optional `speaker`, `dialect`, `status`, `after`, `limit` (1–100). Metadata only. |
| POST `/samples` | `speaker`, `dialect`, `grant_id`, `source_key`, `segment_id`, `transcript`, `era`, `register`, `material_kind` (`conversation`, `interview`, `performance`, `literary`, `reconstruction`), `context`, optional `year`. |
| GET `/samples/{id}` | Transcript and latest decision; operator only. |
| POST `/samples/{id}/review` | `status`, `reviewer`, `expected_revision`, `checks`, `note`; optional `neutral_source`, `neutral_rights`, `neutral_evidence`, `style`. Approval requires all five checks. |
| DELETE `/samples/{id}` | Delete current text/decision, retain segment identity/digest tombstone. |
| POST `/export` | `path` (new workspace-relative JSONL), `kind` (`speech` or `pairs`), optional `dialect`. Requires idle queue. |
| POST `/audit` | `path`, `kind`; checks unchanged export rows against current registry. Requires idle queue. |

`GET /v1/catalog/geezers` is an alias for unfiltered nominations. An active grant
summary only means some source was authorised, never that every recording is.
The nomination's original `training_rights` field remains `unverified`; use the
source-specific grants. The private database lives in `.gobshite/geezers.sqlite`,
not in workspace downloads or job records. SQLite is not encrypted at rest;
protect the service account and disk, and apply retention/backup policies.

## Python example (fictional volunteer)

```python
from gobshite.client import DaemonClient
from gobshite.style import Style

c = DaemonClient()
print(c.geezers('east-end-cockney'))
# Only do these steps after actually obtaining permission and reviewing evidence.
c.geezer_request('POST', data={
    'id': 'volunteer-001', 'name': 'Volunteer 001',
    'dialects': ['east-end-cockney'], 'note': 'Opt-in local contributor',
})
c.geezer_request('POST', '/volunteer-001/certifications', data={
    'dialect': 'east-end-cockney', 'reviewer': 'operator',
    'evidence': 'Replace with reviewed recording and specific dialect evidence',
})
grant = c.geezer_request('POST', '/grants', data={
    'speaker': 'volunteer-001', 'source_key': 'session-001',
    'rights': 'consented', 'allow_training': True, 'reviewer': 'operator',
    'evidence': 'Replace with actual permission record and scope',
})
s = c.geezer_request('POST', '/samples', data={
    'speaker': 'volunteer-001', 'dialect': 'east-end-cockney',
    'grant_id': grant['id'], 'source_key': 'session-001', 'segment_id': '001',
    'transcript': 'This plan is a right old palaver.',
    'era': 'contemporary', 'register': 'street-pub',
    'material_kind': 'conversation', 'context': 'Illustrative test sentence',
})
# The sentence and style below are invented for the example, not real evidence.
style = Style(dialect='east-end-cockney', stupidity=10, vulgarity=0,
              absurdity=0, metaphor=0, rhyme=0, alliteration=0,
              invented_words=0, simplification=25, dialect_strength=60,
              phonetic_spelling=0).to_dict()
c.geezer_request('POST', f"/samples/{s['id']}/review", data={
    'status': 'approved', 'reviewer': 'operator', 'expected_revision': s['revision'],
    'checks': ['attribution','dialect','context','rights','privacy'],
    'note': 'Replace with actual review observations',
    'neutral_source': 'This plan is complicated.', 'neutral_rights': 'original',
    'neutral_evidence': 'Reviewer-authored equivalent', 'style': style,
})
c.geezer_request('POST', '/export', data={'kind':'pairs','path':'geezer-pairs.jsonl'})
assert c.geezer_request('POST', '/audit', data={
    'kind':'pairs','path':'geezer-pairs.jsonl'})['valid']
# Import into existing review journal, then run normal independent review and export.
job = c.submit('review-import', {'journal':'review.sqlite','input':'geezer-pairs.jsonl'})
print(c.wait(job['id']))
```

The review journal must already exist. See the exact `review-import` schema in
`GET /v1/operations` for the installed version.

## Withdrawal and snapshots

Certification withdrawal, grant expiry/revocation, rejection, and deletion
exclude samples from subsequent exports. The audit endpoint checks each row of
an unchanged export against the current sample revision and grant/certification;
invalid rows identify stale or modified material. It does not establish that a
file contains every sample, or audit unrelated mixed datasets. Export/audit are
point-in-time operations, not a lock on future use. Audit again before importing
or training; if a grant changes, stop affected runs, rebuild review/dataset
exports from eligible sources and retire affected adapters under the applicable
rights and retention policy. Existing review journals, exports, backups, running
training, and model weights are **not automatically purged or unlearned**, and
existing trainers do not query the registry. The operator must manage those
copies. Deletion clears current text/decision in this database (secure_delete on),
not arbitrary copies, logs outside Gobshite, storage remnants or backups.
