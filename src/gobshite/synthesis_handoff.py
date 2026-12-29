"""Local discovery-to-corpus bridge; no implicit consent or training admission."""
from __future__ import annotations

import time

from . import synthesis_qualification as q
from .synthesis_audio import Block
from .synthesis_corpus import scoped_observations
from .synthesis_pending import Pending, SCHEMA
from .synthesis_stream import RECEIPT


def native_block(record, pcm):
    """Reconstruct only the retained region, without inventing lost context."""
    src = record['source']
    block = Block(src['session'], src['rate'], src['channels'], record['start'],
                  record['start'], record['end'], pcm)
    validate_discovery(record, block, record['context'])
    return block


def validate_discovery(record, block, context):
    if (not isinstance(record, dict) or record.get('schema') != SCHEMA
            or record.get('review') != 'pending-discovery'
            or record.get('training_eligible') is not False
            or record.get('pcm_sha256') != block.pcm_sha256
            or record.get('start') != block.start or record.get('end') != block.end
            or block.core_start != block.start or block.core_end != block.end
            or record.get('context') != context):
        raise ValueError('Discovery does not bind the retained native region')
    src = record['source']
    if (any(src[k] != getattr(block, k) for k in ('session', 'rate', 'channels'))
            or not src['start'] <= src['core_start'] <= block.start < block.end <= src['core_end'] <= src['end']
            or not 3*block.rate <= block.frames <= 25*block.rate):
        raise ValueError('Discovery region differs from original source clock')
    q.sha(src['pcm_sha256'])
    q.sha(record['collection_permission_sha256'])
    capture = record['capture']
    if (capture.get('schema') != RECEIPT or capture.get('source') != src
            or capture.get('collection_permission_sha256') != record['collection_permission_sha256']
            or capture.get('training_eligible') is not False
            or context['origin']['capture_receipt_sha256'] != q.digest(capture)):
        raise ValueError('Discovery capture provenance changed')
    obs = record['observations']
    if (obs.get('scope') != [block.start, block.end]
            or obs.get('schema') != 'gobshite.synthesis-acoustic-evidence.v1'):
        raise ValueError('Discovery evidence scope changed')
    q.sha(obs['observation_sha256'])


def lineage(record, start, end):
    """Preserve original provenance and only relevant old acoustic observations."""
    obs = record['observations']
    return {'discovery_id': q.digest(record), 'parent_source': record['source'],
            'discovery_range': [record['start'], record['end']],
            'discovery_pcm_sha256': record['pcm_sha256'], 'capture': record['capture'],
            'collection_permission_sha256': record['collection_permission_sha256'],
            'screen': record['screen'], 'original_observation_sha256': obs['observation_sha256'],
            'observations': scoped_observations(obs, start, end)}


def validate_analysis(block, observation):
    src = q.source(block)
    expected = {'session': src['session'], 'native_pcm_sha256': src['pcm_sha256'],
                **{k: src[k] for k in ('rate', 'channels', 'start', 'end', 'core_start', 'core_end')}}
    if (not isinstance(observation, dict)
            or observation.get('schema') != 'gobshite.synthesis-acoustic-evidence.v1'
            or any(observation.get(k) != v for k, v in expected.items())
            or observation.get('training_eligible') is not False
            or any(not isinstance(observation.get(k), dict) for k in ('analysis', 'asr', 'events', 'diarization', 'quality', 'pitch', 'phone_request'))):
        raise ValueError('Require full source-bound shared analysis')
    if observation.get('phones') is None and observation['phone_request'].get('status') not in ('asr-flagged', 'ambiguous-word-clock', 'no-safe-words'):
        raise ValueError('Missing requested phonetic analysis')


def analyse(queue, key, *, scratch_root, events, asr, diarizer, quality, phones, lexicon, progress=None):
    """Run the shared providers on a retained region; keep new evidence in memory."""
    from .synthesis_acoustics import observe
    if not isinstance(queue, Pending) or any(x is None for x in (events, asr, diarizer, quality, phones, lexicon)):
        raise ValueError('Require the explicit local analysis providers')
    record, pcm, expiry = queue.inspect(key)
    block = native_block(record, pcm)
    observation = observe(block, scratch_root=scratch_root, events=events, asr=asr,
                          diarizer=diarizer, quality=quality, phones=phones, lexicon=lexicon,
                          pitch=True, progress=progress)
    validate_analysis(block, observation)
    # Check the row still exists, is unchanged and may still be retained.
    current, _, current_expiry = queue.inspect(key)
    if current != record or current_expiry != expiry:
        raise PermissionError('Discovery changed during analysis')
    return observation


def transfer(queue, key, corpus, observation, review, *, pipeline_sha256,
             qualification_report, qualification_sha256, group_sha256, grant_id):
    """Stage qualified pending clips, then delete the source row if any were staged.

    Two databases cannot provide a single atomic commit. Keep the source on
    error; the same observation/review/pins can retry an already committed stage.
    """
    return _transfer(queue, key, corpus, observation, review,
                     pipeline_sha256=pipeline_sha256,
                     qualification_report=qualification_report,
                     qualification_sha256=qualification_sha256,
                     group_sha256=group_sha256, grant_id=grant_id)


def transfer_research(queue, key, corpus, review, *, expected_analysis_policy,
                      expected_analysis_sha256, pipeline_sha256,
                      qualification_report, qualification_sha256, group_sha256,
                      grant_id):
    """Consume the exact independently reviewed scheduled receipt into research.

    The grant must already exist. Neither this function nor the scheduler
    adjudicates research eligibility, creates consent or approves clips.
    """
    from .synthesis_corpus import Corpus
    if not isinstance(corpus, Corpus) or not corpus.research_only:
        raise PermissionError('Require the separate research-only corpus')
    q.sha(expected_analysis_policy); q.sha(expected_analysis_sha256)
    return _transfer(queue, key, corpus, None, review,
                     pipeline_sha256=pipeline_sha256,
                     qualification_report=qualification_report,
                     qualification_sha256=qualification_sha256,
                     group_sha256=group_sha256, grant_id=grant_id,
                     analysis_pins=(expected_analysis_policy, expected_analysis_sha256))


def _transfer(queue, key, corpus, observation, review, *, pipeline_sha256,
              qualification_report, qualification_sha256, group_sha256, grant_id,
              analysis_pins=None):
    from .synthesis_corpus import Corpus
    if not isinstance(queue, Pending) or not isinstance(corpus, Corpus):
        raise ValueError('Require the private discovery and corpus registries')
    if queue.path.resolve() == corpus.path.resolve() or queue.path.samefile(corpus.path):
        raise ValueError('Discovery and corpus must be separate registries')
    q.sha(key)
    queue.active()
    queue.purge_expired()
    with queue.tx() as db:
        record, pcm, expiry = queue._read(db, key)
        block = native_block(record, pcm)
        analysis_receipt = None
        if analysis_pins is not None:
            from .synthesis_analysis_queue import read_locked
            policy, pin = analysis_pins
            receipt = read_locked(queue, db, key, record, pcm, expiry,
                                  expected_policy=policy)
            if q.digest(receipt) != pin:
                raise PermissionError('Scheduled analysis differs from reviewed receipt')
            observation = receipt['observation']
            analysis_receipt = receipt
        validate_analysis(block, observation)
        def guard():
            queue.active()
            if time.time() >= expiry:
                raise PermissionError('Discovery expired before corpus commit')
        guard()
        extra = {} if analysis_receipt is None else {'analysis_receipt': analysis_receipt}
        ids = corpus.stage(block, observation, review, pipeline_sha256=pipeline_sha256,
                           qualification_report=qualification_report, qualification_sha256=qualification_sha256,
                           group_sha256=group_sha256, grant_id=grant_id, context=record['context'],
                           discovery=record, before_commit=guard, **extra)
        if ids:
            db.execute('DELETE FROM clips WHERE id=?', (key,))
        return ids
