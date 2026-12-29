"""Bounded full-analysis receipts for the private discovery queue (no approval)."""
from __future__ import annotations

from importlib.metadata import version
import json
from pathlib import Path
import time

from . import synthesis_qualification as q
from .synthesis_corpus import encoded
from .synthesis_handoff import native_block, validate_analysis, analyse
from .synthesis_audio import activity

SCHEMA = 'gobshite.synthesis-discovery-analysis.v1'
MAX_RECEIPT = 4*1024**2
RUNTIMES = ('danceflow-stemlab', 'faster-whisper', 'ctranslate2', 'swift-f0',
            'torch', 'transformers', 'sherpa-onnx', 'onnxruntime')


def settings(obj, local, protected):
    keys = {'batch_limit', 'asr', 'diarizer', 'quality', 'phones', 'lexicon', 'lexicon_sha256', 'runtime_versions'}
    if not isinstance(obj, dict) or set(obj) != keys or type(obj['batch_limit']) is not int or not 1 <= obj['batch_limit'] <= 5:
        raise ValueError('Invalid bounded full-analysis configuration')
    fields = {'asr': {'model', 'expected_fingerprint'},
              'diarizer': {'segmentation', 'embedding', 'segmentation_sha256', 'embedding_sha256', 'runtime_version'},
              'quality': {'model_path', 'model_sha256', 'runtime_version'},
              'phones': {'path', 'expected_fingerprint', 'transformers_version', 'torch_version'}}
    paths = []
    for name, fieldspec in fields.items():
        row = obj[name]
        if not isinstance(row, dict) or set(row) != fieldspec:
            raise ValueError('Require exact pinned analysis provider configuration')
        for key, val in row.items():
            if key in ('model', 'path', 'model_path', 'segmentation', 'embedding'):
                paths.append(local(val, directory=key in ('model', 'path')))
            elif key.endswith('sha256') or key == 'expected_fingerprint':
                q.sha(val)
            elif not isinstance(val, str) or not 1 <= len(val) <= 80:
                raise ValueError('Require exact runtime version')
    paths.append(local(obj['lexicon']))
    q.sha(obj['lexicon_sha256'])
    versions = obj['runtime_versions']
    if (not isinstance(versions, dict) or set(versions) != set(RUNTIMES)
            or any(not isinstance(v, str) or not 1 <= len(v) <= 80 for v in versions.values())
            or versions['sherpa-onnx'] != obj['diarizer']['runtime_version']
            or versions['onnxruntime'] != obj['quality']['runtime_version']
            or versions['torch'] != obj['phones']['torch_version']
            or versions['transformers'] != obj['phones']['transformers_version']):
        raise ValueError('Require consistent full-analysis runtime pins')
    for path in paths:
        if any(path.is_relative_to(p) or p.is_relative_to(path) for p in protected):
            raise ValueError('Keep full-analysis models and lexicon separate from writers')
    return obj


def providers(cfg, event_provider):
    from .synthesis_shared import PinnedASR
    from .synthesis_diarization import SherpaDiarizer
    from .synthesis_quality import DNSMOSQuality
    from .synthesis_phones import PhoneProvider
    a = cfg['analysis']
    models = {'events': event_provider, 'asr': PinnedASR(**a['asr'], device=cfg['device']),
              'diarizer': SherpaDiarizer(**a['diarizer']), 'quality': DNSMOSQuality(**a['quality']),
              'phones': PhoneProvider(**a['phones'], device=cfg['device']), 'lexicon': a['lexicon']}
    # The ordinary worker reports capabilities from the actual loaded
    # checkpoint, not assumed IPA labels. This is advisory only: do not
    # silently change matching or declared study targets.
    from .synthesis_pronunciation_qualification import audit
    import logging
    phone = models['phones']
    report = audit(phone.labels,phone.blank,phone.fingerprint)
    logging.getLogger(__name__).log(
        logging.WARNING if report['exact_supported_pairs']<len(report['probes']) else logging.INFO,
        'Whole-word pronunciation probe capability: exact=%d/%d, segmented=%d/%d, vocabulary_sha256=%s; '
        'advisory only (run synthesis_pronunciation_qualification for details)',
        report['exact_supported_pairs'],len(report['probes']),
        report['segmented_supported_pairs'],len(report['probes']),report['vocabulary_sha256'])
    return models


def verify_runtime(cfg):
    from .synthesis_shared import load_lexicon
    a = cfg['analysis']
    if any(version(k) != v for k,v in a['runtime_versions'].items()):
        raise ValueError('Installed analysis runtime differs from pin')
    if load_lexicon(Path(a['lexicon']))[1] != a['lexicon_sha256']:
        raise ValueError('Pronunciation lexicon changed')


def missing(queue, pin, limit):
    q.sha(pin)
    if type(limit) is not int or not 1 <= limit <= 5:
        raise ValueError('Bound analysis batch')
    queue.active()
    queue.purge_expired()
    with queue.tx() as db:
        if db.execute('SELECT 1 FROM analyses WHERE pin != ? LIMIT 1', (pin,)).fetchone():
            raise PermissionError('Analysis policy changed; explicit discard/review required')
        return [r[0] for r in db.execute('SELECT clips.id FROM clips LEFT JOIN analyses ON clips.id=analyses.clip_id WHERE analyses.clip_id IS NULL AND expires>? ORDER BY expires,clips.id LIMIT ?', (time.time(),limit))]


def store(queue, key, observation, pin):
    q.sha(key); q.sha(pin)
    with queue.tx() as db:
        record, pcm, expiry = queue._read(db, key)
        validate_analysis(native_block(record, pcm), observation)
        receipt = {'schema': SCHEMA, 'discovery_id': key, 'analysis_policy_sha256': pin,
                   'collection_permission_sha256': queue.pin, 'expires_epoch': expiry,
                   'observation': observation, 'training_authorized': False}
        raw = encoded(receipt)
        size = len(raw.encode())
        if size > MAX_RECEIPT:
            raise ValueError('Analysis receipt exceeds size limit')
        digest = q.digest(receipt)
        old = db.execute('SELECT pin,sha256 FROM analyses WHERE clip_id=?', (key,)).fetchone()
        if old is not None:
            if old['pin'] != pin or old['sha256'] != digest:
                raise ValueError('Conflicting analysis receipt; do not overwrite')
            return False
        used = db.execute('SELECT COALESCE(sum(length(pcm)+length(CAST(body AS BLOB))),0) FROM clips').fetchone()[0]
        used += db.execute('SELECT COALESCE(sum(length(CAST(body AS BLOB))),0) FROM analyses').fetchone()[0]
        if used+size > queue.retention['max_bytes']:
            raise ValueError('Full-analysis receipt exceeds discovery storage budget')
        db.execute('INSERT INTO analyses VALUES(?,?,?,?)', (key,pin,raw,digest))
        queue.active()
        if time.time() >= expiry:
            raise PermissionError('Discovery expired before analysis commit')
        return True


def read_locked(queue, db, key, record, pcm, expiry, *, expected_policy):
    """Validate the stored receipt within the caller's discovery transaction."""
    q.sha(key); q.sha(expected_policy)
    row = db.execute('SELECT * FROM analyses WHERE clip_id=?', (key,)).fetchone()
    if row is None or row['pin'] != expected_policy:
        raise ValueError('No full analysis for the pinned policy')
    receipt = json.loads(row['body'])
    if (q.digest(receipt) != row['sha256'] or receipt.get('schema') != SCHEMA
            or receipt.get('discovery_id') != key or receipt.get('analysis_policy_sha256') != expected_policy
            or receipt.get('expires_epoch') != expiry or receipt.get('collection_permission_sha256') != queue.pin
            or receipt.get('training_authorized') is not False):
        raise ValueError('Analysis receipt changed')
    validate_analysis(native_block(record, pcm), receipt['observation'])
    queue.active()
    if time.time() >= expiry:
        raise PermissionError('Discovery expired during analysis inspection')
    return receipt


def inspect(queue, key, *, expected_policy):
    q.sha(key); q.sha(expected_policy)
    queue.active()
    queue.purge_expired()
    with queue.tx() as db:
        record, pcm, expiry = queue._read(db, key)
        return read_locked(queue, db, key, record, pcm, expiry, expected_policy=expected_policy)


def run(queue, cfg, event_provider, *, factory=providers, analyser=analyse, verify=verify_runtime):
    """Run one bounded batch on the existing isolated daemon child."""
    pin = cfg['config_sha256']
    keys = missing(queue, pin, cfg['analysis']['batch_limit'])
    if not keys:
        return 0
    verify(cfg)
    queue.active()
    # Default bounded diversity triage, using the same verified StemLab
    # runtime. One-slot batches remain expiry-first.
    if cfg['analysis']['batch_limit']>1:
        from .synthesis_discovery_priority import prioritise
        keys = prioritise(queue,pin,cfg['analysis']['batch_limit'])
        if not keys:
            return 0
        verify(cfg)
        queue.active()
    with activity('Loading pinned full speech analysis providers'):
        models = factory(cfg, event_provider)
    count = 0
    for key in keys:
        verify(cfg)
        queue.active()
        observation = analyser(queue,key,scratch_root=cfg['scratch'],**models)
        verify(cfg)
        count += int(store(queue,key,observation,pin))
    return count
