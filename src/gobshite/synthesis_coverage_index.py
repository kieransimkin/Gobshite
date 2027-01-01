"""Default incremental research corpus coverage; never a training authorization."""
from datetime import datetime, timezone
import json
import math

from . import synthesis_qualification as q
from . import synthesis_linguistic_coverage as linguistic
from . import synthesis_research_coverage as coverage
from .synthesis_corpus import Corpus, encoded

SCHEMA = 'gobshite.synthesis-coverage-index.v3'
LEGACY_SCHEMA = 'gobshite.synthesis-coverage-index.v1'
LEGACY_SCHEMAS = (LEGACY_SCHEMA, 'gobshite.synthesis-coverage-index.v2')
MAX_BATCH = 128
MAX_BYTES = 128 * 1024**2
TABLES = {'grants', 'clips', 'coverage_policy', 'coverage_entries'}
TRIGGERS = {
    'coverage_clip_update': """CREATE TRIGGER coverage_clip_update AFTER UPDATE ON clips
        BEGIN DELETE FROM coverage_entries WHERE clip_id=OLD.id; END""",
    'coverage_grant_update': """CREATE TRIGGER coverage_grant_update AFTER UPDATE ON grants
        BEGIN DELETE FROM coverage_entries WHERE grant_id=OLD.id; END""",
}
INDEXES = {'coverage_grant_idx': 'CREATE INDEX coverage_grant_idx ON coverage_entries(grant_id)'}


def check_schema(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    from . import youtube_efficiency_corpus_index as efficiency
    extended=efficiency.check(db)
    if tables != TABLES | ({efficiency.TABLE} if extended else set()):
        raise ValueError('Invalid research coverage tables')
    for kind, expected in (('trigger', TRIGGERS), ('index', INDEXES)):
        actual = {r[0]:r[1] for r in db.execute(
            "SELECT name,sql FROM sqlite_master WHERE type=? AND name LIKE 'coverage_%'",(kind,))}
        if actual != expected:
            raise ValueError('Invalid coverage invalidation schema')


def _research(corpus):
    if not isinstance(corpus, Corpus) or not corpus.research_only:
        raise PermissionError('Require a separate research corpus')


def _policy(targets, qualification_report, qualification_sha256):
    q.sha(qualification_sha256)
    if q.digest(qualification_report) != qualification_sha256:
        raise ValueError('Qualification pin differs')
    # Validate the report itself even if the corpus is empty.
    q.check(qualification_report, pipeline_sha256=qualification_report['pipeline_sha256'],
            expected_sha256=qualification_sha256, pcm_sha256='0'*64, group_sha256='0'*64)
    profiles = coverage.profiles()
    region_map = {k:v['region'].lower().replace(' ', '-') for k,v in profiles.items()
                  if v['kind']=='regional-target'}
    targets = linguistic.targets(targets,set(region_map.values()))
    policy = {'schema':SCHEMA,'targets_sha256':q.digest(targets),
              'profiles_sha256':q.digest(profiles),'qualification_sha256':qualification_sha256}
    return policy, region_map


def ensure_schema(db):
    """Install derived index tables in the existing registry transaction."""
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version == 2:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables != {'grants', 'clips'}:
            raise ValueError('Invalid research corpus registry')
        db.execute('CREATE TABLE coverage_policy (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)')
        db.execute("""CREATE TABLE coverage_entries (
            clip_id TEXT PRIMARY KEY REFERENCES clips(id) ON DELETE CASCADE,
            grant_id TEXT NOT NULL REFERENCES grants(id) ON DELETE CASCADE,
            expires_utc TEXT NOT NULL, body TEXT NOT NULL)""")
        for sql in (*TRIGGERS.values(), *INDEXES.values()):
            db.execute(sql)
        db.execute('PRAGMA user_version=3')
    elif version != 3:
        raise ValueError('Unexpected research registry version')
    check_schema(db)


def initialize(corpus, targets, *, qualification_report, qualification_sha256):
    """Compatibility entry point; normal refresh/report bind the policy automatically."""
    _research(corpus)
    policy,_ = _policy(targets,qualification_report,qualification_sha256)
    with corpus.tx() as db:
        _check_policy(db,policy,targets)
    return q.digest(policy)


def policy_record(policy, targets):
    """Retain the inventory without changing the existing policy identity."""
    if q.digest(targets) != policy['targets_sha256']:
        raise ValueError('Coverage target inventory differs')
    return {**policy,'target_inventory':targets}


def unpack_policy(record):
    """Accept legacy digest-only rows; reject any mismatched stored inventory."""
    if not isinstance(record,dict):
        raise ValueError('Invalid coverage policy')
    policy={k:v for k,v in record.items() if k!='target_inventory'}
    if set(policy)!={'schema','targets_sha256','profiles_sha256','qualification_sha256'}:
        raise ValueError('Invalid coverage policy fields')
    targets=record.get('target_inventory')
    if 'target_inventory' in record and (
            not isinstance(targets,dict) or q.digest(targets)!=policy['targets_sha256']):
        raise ValueError('Coverage target inventory differs')
    return policy,targets


def _check_policy(db, policy, targets):
    ensure_schema(db)
    record=policy_record(policy,targets)
    row = db.execute('SELECT body FROM coverage_policy WHERE id=1').fetchone()
    if row is None:
        if db.execute('SELECT 1 FROM coverage_entries LIMIT 1').fetchone() is not None:
            raise ValueError('Unbound coverage index contains derived entries')
        db.execute('INSERT INTO coverage_policy VALUES(1,?)',(encoded(record),))
        return
    previous,inventory=unpack_policy(json.loads(row[0]))
    if previous != policy:
        if not any(previous == {**policy,'schema':old} for old in LEGACY_SCHEMAS):
            raise ValueError('Coverage index policy changed; reset explicitly')
        # Preserve the existing legacy-index rebuild semantics.
        db.execute('DELETE FROM coverage_entries')
        db.execute('UPDATE coverage_policy SET body=? WHERE id=1',(encoded(record),))
    elif inventory is None:
        # Same exact policy: enrich metadata without discarding cached entries.
        db.execute('UPDATE coverage_policy SET body=? WHERE id=1',(encoded(record),))

def reset(corpus, targets, *, qualification_report, qualification_sha256):
    """Discard derived counts only; leave corpus clips, grants and review untouched."""
    _research(corpus)
    policy,_ = _policy(targets,qualification_report,qualification_sha256)
    with corpus.tx() as db:
        ensure_schema(db)
        db.execute('DELETE FROM coverage_entries')
        db.execute('INSERT INTO coverage_policy VALUES(1,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',
                   (encoded(policy_record(policy,targets)),))
    return q.digest(policy)


def refresh(corpus, targets, *, qualification_report, qualification_sha256, limit=32):
    """Hash audio for uncached or metrics-unenriched approved clips, in bounded transactions."""
    _research(corpus)
    if type(limit) is not int or not 1 <= limit <= MAX_BATCH:
        raise ValueError('Bound coverage refresh batch')
    policy,region_map = _policy(targets,qualification_report,qualification_sha256)
    processed = used = 0
    with corpus.tx() as db:
        _check_policy(db,policy,targets)
        rows = db.execute("""SELECT c.id,c.grant_id,length(c.pcm),
            length(CAST(c.body AS BLOB)),length(CAST(c.review AS BLOB))
            FROM clips c LEFT JOIN coverage_entries i ON i.clip_id=c.id
            WHERE c.decision='approved' AND (i.clip_id IS NULL OR
                (json_extract(i.body,'$.status')='counted' AND (json_type(i.body,'$.speech_metrics') IS NULL
                  OR json_type(i.body,'$.youtube_publisher') IS NULL
                  OR json_type(i.body,'$.word_timing') IS NULL)))
            ORDER BY (i.clip_id IS NOT NULL),c.id LIMIT ?""",(limit,)).fetchall()
        for key, grant_id, pcm_size, body_size, review_size in rows:
            if any(type(n) is not int or n <= 0 for n in (pcm_size,body_size,review_size)):
                raise ValueError('Invalid approved clip sizes')
            size = pcm_size+body_size+review_size
            if size > MAX_BYTES:
                raise ValueError('Single approved clip exceeds refresh budget')
            if used+size > MAX_BYTES:
                break
            used += size
            grant_row = db.execute('SELECT body,revoked FROM grants WHERE id=?',(grant_id,)).fetchone()
            if grant_row is None:
                raise ValueError('Approved clip missing grant')
            grant = json.loads(grant_row['body'])
            if q.digest(grant) != grant_id:
                raise ValueError('Grant data changed')
            expires = grant['expires_utc']
            expiry = datetime.fromisoformat(expires)
            if grant_row['revoked'] is not None or expiry <= datetime.now(timezone.utc):
                item = {'status':'stale'}
            elif db.execute("SELECT json_extract(body,'$.qualification_sha256') FROM clips WHERE id=?",(key,)).fetchone()[0] != qualification_sha256:
                item = {'status':'other'}
            else:
                entry,pcm = corpus._entry(db,key,qualification_report,qualification_sha256)
                del pcm
                region = region_map.get(entry['review']['dialect'])
                if region not in targets:
                    item = {'status':'unassigned'}
                else:
                    reviewed, provisional = coverage.clip_hits(entry['record'],entry['review'],targets[region])
                    from .synthesis_source_outcomes import attribution
                    from .synthesis_diversity import extract
                    from .synthesis_speech_metrics import summarize
                    from .synthesis_youtube_outcomes import publisher
                    from .synthesis_timing_feedback import extract as timing_extract
                    item = {'status':'counted','region':region,
                            'speech_metrics':summarize(entry),
                            'youtube_publisher':publisher(entry['record']),
                            'word_timing':timing_extract(entry),
                            'attribution':attribution(entry['record']),
                            'diversity':extract(entry['record'],entry['review']),
                            'seconds':entry['audio']['frames']/entry['audio']['sample_rate'],
                            'reviewed':sorted(reviewed),'provisional':sorted(provisional)}
            db.execute('''INSERT INTO coverage_entries VALUES(?,?,?,?)
                ON CONFLICT(clip_id) DO UPDATE SET grant_id=excluded.grant_id,
                expires_utc=excluded.expires_utc,body=excluded.body''',(key,grant_id,expires,encoded(item)))
            processed += 1
    return {'processed':processed,'input_bytes':used,'policy_sha256':q.digest(policy)}


def report(corpus, targets, *, qualification_report, qualification_sha256,
           sources=None, as_of=None):
    """Aggregate compact index records without accessing native audio or text."""
    _research(corpus)
    policy,_ = _policy(targets,qualification_report,qualification_sha256)
    regions = {r:{'approved_clips':0,'approved_seconds':0.,
        'targets':{k:{'target_clips':t['min_clips'],'reviewed_phrase_clips':0,
                      'provisional_acoustic_clips':0} for k,t in entries.items()}}
        for r,entries in targets.items()}
    from .synthesis_source_outcomes import Outcomes
    outcomes = Outcomes(sources,as_of) if sources is not None else None
    from .synthesis_diversity import Diversity
    diversity = Diversity(regions)
    from .synthesis_target_diversity import Coverage as TargetDiversity
    target_diversity = TargetDiversity(targets)
    from .synthesis_youtube_outcomes import Outcomes as YouTubeOutcomes
    youtube = YouTubeOutcomes()
    from .synthesis_timing_feedback import Coverage as TimingCoverage
    timing = TimingCoverage(regions)
    scanned = stale = other = unassigned = 0
    with corpus.tx() as db:
        _check_policy(db,policy,targets)
        remaining = db.execute("""SELECT count(*) FROM clips c LEFT JOIN coverage_entries i
            ON i.clip_id=c.id WHERE c.decision='approved' AND i.clip_id IS NULL""").fetchone()[0]
        now = datetime.now(timezone.utc)
        for row in db.execute("""SELECT i.body,i.expires_utc,g.revoked
            FROM coverage_entries i JOIN clips c ON c.id=i.clip_id
            JOIN grants g ON g.id=i.grant_id WHERE c.decision='approved'"""):
            scanned += 1
            item = json.loads(row['body'])
            if row['revoked'] is not None or datetime.fromisoformat(row['expires_utc']) <= now or item['status']=='stale':
                stale += 1
            elif item['status']=='other':
                other += 1
            elif item['status']=='unassigned':
                unassigned += 1
            elif item['status']=='counted':
                out = regions[item['region']]
                seconds = item['seconds']
                if type(seconds) not in (int,float) or not math.isfinite(seconds) or not 0<seconds<=60:
                    raise ValueError('Invalid cached duration')
                out['approved_clips'] += 1
                out['approved_seconds'] += seconds
                diversity.add(item['region'],seconds,item['diversity'])
                target_diversity.add(item)
                youtube.add(item)
                timing.add(item)
                if outcomes is not None:
                    outcomes.add(item)
                for ident in item['reviewed']:
                    out['targets'][ident]['reviewed_phrase_clips'] += 1
                for ident in item['provisional']:
                    out['targets'][ident]['provisional_acoustic_clips'] += 1
            else:
                raise ValueError('Unknown coverage index entry')
    for region,out in regions.items():
        for ident,target in out['targets'].items():
            phrase = targets[region][ident]['kind']=='phrase'
            target['count_basis']='reviewed-transcript' if phrase else 'provisional-acoustic'
            count=target['reviewed_phrase_clips'] if phrase else target['provisional_acoustic_clips']
            target['shortfall_clips']=max(0,target['target_clips']-count)
    result = {'schema':coverage.SCHEMA,**{k:policy[k] for k in ('qualification_sha256','targets_sha256','profiles_sha256')},
            'scanned_approved_rows':scanned,'excluded_revoked_or_expired':stale,
            'excluded_other_qualification':other,'excluded_unassigned_region':unassigned,
            'truncated':bool(remaining),'unindexed_approved_rows':remaining,
            'coverage_index_sha256':q.digest(policy),'regions':regions,
            'training_authorized':False,'acoustic_matches_verified':False}
    result['diversity'] = diversity.report()
    result['target_alias_coverage'] = target_diversity.report(policy['targets_sha256'])
    result['youtube_publisher_outcomes'] = youtube.report()
    result['word_timing_coverage'] = timing.report(policy['targets_sha256'])
    if outcomes is not None:
        result['source_outcomes'] = outcomes.report()
        result['source_shares'] = diversity.source_shares(sources)
    return result


def current(corpus, targets, *, qualification_report, qualification_sha256, limit=32,
            sources=None, as_of=None):
    """Advance the default index by one bounded batch and report current coverage."""
    options = dict(qualification_report=qualification_report,
                   qualification_sha256=qualification_sha256)
    progress = refresh(corpus, targets, limit=limit, **options)
    result = report(corpus, targets, **options, sources=sources, as_of=as_of)
    result['refresh'] = progress
    return result
