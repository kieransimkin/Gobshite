"""Bounded counts of current approved research clips, not training permission."""
from collections import Counter
from datetime import datetime, timezone
import json
from importlib.resources import files

from . import synthesis_qualification as q
from . import synthesis_linguistic_coverage as linguistic
from .synthesis_corpus import Corpus
from .synthesis_shared import normalize_word

SCHEMA = 'gobshite.synthesis-research-coverage.v1'
MAX_ROWS = 500
MAX_BYTES = 128 * 1024**2


def profiles():
    return json.loads(files('gobshite.data').joinpath('dialects.json').read_text(encoding='utf-8'))


def clip_hits(record, review, entries):
    """Reviewed text and provisional acoustic matches are separate evidence."""
    words = q.tokens(review['transcript'])
    verified = set()
    for key, target in entries.items():
        if target['kind'] != 'phrase':
            continue
        # Use the same punctuation/apostrophe normalization on both sides.
        needle = [normalize_word(t).replace('’', "'") for t in target['tokens']]
        n = len(needle)
        if any(words[i:i+n] == needle for i in range(len(words)-n+1)):
            verified.add(key)
    acoustic = {key: target for key, target in entries.items() if target['kind'] != 'phrase'}
    if not acoustic:
        return verified, set()
    src, clip, observed = record['source'], record['candidate'], record['observations']
    if observed['scope'] != [clip['start'], clip['end']]:
        raise ValueError('Acoustic coverage differs from approved clip scope')
    obs = {**observed, 'rate':src['rate'], 'start':clip['start'], 'end':clip['end']}
    return verified, linguistic.features(obs, acoustic)


def measure(corpus, targets, *, qualification_report, qualification_sha256, limit=MAX_ROWS):
    """Validate bounded current approved entries with the existing export gate.

    A report describes one pinned qualification and a bounded sample only.
    It contains no raw PCM, transcript, speaker aliases or individual clip IDs.
    """
    if not isinstance(corpus, Corpus) or not corpus.research_only:
        raise PermissionError('Require the separate research-only corpus')
    if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
        raise ValueError('Bound corpus coverage scan')
    q.sha(qualification_sha256)
    if q.digest(qualification_report) != qualification_sha256:
        raise ValueError('Qualification pin differs')
    profile_map = profiles()
    region_map = {k:v['region'].lower().replace(' ', '-') for k,v in profile_map.items()
                  if v['kind'] == 'regional-target'}
    targets = linguistic.targets(targets, set(region_map.values()))
    regions = {r:{'approved_clips':0, 'approved_seconds':0.,
                  'targets':{k:{'target_clips':t['min_clips'],
                                'reviewed_phrase_clips':0,
                                'provisional_acoustic_clips':0}
                             for k,t in entries.items()}}
               for r,entries in targets.items()}
    scanned = used = stale = other = unassigned = 0
    checked_grants = set()
    with corpus.tx() as db:
        rows = db.execute("""SELECT clips.id, clips.grant_id,
                    length(clips.pcm), length(CAST(clips.body AS BLOB)),
                    length(CAST(clips.review AS BLOB))
                    FROM clips WHERE decision='approved' ORDER BY clips.id LIMIT ?""",
                          (limit+1,)).fetchall()
        for key, grant_id, pcm_size, body_size, review_size in rows[:limit]:
            if any(type(n) is not int or n <= 0 for n in (pcm_size,body_size,review_size)):
                raise ValueError('Invalid approved clip storage sizes')
            if used+pcm_size+body_size+review_size > MAX_BYTES:
                break
            used += pcm_size+body_size+review_size
            grant_row = db.execute('SELECT body,revoked FROM grants WHERE id=?',(grant_id,)).fetchone()
            if grant_row is None:
                raise ValueError('Approved clip missing grant')
            grant = json.loads(grant_row['body'])
            if q.digest(grant) != grant_id:
                raise ValueError('Grant data changed')
            scanned += 1
            if grant_row['revoked'] is not None or datetime.fromisoformat(grant['expires_utc']) <= datetime.now(timezone.utc):
                stale += 1
                continue
            body_pin = db.execute("SELECT json_extract(body,'$.qualification_sha256') FROM clips WHERE id=?",(key,)).fetchone()[0]
            if body_pin != qualification_sha256:
                other += 1
                continue
            entry, pcm = corpus._entry(db,key,qualification_report,qualification_sha256)
            del pcm
            checked_grants.add(grant_id)
            record, review = entry['record'], entry['review']
            region = region_map.get(review['dialect'])
            if region not in regions:
                unassigned += 1
                continue
            out = regions[region]
            out['approved_clips'] += 1
            out['approved_seconds'] += entry['audio']['frames']/entry['audio']['sample_rate']
            reviewed, provisional = clip_hits(record,review,targets[region])
            for ident in reviewed:
                out['targets'][ident]['reviewed_phrase_clips'] += 1
            for ident in provisional:
                out['targets'][ident]['provisional_acoustic_clips'] += 1
        for grant_id in checked_grants:
            corpus._active(db,grant_id)
    for region, out in regions.items():
        for ident, target in out['targets'].items():
            kind = targets[region][ident]['kind']
            target['count_basis'] = 'reviewed-transcript' if kind == 'phrase' else 'provisional-acoustic'
            count = target['reviewed_phrase_clips'] if kind == 'phrase' else target['provisional_acoustic_clips']
            target['shortfall_clips'] = max(0,target['target_clips']-count)
    return {'schema':SCHEMA,'qualification_sha256':qualification_sha256,
            'targets_sha256':q.digest(targets),'profiles_sha256':q.digest(profile_map),
            'scanned_approved_rows':scanned,'excluded_revoked_or_expired':stale,
            'excluded_other_qualification':other,'excluded_unassigned_region':unassigned,
            'truncated':len(rows)>scanned,'regions':regions,
            'training_authorized':False,'acoustic_matches_verified':False}


def baseline(report, targets):
    """Only a complete single-qualification scan can steer the shortlist."""
    if (report['schema'] != SCHEMA or report['targets_sha256'] != q.digest(targets)
            or report['training_authorized'] is not False or report['truncated']
            or report['excluded_other_qualification']):
        raise ValueError('Require complete research corpus coverage for this inventory and qualification')
    return {region:Counter({key:(v['reviewed_phrase_clips'] if v['count_basis']=='reviewed-transcript'
                                 else v['provisional_acoustic_clips'])
                            for key,v in row['targets'].items()})
            for region,row in report['regions'].items()}
