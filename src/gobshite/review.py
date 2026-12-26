"""Local append-only review decisions, blinded comparisons and joint SFT/DPO export.

No model execution, network calls, or automatic approval. A journal is private data.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .batch import canonical, connect, digest, now
from .dataset import check_record, prepare, write_jsonl
from .prompt import messages
from .style import Style, DIALECTS, ERAS
from .validate import validate

RIGHTS = ('original', 'public-domain', 'licensed-for-training', 'unverified')
REASONS = ('fidelity', 'structure', 'dialect', 'anachronism', 'style', 'humour',
           'repetition', 'rights', 'other')
CHECKS = ('meaning', 'dialect_era', 'style_humour')


def init(path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb'):
        pass
    try:
        with closing(connect(path)) as db, db:
            db.executescript('''
                PRAGMA user_version=1;
                CREATE TABLE candidates (
                    id TEXT PRIMARY KEY, group_id TEXT NOT NULL, dialect TEXT NOT NULL,
                    era TEXT NOT NULL, raw TEXT NOT NULL, imported_at TEXT NOT NULL
                );
                CREATE INDEX candidates_group ON candidates(group_id);
                CREATE INDEX candidates_filter ON candidates(dialect,era);
                CREATE TABLE decisions (
                    id INTEGER PRIMARY KEY, candidate TEXT NOT NULL REFERENCES candidates(id),
                    record TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE INDEX decisions_candidate ON decisions(candidate,id);
                CREATE TABLE preferences (
                    id INTEGER PRIMARY KEY, chosen INTEGER NOT NULL REFERENCES decisions(id),
                    rejected INTEGER NOT NULL REFERENCES decisions(id),
                    pair_key TEXT NOT NULL UNIQUE, reviewer TEXT NOT NULL,
                    reason TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE VIEW latest AS SELECT d.* FROM decisions d JOIN
                    (SELECT candidate,max(id) AS id FROM decisions GROUP BY candidate) t ON d.id=t.id;
            ''')
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _open(path: Path):
    db = connect(path)
    try:
        if db.execute('PRAGMA user_version').fetchone()[0] != 1 or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='candidates'"
        ).fetchone():
            raise ValueError('Not a supported Gobshite review journal')
        db.execute('PRAGMA foreign_keys=ON')
        return db
    except BaseException:
        db.close()
        raise


def _candidate(row: dict) -> tuple:
    style, source, output = check_record({**row, "review": "pending"})
    # Never trust incoming approval, validation or review metadata. Keep original
    # provenance intact and recompute validation with the current validator.
    raw = {'source_id': row['source_id'], 'source': source, 'style': style.to_dict(),
           'output': output, 'review': 'pending', 'provenance': row['provenance'],
           'validation': validate(source, output, style).to_dict()}
    external = row.get('candidate_id')
    if external is not None:
        if not isinstance(external, str) or not external.strip():
            raise ValueError('Invalid candidate_id')
        raw['upstream_candidate_id'] = external
    group = digest([source, style.to_dict()])  # exact source and all style settings
    # Fingerprint provenance, not mutable review fields or validation results.
    identity = digest([source, style.to_dict(), output, row['provenance'], external])
    return identity, group, style.dialect, style.era, canonical(raw), now()


def import_rows(path: Path, rows) -> dict:
    # All or nothing, including a malformed row late in an import.
    parsed = [_candidate(row) for row in rows]
    with closing(_open(path)) as db, db:
        before = db.total_changes
        db.executemany('INSERT OR IGNORE INTO candidates VALUES (?,?,?,?,?,?)', parsed)
        added = db.total_changes - before
    return {'added': added, 'duplicates': len(parsed) - added}


def _entry(row) -> dict:
    raw = json.loads(row['raw'])
    decision = json.loads(row['record']) if row['record'] is not None else None
    return {'id': row['id'], 'group_id': row['group_id'], 'original': raw,
            'decision_id': row['decision_id'], 'decision': decision,
            'status': decision['review'] if decision else 'pending'}


_SELECT = '''SELECT c.*, l.id AS decision_id, l.record FROM candidates c
             LEFT JOIN latest l ON l.candidate=c.id'''


def entries(path: Path, *, dialect: str | None = None, era: str | None = None,
            status: str | None = None, group: str | None = None) -> list[dict]:
    if (dialect is not None and dialect not in DIALECTS) or (era is not None and era not in ERAS):
        raise ValueError('Unknown dialect or era')
    if status not in (None, 'pending', 'approved', 'rejected'):
        raise ValueError('Unknown review status')
    where, params = [], []
    for col, value in [('c.dialect', dialect), ('c.era', era), ('c.group_id', group)]:
        if value is not None:
            where.append(col + '=?'); params.append(value)
    with closing(_open(path)) as db:
        result = [_entry(row) for row in db.execute(_SELECT + (' WHERE ' + ' AND '.join(where) if where else '') + ' ORDER BY c.id', params)]
    return [r for r in result if status is None or r['status'] == status]


def _get(db, candidate: str) -> dict:
    row = db.execute(_SELECT + ' WHERE c.id=?', (candidate,)).fetchone()
    if row is None:
        raise ValueError('Unknown candidate ID')
    return _entry(row)


def _required(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label + ' is required')
    return value.strip()


def decide(path: Path, candidate: str, *, status: str, reviewer: str,
           rights: str, rights_note: str = '', output: str | None = None,
           checks=(), reasons=(), note: str = '', expected_revision: int | None = None) -> dict:
    reviewer = _required(reviewer, 'Reviewer')
    if status not in ('approved', 'rejected') or rights not in RIGHTS:
        raise ValueError('Choose a decision and explicit rights status')
    if set(checks) - set(CHECKS) or set(reasons) - set(REASONS):
        raise ValueError('Unknown review check or reason')
    if rights != 'unverified':
        rights_note = _required(rights_note, 'Rights evidence (licence, permission or original source)')
    if status == 'approved' and (set(checks) != set(CHECKS) or rights == 'unverified'):
        raise ValueError('Approval needs all manual checks and explicit training rights')
    if status == 'rejected' and not reasons:
        raise ValueError('Rejection needs at least one reason')
    with closing(_open(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        item = _get(db, candidate)
        if item['decision_id'] != expected_revision:
            raise ValueError('Candidate changed since it was loaded; refresh before deciding')
        raw = item['original']
        prov = raw['provenance']
        # Original/public-domain source rights do not confer rights to hosted output.
        if (prov.get('origin') == 'synthetic' or prov.get('teacher')) and rights not in ('unverified', 'licensed-for-training'):
            raise ValueError('Teacher output requires explicit training permission, not source-only rights')
        source_prov = prov.get('source_provenance')
        if rights != 'unverified' and (source_prov is not None or prov.get('origin') == 'synthetic' or prov.get('teacher')) and (not isinstance(source_prov, dict) or source_prov.get('rights') not in RIGHTS[:-1]):
            raise ValueError('Source rights must also be established')
        output = raw['output'] if output is None else output
        if not isinstance(output, str) or not output.strip():
            raise ValueError('Review output must be nonempty')
        if status == 'rejected' and output != raw['output']:
            raise ValueError('Reject the original candidate; approve an edited rewrite separately')
        style = Style.from_dict(raw['style'])
        verdict = validate(raw['source'], output, style).to_dict()
        record = {**raw, 'candidate_id': candidate, 'output': output, 'review': status, 'validation': verdict,
                  'provenance': {**prov, 'rights': rights, 'original_provenance': prov,
                                 'human_review': {'reviewer': reviewer, 'rights_note': rights_note,
                                  'checks': sorted(set(checks)), 'reasons': sorted(set(reasons)),
                                  'note': note, 'edited': output != raw['output'], 'reviewed_at': now()}}}
        check_record(record)
        rev = db.execute('INSERT INTO decisions(candidate,record,created_at) VALUES (?,?,?)',
                         (candidate, canonical(record), now())).lastrowid
    return {'candidate_id': candidate, 'decision_id': rev, 'review': status, 'validation': verdict}


def prefer(path: Path, chosen: str, rejected: str, *, reviewer: str, reason: str,
           chosen_revision: int, rejected_revision: int) -> dict:
    reviewer = _required(reviewer, 'Reviewer')
    reason = _required(reason, 'Preference reason')
    if chosen == rejected:
        raise ValueError('Select two distinct candidates')
    with closing(_open(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        a, b = _get(db, chosen), _get(db, rejected)
        if chosen_revision is None or rejected_revision is None or a['decision_id'] != chosen_revision or b['decision_id'] != rejected_revision:
            raise ValueError('Review changed; refresh the comparison')
        if a['group_id'] != b['group_id']:
            raise ValueError('Preferences require identical source and full style')
        if a['status'] != 'approved' or b['status'] not in ('approved', 'rejected'):
            raise ValueError('Winner must be approved and loser must be reviewed')
        ra, rb = a['decision'], b['decision']
        if any(r['provenance']['rights'] not in RIGHTS[:-1] for r in (ra, rb)):
            raise ValueError('Both alternatives need training rights')
        if ra['output'].strip() == rb['output'].strip():
            raise ValueError('Preferences require different rewrites')
        # Unique per unordered decision pair. A new decision supersedes old pairs.
        key = digest(sorted([chosen_revision, rejected_revision]))
        if db.execute('SELECT 1 FROM preferences WHERE pair_key=?', (key,)).fetchone():
            raise ValueError('This decision pair already has a recorded preference')
        pid = db.execute('INSERT INTO preferences(chosen,rejected,pair_key,reviewer,reason,created_at) VALUES (?,?,?,?,?,?)',
                         (chosen_revision, rejected_revision, key, reviewer, reason, now())).lastrowid
    return {'preference_id': pid}


def _snapshot(path: Path) -> tuple[list[dict], list[dict], int]:
    with closing(_open(path)) as db:
        db.execute('BEGIN')  # consistent snapshot across candidates and pairs
        items = [_entry(row) for row in db.execute(_SELECT + ' ORDER BY c.id')]
        pairs = db.execute('SELECT * FROM preferences ORDER BY id').fetchall()
    current = {x['decision_id']: x for x in items if x['decision_id'] is not None}
    active = []
    for pair in pairs:
        if pair['chosen'] not in current or pair['rejected'] not in current:
            continue  # edits/rejections invalidate previous preference labels
        a, b = current[pair['chosen']]['decision'], current[pair['rejected']]['decision']
        active.append({'source_id': a['source_id'], 'prompt': messages(a['source'], Style.from_dict(a['style'])),
                       'chosen': [{'role': 'assistant', 'content': a['output']}],
                       'rejected': [{'role': 'assistant', 'content': b['output']}], 'review': 'approved',
                       'provenance': {'chosen': a['provenance'], 'rejected': b['provenance'],
                                      'preference_id': pair['id'], 'reviewer': pair['reviewer'],
                                      'reason': pair['reason'], 'reviewed_at': pair['created_at'],
                                      'chosen_candidate': a['candidate_id'], 'rejected_candidate': b['candidate_id'],
                                      'chosen_revision': pair['chosen'], 'rejected_revision': pair['rejected']}})
    return items, active, len(pairs) - len(active)


def queue_groups(path: Path, *, dialect: str | None = None, era: str | None = None,
                 status: str | None = None) -> list[str]:
    """Only fetch group IDs for the filtered desktop queue, not all candidate text."""
    if (dialect is not None and dialect not in DIALECTS) or (era is not None and era not in ERAS):
        raise ValueError('Unknown dialect or era')
    if status not in (None, 'pending', 'approved', 'rejected'):
        raise ValueError('Unknown review status')
    where, params = [], []
    for column, value in [('c.dialect', dialect), ('c.era', era),
                          ("coalesce(json_extract(l.record, '$.review'), 'pending')", status)]:
        if value is not None:
            where.append(column + '=?'); params.append(value)
    sql = 'SELECT DISTINCT c.group_id FROM candidates c LEFT JOIN latest l ON l.candidate=c.id'
    with closing(_open(path)) as db:
        return [r[0] for r in db.execute(sql + (' WHERE ' + ' AND '.join(where) if where else '') + ' ORDER BY c.group_id', params)]


def summary(path: Path) -> dict:
    counts = {key: 0 for key in ('pending', 'approved', 'rejected')}
    dialects = {key: dict(counts) for key in DIALECTS}
    with closing(_open(path)) as db:
        db.execute('BEGIN')
        for dialect, status, n in db.execute("""SELECT c.dialect, coalesce(json_extract(l.record, '$.review'), 'pending'), count(*)
                FROM candidates c LEFT JOIN latest l ON l.candidate=c.id GROUP BY 1,2"""):
            counts[status] += n
            dialects[dialect][status] += n
        active = db.execute('SELECT count(*) FROM preferences p JOIN latest a ON a.id=p.chosen JOIN latest b ON b.id=p.rejected').fetchone()[0]
        total = db.execute('SELECT count(*) FROM preferences').fetchone()[0]
    return {'total': sum(counts.values()), **counts, 'active_preferences': active,
            'superseded_preferences': total-active, 'dialects': dialects}


def export(path: Path, output_dir: Path, *, seed: int = 42, eval_fraction: float = .2) -> dict:
    return export_snapshot(_snapshot(path), output_dir, seed=seed, eval_fraction=eval_fraction)


def export_snapshot(snapshot, output_dir: Path, *, seed: int = 42, eval_fraction: float = .2) -> dict:
    """Export one already captured consistent review snapshot."""
    exports, report = snapshot_data(snapshot, seed=seed, eval_fraction=eval_fraction)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    for name, rows in exports.items():
        write_jsonl(output_dir / (name + '.jsonl'), rows)
    from .dpo import sha256
    report['sha256'] = {name: sha256(output_dir / (name + '.jsonl')) for name in exports}
    write_jsonl(output_dir / 'manifest.jsonl', [report])
    return report


def snapshot_data(snapshot, *, seed: int = 42, eval_fraction: float = .2):
    """Prepare joint splits without publishing any artifacts."""
    items, preferences, stale = snapshot
    approved = [x['decision'] for x in items if x['status'] == 'approved']
    train, evaluation = prepare(approved, seed=seed, eval_fraction=eval_fraction)
    groups = {r['source_id']: split for split, rows in [('train', train), ('eval', evaluation)] for r in rows}
    clusters = {r['source_id']: r['source_cluster'] for r in train + evaluation}
    # Reject contradictory duplicate text comparisons, even if drawn from different teachers.
    dedup = {}
    for row in preferences:
        a, b = row['chosen'][0]['content'], row['rejected'][0]['content']
        key = digest([row['source_id'], row['prompt'], sorted([a, b])])
        if key in dedup and dedup[key]['chosen'] != row['chosen']:
            raise ValueError('Conflicting active preferences for identical rewrites; reconcile before export')
        dedup.setdefault(key, row)
    preferences = [{**r, 'source_cluster': clusters[r['source_id']]} for r in dedup.values()]
    dpo_train = [r for r in preferences if groups[r['source_id']] == 'train']
    dpo_eval = [r for r in preferences if groups[r['source_id']] == 'eval']
    exports = {'approved': approved, 'preferences': preferences, 'train': train, 'eval': evaluation,
               'dpo-train': dpo_train, 'dpo-eval': dpo_eval}
    report = {'version': 2, 'seed': seed, 'eval_fraction': eval_fraction, 'source_groups': groups,
              'counts': {name: len(rows) for name, rows in exports.items()}, 'superseded_preferences': stale,
              'source_clusters': clusters, 'cluster_algorithm': 'lexical-v1',
              'limitations': 'Exact, explicit source-family and lexical near-duplicate groups; semantic paraphrases still require manual clustering. Independent benchmark still needed.'}
    return exports, report
