# Discovery-to-corpus handoff

This host-local bridge connects the retained discovery queue to the full
shared StemLab analysis pass and the existing independently reviewed corpus
selector. Gobshite prepares speech corpora; SonicMoves owns synthesis training.
No remote endpoint, automatic approval or model download is introduced.

Use `synthesis_handoff.native_block(record, pcm)` with the result of
`Pending.inspect(key)` to inspect the retained source clock and prepare an
exact-source synthesis grant. The region keeps its original absolute native
frame numbers, PCM, channels and sample rate. The retained region becomes
its own core; missing neighbouring audio is never reconstructed. Selection
still requires complete independently checked utterance boundaries and
quality, and the existing edge margin. Some discovery regions will yield no
candidate, especially short regions or clips cut mid-word.

```python
from gobshite.synthesis_handoff import analyse, transfer, native_block
from gobshite.synthesis_qualification import digest

record, pcm, expiry = queue.inspect(key)
block = native_block(record, pcm)
observation = analyse(queue, key, scratch_root=private_scratch,
    events=event_provider, asr=pinned_asr, diarizer=diarizer,
    quality=dnsmos, phones=phone_provider, lexicon=reviewed_lexicon)
# The returned observation is provisional and must be reviewed independently.
# Freeze the actual extraction policy (including this crop-based analysis).
# The independent review binds digest(observation), and the policy pin.
# A separately created Corpus grant must bind block.pcm_sha256, the original
# capture receipt digest, the reviewed source group and consented speaker.
ids = transfer(queue, key, corpus, observation, independent_review,
    pipeline_sha256=pinned_policy, qualification_report=heldout_report,
    qualification_sha256=pinned_qualification, group_sha256=reviewed_group,
    grant_id=explicit_synthesis_grant)
```

Use released supporting StemLab APIs and independently pinned local models.
The host serializes inference with other resource-intensive work and supplies
private scratch. `analyse` invokes ASR, event detection, speaker activity,
DNSMOS, SwiftF0 and phonetic hypotheses on one analysis copy. A short clip
may lack a complete DNSMOS context, and flagged ASR or no safe word windows
can leave phone analysis absent. Neither missing evidence nor raw scores are
calibrated quality or independent alignment. The function returns in-memory
observations only and checks live discovery rights before and after inference.
Do not save additional analysis/PCM copies beyond the permitted lifetime.

The same actual analysis and review policy must be qualified on held-out
retained-region-style samples before transfer; do not reuse an unrelated
qualification merely because the library accepts a policy hash. Both the
retained PCM hash and the original capture block PCM hash, plus the reviewed
source-group digest, are checked against the pinned holdout report. The
original parent hash is also rechecked at corpus export/revalidation. Exact
hashes are not a substitute for the existing near-duplicate screen.

Transfer locks the discovery row and uses a fresh live permission/expiry
check before corpus commit. A separate current corpus grant must explicitly
permit ongoing retention, synthesis and the consented speaker; collection
rights alone do not suffice. Successful selection creates ordinary **pending**
corpus clips, never approved training material. Each carries the original
capture receipt, parent source clock/hash, discovery identity, screening
policy, original observation digest and clip-scoped original observations in
`record.discovery`, distinct from the new analysis and reviewed evidence.
Existing context claims remain intact where relevant; adjacent word hypotheses
outside the resulting clip are excluded. The original record digest binds
the full discovery record, not just the re-scoped metadata.

When at least one corpus clip is staged, the discovery row is removed after
the corpus transaction commits. This intentionally consumes that discovery
region; other subregions are not silently retained. An empty selection or
failed stage leaves the row for local review/discard. Cross-database commits
are not atomic: a process interruption after corpus commit can leave both
copies. Retry with the exact same observation, independent review and pins
while the discovery grant remains active; unchanged corpus IDs are idempotent,
and conflicting provenance fails closed. If a retry cannot be authorized,
inspect the committed corpus and explicitly discard/purge the old queue row
under its retention policy. No automatic grant extension or reapproval.

Run `python -m pytest tests/test_synthesis_handoff.py` plus the pending,
qualification and corpus suites. Fixtures exercise native clock preservation,
provider orchestration, holdout exclusion, transfer, revocation rollback,
interrupted-transfer retry and export revalidation. They do not establish
real model accuracy or live-stream throughput. Daemon-driven full-analysis
scheduling, human review UI and independent expiry maintenance remain next
steps; this API is explicitly invoked by a local host reviewer.
