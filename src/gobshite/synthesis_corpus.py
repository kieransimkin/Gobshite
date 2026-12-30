"""Private, review-gated native speech corpus for the SonicMoves handoff.

No synthesis model training. Host attestations are not independent rights checks.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
from urllib.parse import urlsplit
import wave

from . import synthesis_qualification as q
from .synthesis_audio import activity, _write_wave

SCHEMA = 'gobshite.synthesis-corpus.v1'
EXPORT = 'gobshite.sonicmoves-corpus.v1'
RESEARCH_EXPORT = 'gobshite.sonicmoves-research-corpus.v1'
RESEARCH_PURPOSE = 'non-commercial-speech-synthesis-research'
MAX_CONTEXT = 512 * 1024
MAX_EXPORT = 500
ID = re.compile(r'[A-Za-z0-9_.:-]{1,128}')
CHECKS = ('whole_clip', 'speaker_attribution', 'transcript', 'audio_quality',
          'context', 'privacy', 'synthesis_rights', 'split_independence')


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':'))


def text(value, limit=2000):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit or '\0' in value:
        raise ValueError('Expected bounded nonempty text')
    return value


def ident(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError('Expected stable pseudonymous identifier')
    return value


def utc(value):
    value = text(value, 64)
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.utcoffset() is None:
        raise ValueError('Require timezone-aware timestamp')
    return stamp.astimezone(timezone.utc).isoformat()


def now_utc():
    return datetime.now(timezone.utc).isoformat()


def sha_bytes(value):
    return hashlib.sha256(value).hexdigest()


def file_sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024**2), b''):
            h.update(chunk)
    return h.hexdigest()


def claims(rows, start, end):
    """Open-ended, evidence-labelled metadata, with optional clip-local range."""
    if not isinstance(rows, list) or len(rows) > 256:
        raise ValueError('Bound contextual annotations')
    out = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'field', 'value', 'status', 'evidence', 'interval'}:
            raise ValueError('Require field, value, evidence status, provenance and interval')
        ident(row['field'])
        if row['status'] not in ('publisher-reported', 'operator-reported', 'human-reviewed', 'model-hypothesis', 'unknown'):
            raise ValueError('Invalid context evidence status')
        if row['status'] == 'unknown' and row['value'] is not None:
            raise ValueError('Unknown context must not assert a value')
        if row['status'] != 'unknown' and row['value'] is None:
            raise ValueError('Known context must have a value')
        evidence = row['evidence']
        if not isinstance(evidence, dict) or set(evidence) != {'reference', 'sha256'}:
            raise ValueError('Require evidence reference and optional digest')
        text(evidence['reference'], 1000)
        if evidence['sha256'] is not None:
            q.sha(evidence['sha256'])
        interval = row['interval']
        if interval is not None and (not isinstance(interval, list) or len(interval) != 2
                or any(type(v) is not int for v in interval) or not start <= interval[0] < interval[1] <= end):
            raise ValueError('Context interval outside exact clip')
        if len(encoded(row).encode()) > 32768:
            raise ValueError('Context annotation exceeds size limit')
        out.append(row)
    return out


def context_record(context, start, end):
    if not isinstance(context, dict) or set(context) != {'origin', 'claims'}:
        raise ValueError('Require capture origin and evidence-labelled context')
    origin = context['origin']
    keys = {'source_id', 'source_kind', 'publisher', 'reference', 'received_utc', 'capture_receipt_sha256'}
    if not isinstance(origin, dict) or set(origin) != keys:
        raise ValueError('Require complete capture origin record')
    ident(origin['source_id'])
    if origin['source_kind'] not in ('radio', 'podcast', 'interview', 'field-recording', 'licensed-corpus', 'other'):
        raise ValueError('Unknown capture source kind')
    text(origin['publisher'])
    ref = text(origin['reference'], 2000)
    if '://' in ref:
        url = urlsplit(ref)
        if url.scheme not in ('http', 'https') or not url.hostname or url.username is not None or url.password is not None or url.query or url.fragment:
            raise ValueError('Use a public source reference without credentials, query or fragment')
    q.sha(origin['capture_receipt_sha256'])
    result = {'origin': {**origin, 'received_utc': utc(origin['received_utc'])},
              'claims': claims(context['claims'], start, end)}
    if len(encoded(result).encode()) > MAX_CONTEXT:
        raise ValueError('Context record exceeds size limit')
    return result


def context_from_capture(receipt, block):
    """Convert the native sampler's actual source receipt into shared context.

    Keep catalogue leads and operator labels as reports, not verified accent
    or content. The receipt itself stays in the host's private audit archive.
    """
    if (not isinstance(receipt, dict) or receipt.get('schema') != 'gobshite.synthesis-capture.v1'
            or receipt.get('session') != block.session or receipt.get('native_rate') != block.rate
            or receipt.get('native_channels') != block.channels or type(receipt.get('decoded_frames')) is not int
            or not 0 <= block.start < block.end <= receipt['decoded_frames']
            or receipt.get('training_eligible') is not False):
        raise ValueError('Capture receipt does not bind the native block')
    for key in ('compressed_sha256','native_wav_sha256','collection_permission_sha256'):
        q.sha(receipt[key])
    digest = q.digest(receipt)
    origin = {'source_id': receipt['source_id'], 'source_kind': 'radio',
              'publisher': receipt['publisher'], 'reference': receipt['source_reference'],
              'received_utc': receipt['capture_ended_utc'], 'capture_receipt_sha256': digest}
    stream = text(receipt['stream_reference'])
    parsed = urlsplit(stream)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
        raise ValueError('Capture stream reference must be public and credential-free')
    values = {'programme':receipt.get('programme'), 'stream-reference':stream,
              'capture-started-utc':utc(receipt['capture_started_utc']),
              'capture-ended-utc':utc(receipt['capture_ended_utc']),
              'broadcast-utc':None, 'candidate-dialects':receipt.get('candidate_dialects'),
              'local-studio':receipt.get('local_studio'), 'input-format':receipt['input_format'],
              'input-bytes':receipt['input_bytes'], 'requested-seconds':receipt['requested_seconds'],
              'decoded-frames':receipt['decoded_frames'], 'compressed-sha256':receipt['compressed_sha256'],
              'native-wav-sha256':receipt['native_wav_sha256']}
    rows = [{'field':key, 'value':value, 'status':'unknown' if value is None else 'operator-reported',
             'evidence':{'reference':'Native capture receipt and source catalogue', 'sha256':digest},
             'interval':None} for key,value in values.items()]
    return context_record({'origin':origin,'claims':rows}, block.start, block.end)


def scoped_observations(observation, start, end):
    """Retain relevant observations, never whole-block neighbouring transcripts.

    A model summary that spans the clip keeps its original context boundaries;
    it is not relabelled as an exact slice measurement.
    """
    result = {'schema': observation['schema'], 'observation_sha256': q.digest(observation),
              'analysis': observation.get('analysis'), 'scope': [start, end],
              'phone_request': observation.get('phone_request')}
    for name, field in (('events', 'intervals'), ('diarization', 'intervals'),
                        ('quality', 'intervals'), ('pitch', 'frames'), ('phones', 'words'),
                        ('asr', 'words'), ('waveform', None)):
        stream = observation.get(name)
        if stream is None:
            result[name] = None
            continue
        rows = stream if field is None else stream[field]
        if not isinstance(rows, list) or len(rows) > 20000:
            raise ValueError('Bound acoustic observation stream')
        if name == 'pitch':
            chosen = [r for r in rows if start <= r['frame'] < end]
        elif name in ('asr', 'phones'):
            chosen = [r for r in rows if start <= r['start'] < r['end'] <= end]
        else:
            chosen = [r for r in rows if r['start'] < end and start < r['end']]
        if field is None:
            result[name] = chosen
        else:
            metadata = {k: stream[k] for k in ('schema','provenance','model_fingerprint','stemlab_version',
                        'device','flags','analysis_wav_sha256','cluster_scope','status') if k in stream}
            result[name] = {**metadata, field: chosen}
    if len(encoded(result).encode()) > 4*1024**2:
        raise ValueError('Clip observation bundle exceeds size limit')
    return result


class Corpus:
    """SQLite-owned native PCM, immutable clip records and explicit review state."""
    def __init__(self, path, *, research_only=False):
        if type(research_only) is not bool:
            raise ValueError('Explicit boolean registry mode required')
        self.research_only = research_only
        self.path = Path(path)
        if not self.path.is_absolute() or self.path.is_symlink() or self.path.is_junction() or not self.path.parent.is_dir():
            raise ValueError('Use an absolute private local registry path')
        if not self.path.exists():
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        if not self.path.is_file():
            raise ValueError('Require a regular registry file')
        with self.tx() as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if version == 0 and not tables:
                db.execute('CREATE TABLE grants (id TEXT PRIMARY KEY, body TEXT NOT NULL, revoked TEXT)')
                db.execute('CREATE TABLE clips (id TEXT PRIMARY KEY, pcm_sha256 TEXT NOT NULL UNIQUE, body TEXT NOT NULL, pcm BLOB NOT NULL, grant_id TEXT NOT NULL REFERENCES grants(id), decision TEXT NOT NULL, review TEXT)')
                db.execute('PRAGMA user_version=2' if research_only else 'PRAGMA user_version=1')
            elif research_only and version in (2, 3):
                pass
            elif version != 1 or research_only or {r[0] for r in tables} != {'grants', 'clips'}:
                raise ValueError('Unknown or incompatible synthesis corpus registry mode')
            if research_only:
                from .synthesis_coverage_index import ensure_schema
                ensure_schema(db)

    @contextmanager
    def tx(self):
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def grant(self, *, source_pcm_sha256, group_sha256, speaker, capture_receipt_sha256,
              retention_evidence, synthesis_evidence, speaker_consent_evidence, expires_utc):
        if self.research_only:
            raise PermissionError('Use grant_research for the separate research registry')
        for val in (source_pcm_sha256, group_sha256, capture_receipt_sha256):
            q.sha(val)
        ident(speaker)
        expiry = utc(expires_utc)
        if datetime.fromisoformat(expiry) <= datetime.now(timezone.utc):
            raise PermissionError('Grant must expire in the future')
        proofs = {key: sha_bytes(q.attested(value).encode()) for key, value in (
            ('retention', retention_evidence), ('synthesis', synthesis_evidence),
            ('speaker_consent', speaker_consent_evidence))}
        body = {'source_pcm_sha256': source_pcm_sha256, 'group_sha256': group_sha256,
                'speaker': speaker, 'capture_receipt_sha256': capture_receipt_sha256,
                'rights_evidence_sha256': proofs, 'expires_utc': expiry}
        return self._store_grant(body)

    def grant_research(self, *, source_pcm_sha256, group_sha256, speaker,
                       capture_receipt_sha256, research_basis, speaker_consent_evidence,
                       expires_utc):
        """Record an adjudicated exception, not an invented licence or consent.

        The operator retains the underlying evidence privately. The grant
        binds its digest to one source block, capture, group and speaker.
        """
        if not self.research_only:
            raise PermissionError('Use a separate research-only registry')
        from .synthesis_research_basis import validate_basis
        basis = validate_basis(research_basis)
        for val in (source_pcm_sha256, group_sha256, capture_receipt_sha256):
            q.sha(val)
        ident(speaker)
        expiry = utc(expires_utc)
        if datetime.fromisoformat(expiry) <= datetime.now(timezone.utc):
            raise PermissionError('Grant must expire in the future')
        if expiry > basis['review_until_utc']:
            raise PermissionError('Grant outlasts research basis review')
        if any(basis[k] != v for k, v in (('source_pcm_sha256', source_pcm_sha256),
                ('capture_receipt_sha256', capture_receipt_sha256), ('group_sha256', group_sha256))):
            raise PermissionError('Research basis does not bind this recording and group')
        body = {'source_pcm_sha256': source_pcm_sha256, 'group_sha256': group_sha256,
                'speaker': speaker, 'capture_receipt_sha256': capture_receipt_sha256,
                'rights_evidence_sha256': {
                    'retention': basis['retention_evidence_sha256'],
                    'synthesis': basis['synthesis_evidence_sha256'],
                    'speaker_consent': sha_bytes(q.attested(speaker_consent_evidence).encode())},
                'research_basis': basis, 'expires_utc': expiry}
        return self._store_grant(body)

    def _store_grant(self, body):
        key = q.digest(body)
        with self.tx() as db:
            db.execute('INSERT OR IGNORE INTO grants(id,body) VALUES(?,?)', (key, encoded(body)))
            self._active(db, key)
        return key

    @staticmethod
    def _active(db, key):
        q.sha(key)
        row = db.execute('SELECT * FROM grants WHERE id=?', (key,)).fetchone()
        if row is None or row['revoked'] is not None:
            raise PermissionError('Grant missing or revoked')
        body = json.loads(row['body'])
        if q.digest(body) != key or datetime.fromisoformat(body['expires_utc']) <= datetime.now(timezone.utc):
            raise PermissionError('Grant expired or changed')
        research_registry = db.execute('PRAGMA user_version').fetchone()[0] in (2, 3)
        if research_registry != ('research_basis' in body):
            raise PermissionError('Grant purpose does not match registry mode')
        if research_registry:
            from .synthesis_research_basis import validate_summary
            validate_summary(body['research_basis'])
            if any(body['research_basis'][k] != body[k] for k in
                   ('source_pcm_sha256', 'capture_receipt_sha256', 'group_sha256')):
                raise PermissionError('Research basis source binding changed')
            if body['expires_utc'] > body['research_basis']['review_until_utc']:
                raise PermissionError('Grant outlasts research basis review')
            for field in ('retention', 'synthesis'):
                if body['rights_evidence_sha256'][field] != body['research_basis'][field + '_evidence_sha256']:
                    raise PermissionError('Research evidence binding differs')
        return body

    def revoke(self, grant_id):
        q.sha(grant_id)
        with self.tx() as db:
            if db.execute('UPDATE grants SET revoked=COALESCE(revoked,?) WHERE id=?', (now_utc(), grant_id)).rowcount != 1:
                raise ValueError('Unknown grant')

    def stage(self, block, observation, review, *, pipeline_sha256, qualification_report,
              qualification_sha256, group_sha256, grant_id, context, discovery=None, before_commit=None,
              analysis_receipt=None):
        """Recompute the qualified proposal, store only its exact pending clips."""
        proposal = q.propose_qualified(block, observation, review, pipeline_sha256=pipeline_sha256,
                                      qualification_report=qualification_report, qualification_sha256=qualification_sha256,
                                      group_sha256=group_sha256)
        context = context_record(context, block.start, block.end)
        if discovery is not None:
            from .synthesis_handoff import validate_discovery, lineage
            validate_discovery(discovery, block, context)
            q.check(qualification_report, pipeline_sha256=pipeline_sha256, expected_sha256=qualification_sha256,
                    pcm_sha256=discovery['source']['pcm_sha256'], group_sha256=group_sha256)
        analysis_binding = None
        if analysis_receipt is not None:
            from .synthesis_analysis_queue import SCHEMA as ANALYSIS_SCHEMA
            if (not self.research_only or discovery is None
                    or not isinstance(analysis_receipt, dict)
                    or analysis_receipt.get('schema') != ANALYSIS_SCHEMA
                    or analysis_receipt.get('discovery_id') != q.digest(discovery)
                    or analysis_receipt.get('collection_permission_sha256') != discovery['collection_permission_sha256']
                    or analysis_receipt.get('observation') != observation
                    or analysis_receipt.get('training_authorized') is not False):
                raise ValueError('Scheduled research analysis binding differs')
            analysis_binding = {
                'receipt_sha256': q.digest(analysis_receipt),
                'analysis_policy_sha256': q.sha(analysis_receipt['analysis_policy_sha256']),
                'observation_sha256': q.digest(observation),
            }
        ids = []
        with self.tx() as db:
            grant = self._active(db, grant_id)
            if grant['source_pcm_sha256'] != block.pcm_sha256 or grant['group_sha256'] != group_sha256:
                raise PermissionError('Grant does not bind source and group')
            # One grant is for one attributed speaker. Stage one reviewed local cluster only.
            if len({c['speaker'] for c in proposal['candidates']}) > 1:
                raise PermissionError('Use separately attributed single-speaker collection blocks')
            for c in proposal['candidates']:
                a, b = c['start'], c['end']
                # Untimed programme context applies to every clip. Timed
                # annotations are retained only if fully inside this slice.
                ctx = {**context, 'claims': [r for r in context['claims']
                       if r['interval'] is None or a <= r['interval'][0] < r['interval'][1] <= b]}
                if ctx['origin']['source_id'].startswith('youtube-'):
                    from .youtube_source_clock import final_clip_context
                    ctx = context_record(final_clip_context(ctx,a,b,block.rate),a,b)
                if ctx['origin']['capture_receipt_sha256'] != grant['capture_receipt_sha256']:
                    raise PermissionError('Capture origin does not match grant')
                pcm = block.slice(a, b)
                pcm_hash = sha_bytes(pcm)
                body = {'schema': SCHEMA, 'source': q.source(block), 'group_sha256': group_sha256,
                        'pipeline_sha256': pipeline_sha256, 'qualification_sha256': qualification_sha256,
                        'proposal_sha256': q.digest(proposal), 'review_evidence_sha256': proposal['review_sha256'],
                        'candidate': c, 'pcm_sha256': pcm_hash, 'context': ctx,
                        'observations': scoped_observations(observation, a, b),
                        'reviewed_candidate_evidence': {
                            'alignment_evidence_sha256': sha_bytes(review['alignment_evidence'].encode()),
                            'quality_evidence_sha256': sha_bytes(review['quality_evidence'].encode()),
                            'words': [w for t in review['turns'] if t['speaker'] == c['speaker']
                                      for w in t['words'] if a <= w['start'] < w['end'] <= b],
                            'quality_intervals': [r for r in review['quality'] if r['start'] < b and a < r['end']],
                        }, 'grant_id': grant_id}
                if discovery is not None:
                    body['discovery'] = lineage(discovery, a, b)
                if analysis_binding is not None:
                    body['scheduled_analysis'] = analysis_binding
                key = q.digest(body)
                existing = db.execute('SELECT id FROM clips WHERE pcm_sha256=?', (pcm_hash,)).fetchone()
                if existing is not None:
                    if existing['id'] != key:
                        raise ValueError('Duplicate PCM with different provenance; reconcile explicitly')
                else:
                    db.execute('INSERT INTO clips VALUES(?,?,?,?,?,?,NULL)',
                               (key, pcm_hash, encoded(body), pcm, grant_id, 'pending'))
                ids.append(key)
            self._active(db, grant_id)
            if before_commit is not None:
                before_commit()
        return ids

    def pending(self, *, limit=100):
        """Local review discovery, bounded IDs only (no remote API)."""
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('Bound review queue')
        with self.tx() as db:
            return [r['id'] for r in db.execute(
                "SELECT id FROM clips WHERE decision='pending' ORDER BY id LIMIT ?", (limit,))]

    def inspect_pending(self, clip_id):
        """Return exact private PCM and context to the host's listening reviewer."""
        q.sha(clip_id)
        with self.tx() as db:
            row = db.execute('SELECT * FROM clips WHERE id=?', (clip_id,)).fetchone()
            if row is None or row['decision'] != 'pending':
                raise ValueError('Expected pending clip')
            body = json.loads(row['body'])
            if q.digest(body) != clip_id or sha_bytes(row['pcm']) != body['pcm_sha256'] or row['grant_id'] != body['grant_id']:
                raise ValueError('Clip data changed')
            self._active(db, row['grant_id'])
            return body, row['pcm']

    def review(self, clip_id, *, decision, speaker, dialect, transcript, context, checks, evidence,
               active_review_seconds=None):
        q.sha(clip_id)
        if active_review_seconds is not None and (
                type(active_review_seconds) not in (int,float)
                or not math.isfinite(active_review_seconds)
                or not 0<active_review_seconds<=86400):
            raise ValueError('Require positive bounded operator-reported active review seconds')
        if decision not in ('approved', 'rejected'):
            raise ValueError('Explicit final human review decision required')
        ident(speaker); text(dialect, 100)
        q.tokens(transcript)
        if not isinstance(checks, dict) or set(checks) != set(CHECKS) or any(type(v) is not bool for v in checks.values()):
            raise ValueError('Complete explicit review checklist required')
        if decision == 'approved' and not all(checks.values()):
            raise PermissionError('Approval requires all checks')
        with self.tx() as db:
            row = db.execute('SELECT * FROM clips WHERE id=?', (clip_id,)).fetchone()
            if row is None or row['decision'] != 'pending':
                raise ValueError('Only pending records can be reviewed')
            body = json.loads(row['body'])
            if q.digest(body) != clip_id:
                raise ValueError('Clip record changed')
            if decision == 'approved' and self._active(db, row['grant_id'])['speaker'] != speaker:
                raise PermissionError('Reviewed speaker differs from consent grant')
            c = body['candidate']
            extra = claims(context, c['start'], c['end'])
            data = {'decision': decision, 'speaker': speaker, 'dialect': dialect, 'transcript': transcript,
                    'context': extra, 'checks': checks, 'evidence_sha256': sha_bytes(q.attested(evidence).encode()),
                    'reviewed_utc': now_utc(), 'corrected_text_has_verified_alignment': False}
            # Explicit active labour, not elapsed capture-to-decision latency.
            # Keep absent/legacy measurements unknown, not zero.
            if active_review_seconds is not None:
                data['active_review_seconds'] = active_review_seconds
            if len(encoded(data).encode()) > MAX_CONTEXT:
                raise ValueError('Review record exceeds size limit')
            db.execute('UPDATE clips SET decision=?,review=? WHERE id=?', (decision, encoded(data), clip_id))

    @staticmethod
    def _entry(db, key, report, pin):
        row = db.execute('SELECT * FROM clips WHERE id=?', (key,)).fetchone()
        if row is None or row['decision'] != 'approved':
            raise PermissionError('Only approved clips can be exported')
        body, review = json.loads(row['body']), json.loads(row['review'])
        if q.digest(body) != key or sha_bytes(row['pcm']) != body['pcm_sha256'] or row['pcm_sha256'] != body['pcm_sha256']:
            raise ValueError('Clip data changed')
        if body['qualification_sha256'] != pin:
            raise PermissionError('Clip belongs to another qualification')
        q.check(report, pipeline_sha256=body['pipeline_sha256'], expected_sha256=pin,
                pcm_sha256=body['source']['pcm_sha256'], group_sha256=body['group_sha256'])
        if 'discovery' in body:
            q.check(report, pipeline_sha256=body['pipeline_sha256'], expected_sha256=pin,
                    pcm_sha256=body['discovery']['parent_source']['pcm_sha256'], group_sha256=body['group_sha256'])
        grant = Corpus._active(db, row['grant_id'])
        if (row['grant_id'] != body['grant_id'] or grant['speaker'] != review['speaker']
                or grant['source_pcm_sha256'] != body['source']['pcm_sha256'] or grant['group_sha256'] != body['group_sha256']
                or grant['capture_receipt_sha256'] != body['context']['origin']['capture_receipt_sha256']
                or review['decision'] != 'approved' or set(review['checks']) != set(CHECKS)
                or not all(v is True for v in review['checks'].values())):
            raise PermissionError('Review or consent binding mismatch')
        c, src = body['candidate'], body['source']
        if len(row['pcm']) != (c['end']-c['start'])*src['channels']*2:
            raise ValueError('Native PCM duration mismatch')
        # Review labour is private research instrumentation, not a
        # SonicMoves training input; preserve the original export shape.
        review.pop('active_review_seconds', None)
        # Preserve hypotheses, but never attach old phone timings to corrected text.
        return {'id': key, 'record': body, 'review': review, 'grant': grant,
                'review_sha256': q.digest(review), 'split': 'train-candidate',
                'audio': {'path': f'{key}.wav', 'sample_rate': src['rate'], 'channels': src['channels'],
                          'frames': c['end']-c['start'], 'sample_width': 2, 'pcm_sha256': body['pcm_sha256']}}, row['pcm']

    def export(self, destination, ids, *, qualification_report, qualification_sha256, progress=None,
               reuse_audit=None, reuse_audit_sha256=None, inconclusive_review_evidence=None):
        """Publish lossless WAV and a versioned context-rich manifest, locally only."""
        destination = Path(destination)
        if (not destination.is_absolute() or destination.exists() or destination.is_symlink()
                or destination.is_junction() or not destination.parent.is_dir()
                or not isinstance(ids, list) or not 1 <= len(ids) <= MAX_EXPORT or len(set(ids)) != len(ids)):
            raise ValueError('Choose a fresh absolute export directory and bounded unique clip IDs')
        for key in ids:
            q.sha(key)
        screen = None
        if reuse_audit is not None or reuse_audit_sha256 is not None or inconclusive_review_evidence is not None:
            from .synthesis_duplicates import handoff
            screen = handoff(reuse_audit, expected_sha256=reuse_audit_sha256, ids=ids,
                             qualification_report=qualification_report, qualification_sha256=qualification_sha256,
                             inconclusive_review_evidence=inconclusive_review_evidence)
        destination.mkdir(mode=0o700)
        try:
            with self.tx() as db, activity('Exporting reviewed native audio and context', progress):
                entries = []
                manifest_bytes = 0
                for key in sorted(ids):
                    entry, pcm = self._entry(db, key, qualification_report, qualification_sha256)
                    audio = entry['audio']
                    path = destination / audio['path']
                    _write_wave(path, pcm, audio['sample_rate'], audio['channels'])
                    audio['wav_sha256'] = file_sha(path)
                    manifest_bytes += len(encoded(entry).encode())
                    if manifest_bytes > 120*1024**2:
                        raise ValueError('Export manifest too large; use smaller batches')
                    entries.append(entry)
                # Recheck live expiry after disk work, before publishing manifest.
                for entry in entries:
                    self._active(db, entry['record']['grant_id'])
                manifest = {'schema': EXPORT, 'qualification_sha256': qualification_sha256,
                            'training_authorized': False, 'requires_live_rights_revalidation': True,
                            'entries': entries, 'created_utc': now_utc()}
                if self.research_only:
                    manifest.update(schema=RESEARCH_EXPORT, purpose=RESEARCH_PURPOSE,
                                    commercial_use=False, public_redistribution=False)
                if screen is not None:
                    manifest['recording_reuse_screen'] = screen
                raw = encoded(manifest).encode()
                if len(raw) > 128*1024**2:
                    raise ValueError('Export manifest too large; use smaller batches')
                temp = destination / '.manifest.tmp'
                with temp.open('xb') as out:
                    out.write(raw); out.flush(); os.fsync(out.fileno())
                os.replace(temp, destination/'manifest.json')
            return {'clips': len(entries), 'manifest_sha256': sha_bytes(raw), 'training_authorized': False}
        except BaseException:
            shutil.rmtree(destination)
            raise

    def revalidate(self, destination, *, expected_manifest_sha256, qualification_report, qualification_sha256, progress=None,
                   reuse_audit=None, reuse_audit_sha256=None, inconclusive_review_evidence=None):
        """SonicMoves calls before use; old exports do not survive grant revocation."""
        root = Path(destination)
        if root.is_symlink() or root.is_junction() or not root.is_dir():
            raise ValueError('Require private export directory')
        path = root/'manifest.json'
        if path.is_symlink() or path.is_junction() or not path.is_file() or path.stat().st_size > 128*1024**2:
            raise ValueError('Require complete export manifest')
        raw = path.read_bytes()
        if sha_bytes(raw) != q.sha(expected_manifest_sha256):
            raise ValueError('Export manifest differs from pinned digest')
        manifest = json.loads(raw)
        if (manifest.get('schema') != (RESEARCH_EXPORT if self.research_only else EXPORT) or manifest.get('qualification_sha256') != qualification_sha256
                or manifest.get('training_authorized') is not False or manifest.get('requires_live_rights_revalidation') is not True
                or not isinstance(manifest.get('entries'), list) or not 1 <= len(manifest['entries']) <= MAX_EXPORT):
            raise ValueError('Invalid export manifest')
        if self.research_only and (manifest.get('purpose') != RESEARCH_PURPOSE
                or manifest.get('commercial_use') is not False
                or manifest.get('public_redistribution') is not False):
            raise PermissionError('Research export restrictions missing or changed')
        if ('recording_reuse_screen' in manifest or reuse_audit is not None or reuse_audit_sha256 is not None
                or inconclusive_review_evidence is not None):
            from .synthesis_duplicates import handoff
            screen = handoff(reuse_audit, expected_sha256=reuse_audit_sha256,
                             ids=[entry['id'] for entry in manifest['entries']],
                             qualification_report=qualification_report, qualification_sha256=qualification_sha256,
                             inconclusive_review_evidence=inconclusive_review_evidence)
            if manifest.get('recording_reuse_screen') != screen:
                raise PermissionError('Export recording reuse audit changed')
        seen = set()
        with self.tx() as db, activity('Revalidating corpus rights, metadata and audio', progress):
            for saved in manifest['entries']:
                key = q.sha(saved['id'])
                if key in seen:
                    raise ValueError('Duplicate export entry')
                seen.add(key)
                expected, pcm = self._entry(db, key, qualification_report, qualification_sha256)
                audio = expected['audio']
                wav = root/audio['path']
                if wav.is_symlink() or wav.is_junction() or not wav.is_file():
                    raise ValueError('Invalid exported audio')
                audio['wav_sha256'] = file_sha(wav)
                with wave.open(str(wav), 'rb') as f:
                    if (f.getframerate(), f.getnchannels(), f.getsampwidth(), f.getnframes()) != (audio['sample_rate'],audio['channels'],2,audio['frames']) or f.readframes(audio['frames']) != pcm:
                        raise ValueError('Exported native audio changed')
                if expected != saved:
                    raise ValueError('Export metadata or grant changed')
            # Recheck expiry after the last audio read, not merely at entry time.
            for saved in manifest['entries']:
                self._active(db, saved['record']['grant_id'])
            if path.read_bytes() != raw:
                raise ValueError('Manifest changed during revalidation')
        return {'clips': len(seen), 'manifest_sha256': sha_bytes(raw), 'training_authorized': False}
