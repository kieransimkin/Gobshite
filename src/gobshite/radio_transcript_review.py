"""Local human correction of radio ASR, followed by pending registry intake."""
from __future__ import annotations

from collections import Counter
from contextlib import closing, contextmanager
import hashlib
import re
from pathlib import Path
import sys
import threading
import time

from .dataset import write_jsonl
from .geezer_media import file_hash
from .geezers import Registry, canonical, key, text
from .radio_acoustic import read_json
from .radio_review import clip_record
from .radio_transcription import (SCHEMA as PLAN_SCHEMA, load_plan, model_files,
                                  model_fingerprint, receipt_identity, validate_receipt)
from .style import DIALECTS, ERAS, REGISTERS, Style

SCHEMA = 'gobshite.radio-transcript-review.v1'
HEX = re.compile(r'[0-9a-f]{64}')
MAX_REVIEW = 16 * 1024 * 1024
EDITABLE = {'decision', 'corrected_transcript', 'speaker', 'dialect', 'grant_id',
            'reviewer', 'attribution_evidence', 'review_note', 'whole_clip_confirmed',
            'era', 'year', 'register', 'material_kind'}


@contextmanager
def cli_progress(interval=10):
    """Stderr-only phase heartbeats, including during blocking disk operations."""
    start = time.monotonic()
    stop = threading.Event()
    lock = threading.Lock()
    phase = 'Preparing radio transcript review'

    def emit(message=None):
        nonlocal phase
        with lock:
            if message is not None:
                phase = message
            print(f'gobshite: {phase} ({time.monotonic()-start:.1f}s elapsed)',
                  file=sys.stderr, flush=True)

    def beat():
        while not stop.wait(interval):
            emit()

    emit()
    worker = threading.Thread(target=beat, daemon=True)
    worker.start()
    try:
        yield emit
    finally:
        stop.set()
        worker.join()


def _regular(path):
    path = Path(path)
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError('Expected a local regular input file')
    return path.resolve(strict=True)


def _heldout(paths):
    if not paths or len(paths) > 100:
        raise ValueError('Supply the held-out transcription plan(s) explicitly')
    hashes, audio, bindings = set(), set(), []
    for path in paths:
        p = _regular(path)
        h = file_hash(p)
        obj = read_json(p, limit=4*1024*1024)
        if (obj.get('schema') != PLAN_SCHEMA or not isinstance(obj.get('clips'), list)
                or not 1 <= len(obj['clips']) <= 500):
            raise ValueError('Invalid held-out transcription plan')
        for row in obj['clips']:
            if not isinstance(row, dict) or not isinstance(row.get('audio_sha256'), str) or not HEX.fullmatch(row['audio_sha256']):
                raise ValueError('Invalid held-out audio identity')
            audio.add(row['audio_sha256'])
        if file_hash(p) != h or h in hashes:
            raise ValueError('Held-out plan changed or was supplied twice')
        hashes.add(h)
        bindings.append((p, h))
    return sorted(hashes), audio, bindings


class Inputs:
    def __init__(self, root, plan, receipts, heldout, progress):
        self.root = Path(root).resolve(strict=True)
        self.plan = _regular(plan)
        self.receipts = Path(receipts).resolve(strict=True)
        self.progress = progress or (lambda _: None)
        if (not self.receipts.is_dir() or self.root.is_relative_to(self.receipts)
                or self.receipts.is_relative_to(self.root)):
            raise ValueError('Keep receipts separate from captures')
        self.progress('Checking transcription plan and held-out audio identities')
        self.plan_hash = file_hash(self.plan)
        self.cfg, rows = load_plan(self.plan, self.root)
        self.rows = {current['audio_sha256']: (current, permission) for current, permission in rows}
        self.heldout_hashes, excluded, self.bindings = _heldout(heldout)
        if self.plan_hash in self.heldout_hashes or excluded.intersection(self.rows):
            raise PermissionError('Training intake plan overlaps held-out audio')
        self.model = Path(self.cfg['model']['path']).resolve(strict=True)
        self.progress('Hashing local ASR model snapshot')
        self.model_hashes = model_files(self.model)
        self.fingerprint = model_fingerprint(self.cfg, self.model_hashes)
        self.header = {'schema': SCHEMA, 'plan_sha256': self.plan_hash,
                       'model_fingerprint': self.fingerprint,
                       'heldout_plan_sha256': self.heldout_hashes}

    def safe_destination(self, path):
        path = Path(path).resolve()
        for p in (self.root, self.receipts, self.model, self.plan, *(p for p, _ in self.bindings)):
            if path.is_relative_to(p) or p.is_relative_to(path):
                raise ValueError('Keep review/registry separate from protected input paths')
        return path

    def receipt(self, audio_hash):
        current, permission = self.rows[audio_hash]
        path = self.receipts / (receipt_identity(current, self.fingerprint, self.plan_hash) + '.json')
        if not path.exists() and not path.is_symlink() and not path.is_junction():
            return None
        path = _regular(path)
        digest = file_hash(path)
        saved = read_json(path, limit=4*1024*1024)
        validate_receipt(saved, current, permission, self.cfg, self.plan_hash, self.fingerprint)
        if file_hash(path) != digest:
            raise ValueError('Transcript receipt changed during review')
        if clip_record(self.root, current['clip']) != current:
            raise ValueError('Capture changed during review')
        version = saved['timing_evidence']['stemlab_version']
        if not re.fullmatch(r'1\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)', version) or tuple(map(int,version.split('.'))) < (1,18,2):
            raise ValueError('Require a supported official StemLab runtime receipt')
        immutable = {'audio_sha256': audio_hash, 'clip': current['clip'], 'receipt_sha256': digest,
                     'source_key': 'radio-' + audio_hash,
                     'asr_transcript': text(saved['transcript'],'ASR transcript',16000,preserve=True),
                     'stemlab_version': version}
        return immutable, path

    def verify(self):
        self.progress('Rechecking pinned plan, held-out plans and model files')
        if (file_hash(self.plan) != self.plan_hash or model_files(self.model) != self.model_hashes
                or any(file_hash(p) != h for p,h in self.bindings)):
            raise ValueError('Review input identities changed')


def init_review(root, plan, receipts, output, *, heldout, progress=None, previous=None):
    inputs = Inputs(root, plan, receipts, heldout, progress)
    if output is not None:
        output = inputs.safe_destination(output)
        if output.exists():
            raise FileExistsError('Choose a new transcript review manifest')
    previous_rows = {}
    independence = None
    previous_hash = None
    if previous is not None:
        previous = inputs.safe_destination(_regular(previous))
        previous_hash = file_hash(previous)
        old = read_json(previous, limit=MAX_REVIEW)
        if (set(old) != set(inputs.header)|{'independence_evidence','cases'}
                or any(old.get(k) != v for k,v in inputs.header.items())
                or not isinstance(old['cases'],list) or not 1 <= len(old['cases']) <= len(inputs.rows)):
            raise ValueError('Previous review does not match the pinned inputs')
        independence = old['independence_evidence']
        if independence is not None:
            text(independence,'held-out independence evidence',2000)
        for row in old['cases']:
            if not isinstance(row,dict) or row.get('decision') not in ('pending','rejected','approved'):
                raise ValueError('Invalid previous review decision')
            audio = row.get('audio_sha256')
            if not isinstance(audio,str) or audio not in inputs.rows or audio in previous_rows:
                raise ValueError('Unknown or duplicate previous review audio identity')
            previous_rows[audio] = row
        if file_hash(previous) != previous_hash:
            raise ValueError('Previous review changed while reading')
    rows, bindings = [], []
    counts = Counter()
    added = preserved = 0
    for index, audio in enumerate(inputs.rows, 1):
        inputs.progress(f'Checking transcript {index}/{len(inputs.rows)}')
        found = inputs.receipt(audio)
        if found is None:
            if audio in previous_rows:
                raise ValueError('Previously reviewed transcript receipt is missing')
            continue
        immutable, path = found
        if audio in previous_rows:
            row = previous_rows[audio]
            if set(row) != set(immutable)|EDITABLE or any(row.get(k) != v for k,v in immutable.items()):
                raise ValueError('Immutable previous review evidence changed')
            preserved += 1
        else:
            row = {**immutable, **dict.fromkeys(EDITABLE), 'decision':'pending',
                   'whole_clip_confirmed':False}
            added += 1
        rows.append(row)
        counts[row['decision']] += 1
        bindings.append((path, immutable['receipt_sha256']))
    inputs.verify()
    if (any(file_hash(p) != h for p,h in bindings)
            or any(clip_record(inputs.root, inputs.rows[row['audio_sha256']][0]['clip'])
                   != inputs.rows[row['audio_sha256']][0] for row in rows)):
        raise ValueError('Capture or transcript receipt changed during review initialization')
    if not rows and output is not None:
        raise ValueError('No completed transcript receipts to review')
    manifest = {**inputs.header, 'independence_evidence':independence, 'cases':rows}
    if len(canonical(manifest).encode('utf-8')) + 1 > MAX_REVIEW:
        raise ValueError('Review manifest exceeds size limit; use a smaller transcription plan')
    if previous is not None and file_hash(previous) != previous_hash:
        raise ValueError('Previous review changed during refresh')
    if output is None:
        return {'planned':len(inputs.rows), 'completed':len(rows),
                'pending':counts['pending'], 'approved':counts['approved'],
                'rejected':counts['rejected'], 'new':added, 'preserved':preserved,
                'missing':len(inputs.rows)-len(rows), 'training_cases_created':0,
                'training_authorized':False,
                'next_action':(('init-review-manifest' if previous is None else 'refresh-review-manifest') if added else
                               'review-pending-transcripts' if counts['pending'] else
                               'import-approved-transcripts' if counts['approved'] else
                               'collect-remaining-transcripts' if len(rows)<len(inputs.rows)
                               else 'no-pending-review')}
    write_jsonl(output, [manifest])
    if previous is None:
        return {'pending':len(rows), 'missing':len(inputs.rows)-len(rows), 'training_cases_created':0}
    return {'pending':counts['pending'], 'approved':counts['approved'], 'rejected':counts['rejected'],
            'new':added, 'preserved':preserved, 'missing':len(inputs.rows)-len(rows),
            'training_cases_created':0, 'training_authorized':False,
            'next_action':('review-pending-transcripts' if counts['pending'] else
                           'import-approved-transcripts' if counts['approved'] else
                           'collect-remaining-transcripts' if len(rows)<len(inputs.rows) else 'no-pending-review')}


def refresh_review(root, plan, receipts, previous, output, *, heldout, progress=None):
    """Discover completed receipts for the same pinned plan; never overwrite review edits."""
    return init_review(root, plan, receipts, output, heldout=heldout, progress=progress, previous=previous)


def review_status(root, plan, receipts, *, heldout, previous=None, progress=None):
    """Validate the same evidence as refresh, but never publish a review manifest."""
    return init_review(root, plan, receipts, None, heldout=heldout,
                       previous=previous, progress=progress)


def import_review(root, plan, receipts, review, registry, *, heldout, progress=None):
    inputs = Inputs(root, plan, receipts, heldout, progress)
    review = inputs.safe_destination(_regular(review))
    registry = inputs.safe_destination(_regular(registry))
    if review == registry:
        raise ValueError('Review manifest and registry must be separate')
    before = file_hash(review)
    obj = read_json(review, limit=MAX_REVIEW)
    if (set(obj) != set(inputs.header)|{'independence_evidence','cases'}
            or any(obj.get(k) != v for k,v in inputs.header.items())
            or not isinstance(obj['cases'],list) or not 1 <= len(obj['cases']) <= len(inputs.rows)):
        raise ValueError('Review manifest does not match pinned inputs')
    independence = text(obj['independence_evidence'],'held-out independence evidence',2000)
    if len(independence) < 20:
        raise ValueError('Attest disjoint held-out speakers and source groups')
    seen, ready, counts = set(), [], Counter()
    for index,row in enumerate(obj['cases'],1):
        inputs.progress(f'Validating review row {index}/{len(obj["cases"])}')
        if not isinstance(row,dict) or row.get('decision') not in ('pending','rejected','approved'):
            raise ValueError('Require explicit transcript review decisions')
        audio = row.get('audio_sha256')
        if not isinstance(audio,str) or audio not in inputs.rows or audio in seen:
            raise ValueError('Unknown or duplicate review audio identity')
        seen.add(audio)
        counts[row['decision']] += 1
        if row['decision'] != 'approved':
            continue
        found = inputs.receipt(audio)
        if found is None:
            raise ValueError('Approved review requires the original transcript receipt')
        immutable, path = found
        if set(row) != set(immutable)|EDITABLE or any(row.get(k) != v for k,v in immutable.items()):
            raise ValueError('Immutable transcript review evidence changed')
        if row['whole_clip_confirmed'] is not True:
            raise PermissionError('Confirm one attributed speaker and reviewed speech for the entire clip')
        corrected = text(row['corrected_transcript'],'human-corrected transcript',16000,preserve=True)
        reviewer = text(row['reviewer'],'reviewer',160)
        attribution = text(row['attribution_evidence'],'speaker attribution evidence',600)
        note = text(row['review_note'],'review note',600)
        if min(len(attribution),len(note)) < 10:
            raise ValueError('Require substantive human attribution and review evidence')
        if (row['dialect'] not in DIALECTS or row['era'] not in ERAS or row['register'] not in REGISTERS
                or row['material_kind'] not in ('conversation','interview')):
            raise ValueError('Select reviewed dialect, era, register and natural speech kind')
        Style(dialect=row['dialect'], era=row['era'], register=row['register'], year=row['year'])
        speaker, grant_id = key(row['speaker']), key(row['grant_id'])
        audit = hashlib.sha256(canonical({'row':row,'independence':independence}).encode()).hexdigest()
        # The original ASR alignment describes the machine hypothesis, not the
        # human correction. Bind its receipt hash without copying those timings.
        context = (f'Human-reviewed whole radio clip; ASR receipt SHA-256 {immutable["receipt_sha256"]}; '
                   f'review SHA-256 {audit}; reviewer: {reviewer}; attribution: {attribution}; '
                   f'note: {note}')
        text(context,'source context',2048)
        ready.append((audio,path,immutable['receipt_sha256'],dict(speaker=speaker,dialect=row['dialect'],
            grant_id=grant_id,source_key=immutable['source_key'],segment_id='whole-clip',transcript=corrected,
            era=row['era'],year=row['year'],register=row['register'],material_kind=row['material_kind'],context=context)))
    if not ready or len(ready)>100:
        raise ValueError('Approve between 1 and 100 reviewed clips per import')
    inputs.verify()
    if file_hash(review)!=before:
        raise ValueError('Review changed during validation')
    reg = Registry(registry)
    # Validate all grants and certifications before adding any pending sample.
    with closing(reg.connect()) as db:
        for _,_,_,v in ready:
            grant = reg._grant(db,v['grant_id'],v['speaker'],v['source_key'])
            if grant['rights']=='documented-exception':
                raise PermissionError('Research-exception material cannot enter paired training intake')
            if not db.execute('SELECT 1 FROM certifications WHERE speaker=? AND dialect=? AND withdrawn IS NULL',
                              (v['speaker'],v['dialect'])).fetchone():
                raise PermissionError('Require an existing speaker certification')
    results = []
    for i,(audio,path,h,v) in enumerate(ready,1):
        inputs.progress(f'Importing reviewed clip {i}/{len(ready)} into pending registry')
        current,_ = inputs.rows[audio]
        if (file_hash(review)!=before or file_hash(inputs.plan)!=inputs.plan_hash or file_hash(path)!=h
                or clip_record(inputs.root,current['clip'])!=current
                or any(file_hash(p)!=digest for p,digest in inputs.bindings)):
            raise ValueError('Inputs changed before pending registry intake')
        # Registry rechecks the live grant and certification in its own transaction.
        result = reg.ingest(**v)
        results.append({'audio_sha256':audio,'sample_id':result['id'],'status':result['status']})
    return {'decisions':dict(counts),'samples':results,'training_cases_created':0,'training_authorized':False}
