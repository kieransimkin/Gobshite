"""Evaluate held-out, human-reviewed radio transcripts without new inference."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import math
from pathlib import Path
import re
import unicodedata

from .dataset import write_jsonl
from .geezer_media import file_hash
from .radio_acoustic import read_json
from .radio_review import clip_record
from .radio_transcription import load_plan, model_files, model_fingerprint, receipt_identity, validate_receipt

SCHEMA = 'gobshite.radio-transcript-reference.v1'
MIN_CLIPS = 30
MIN_GROUPS = 10
MAX_WORDS = 1000
HEX = re.compile(r'[0-9a-f]{64}')


def words(text):
    if not isinstance(text, str) or len(text) > 16000:
        raise ValueError('Invalid or oversized transcript text')
    text = unicodedata.normalize('NFKC', text).casefold().replace('’', "'")
    tokens = re.findall(r"[^\W_]+(?:'[^\W_]+)*", text, flags=re.UNICODE)
    if len(tokens) > MAX_WORDS:
        raise ValueError('Too many words for one evaluation clip')
    return tokens


def distance(reference, hypothesis):
    """Unit-cost word edit distance; O(min(n,m)) working storage."""
    if len(reference) < len(hypothesis):
        reference, hypothesis = hypothesis, reference
    previous = list(range(len(hypothesis) + 1))
    for i, token in enumerate(reference, 1):
        current = [i]
        for j, other in enumerate(hypothesis, 1):
            current.append(min(current[-1]+1, previous[j]+1, previous[j-1]+(token != other)))
        previous = current
    return previous[-1]


def reference_rows(path, plan_hash, captures):
    data = read_json(path, limit=4*1024*1024)
    if (not isinstance(data, dict) or set(data) != {'schema', 'plan_sha256', 'independence_evidence', 'cases'}
            or data['schema'] != SCHEMA or data['plan_sha256'] != plan_hash
            or not isinstance(data['independence_evidence'], str)
            or not 20 <= len(data['independence_evidence'].strip()) <= 2000
            or not isinstance(data['cases'], list) or len(data['cases']) != len(captures)):
        raise ValueError('Require independent human references for every clip in the pinned evaluation plan')
    refs = {}
    for row in data['cases']:
        if (not isinstance(row, dict) or set(row) != {'audio_sha256', 'reference', 'group', 'rights_evidence'}
                or not isinstance(row['audio_sha256'], str) or not HEX.fullmatch(row['audio_sha256'])
                or row['audio_sha256'] not in captures or row['audio_sha256'] in refs
                or not isinstance(row['group'], str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', row['group'])
                or not isinstance(row['rights_evidence'], str) or not 10 <= len(row['rights_evidence'].strip()) <= 2000):
            raise ValueError('Require unique source-bound references, independent groups and evaluation rights')
        tokens = words(row['reference'])
        if not tokens:
            raise ValueError('Reference must contain reviewed speech words')
        refs[row['audio_sha256']] = (tokens, hashlib.sha256(row['group'].encode()).hexdigest())
    return refs


def evaluate(root, plan, receipts, references, output, *, max_wer, progress=None):
    if type(max_wer) not in (int, float) or not math.isfinite(max_wer) or not 0 < max_wer <= 1:
        raise ValueError('Specify an explicit maximum WER fraction between zero and one')
    root, plan, receipts, references = (Path(p).resolve(strict=True) for p in (root, plan, receipts, references))
    output = Path(output).resolve()
    if not receipts.is_dir() or output.exists():
        raise FileExistsError('Choose an existing receipt directory and a new evaluation report')
    if any(output.is_relative_to(p) for p in (root, plan, receipts, references)):
        raise ValueError('Keep evaluation report separate from source and receipt inputs')
    if receipts.is_relative_to(root) or root.is_relative_to(receipts):
        raise ValueError('Keep transcript receipts separate from capture root')
    def report(message):
        if progress is not None:
            progress(message)
    report('Validating capture plan and reviewed references')
    plan_hash, refs_hash = file_hash(plan), file_hash(references)
    cfg, rows = load_plan(plan, root)
    refs = reference_rows(references, plan_hash, {r['audio_sha256'] for r, _ in rows})
    model = Path(cfg['model']['path']).resolve(strict=True)
    if output.is_relative_to(model):
        raise ValueError('Keep evaluation report outside the model snapshot')
    report('Hashing local ASR model snapshot')
    hashes = model_files(model)
    fingerprint = model_fingerprint(cfg, hashes)
    outcomes = []
    groups = defaultdict(Counter)
    versions = set()
    flags = Counter()
    totals = Counter()
    bindings = []
    for index, (current, permission) in enumerate(rows, 1):
        report(f'Checking transcript receipt {index}/{len(rows)}')
        ident = receipt_identity(current, fingerprint, plan_hash)
        dest = receipts / (ident + '.json')
        reference, group = refs[current['audio_sha256']]
        if dest.is_symlink() or dest.is_junction():
            raise ValueError('Evaluation receipt must be a local regular file')
        if not dest.exists():
            outcomes.append({'audio_sha256':current['audio_sha256'], 'group':group, 'status':'missing',
                             'reference_words':len(reference)})
            continue
        if not dest.is_file():
            raise ValueError('Evaluation receipt must be a local regular file')
        before = file_hash(dest)
        saved = read_json(dest, limit=4*1024*1024)
        validate_receipt(saved, current, permission, cfg, plan_hash, fingerprint)
        if file_hash(dest) != before:
            raise ValueError('Transcript receipt changed during evaluation')
        bindings.append((dest, before))
        evidence = saved['timing_evidence']
        version = evidence['stemlab_version']
        versions.add(version)
        hypothesis = words(saved['transcript'])
        errors = distance(reference, hypothesis)
        segments = evidence['segments']
        timed = sum(bool(s['words']) for s in segments)
        word_count = sum(len(s['words']) for s in segments)
        low = sum(w['probability'] < .5 for s in segments for w in s['words'])
        known_flags = {'decoder-repetition', 'language-mismatch', 'timestamp-beyond-crop',
                       'low-word-confidence', 'missing-word-timing'}
        for flag in {f if f in known_flags else 'other' for f in evidence['flags']}:
            flags[flag] += 1
        totals.update(errors=errors, reference_words=len(reference), segments=len(segments),
                      timed_segments=timed, timed_words=word_count, low_confidence_words=low)
        groups[group].update(errors=errors, reference_words=len(reference))
        outcomes.append({'audio_sha256':current['audio_sha256'], 'group':group, 'status':'scored',
                         'receipt_sha256':before, 'stemlab_version':version,
                         'reference_words':len(reference), 'hypothesis_words':len(hypothesis),
                         'word_errors':errors, 'segments':len(segments), 'timed_segments':timed,
                         'timed_words':word_count, 'low_confidence_words':low})
    report('Rechecking input identities and calculating held-out metrics')
    if (file_hash(plan) != plan_hash or file_hash(references) != refs_hash or model_files(model) != hashes
            or any(clip_record(root, r['clip']) != r for r, _ in rows)
            or any(file_hash(p) != h for p, h in bindings)):
        raise ValueError('Evaluation inputs changed')
    complete = len(bindings) == len(rows)
    coverage = len(bindings) >= MIN_CLIPS and len(groups) >= MIN_GROUPS
    wer = totals['errors']/totals['reference_words'] if totals['reference_words'] else None
    group_wer = (sum(v['errors']/v['reference_words'] for v in groups.values())/len(groups) if groups else None)
    stable = len(versions) == 1 and all(re.fullmatch(r'1\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)', v)
                                        and tuple(map(int, v.split('.'))) >= (1,18,2) for v in versions)
    passed = bool(complete and coverage and stable and wer is not None and group_wer is not None
                  and wer <= max_wer and group_wer <= max_wer)
    result = {'schema':'gobshite.radio-transcript-evaluation.v1', 'plan_sha256':plan_hash,
              'reference_manifest_sha256':refs_hash, 'model_fingerprint':fingerprint,
              'device':cfg['device'], 'vad_mode':cfg['vad_mode'], 'stemlab_versions':sorted(versions),
              'planned':len(rows), 'scored':len(bindings), 'missing':len(rows)-len(bindings),
              'independent_groups_scored':len(groups), 'complete':complete, 'coverage_passed':coverage,
              'single_supported_runtime':stable, 'max_wer':max_wer, 'wer':wer, 'group_balanced_wer':group_wer,
              'metrics':dict(totals), 'quality_flag_counts':dict(flags), 'passes':passed,
              'training_authorized':False, 'outcomes':outcomes,
              'limitations':'Operator-attested held-out references and groups. WER ignores case and punctuation, not dialect word differences. Timing coverage is not alignment accuracy. A pass applies only to this receipt set; it does not authorize training or establish regional identity.'}
    write_jsonl(output, [result])
    return {k:v for k,v in result.items() if k != 'outcomes'}
