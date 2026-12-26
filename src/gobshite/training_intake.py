"""Private, opt-in transfer of permissioned speech pairs to pending training review."""
from __future__ import annotations

from contextlib import closing
import json

from . import review
from .dataset import check_record
from .geezers import canonical


def registry_item(item):
    prov = item['original']['provenance']
    return prov.get('origin') == 'certified-geezer'


def current_item(registry, db, item):
    """A journal review does not override registry rights or transcript revision."""
    raw = item['original']
    try:
        row = registry._get(db, raw['provenance']['sample_id'])
        expected = registry._export_row(db, row, 'pairs')
        if expected is None:
            return False
        # Compare the immutable source, exact speech, style and full provenance.
        if any(canonical(raw[k]) != canonical(expected[k]) for k in
               ('source_id','source','output','style','provenance')):
            return False
        decision = item.get('decision')
        if decision is not None:
            # Edited authentic speech must be re-reviewed at the registry.
            if any(canonical(decision[k]) != canonical(raw[k])
                   for k in ('source_id','source','output','style')):
                return False
            if canonical(decision['provenance'].get('original_provenance')) != canonical(raw['provenance']):
                return False
            if decision['review'] == 'approved':
                if decision['provenance']['rights'] != expected['provenance']['rights']:
                    return False
                check_record(decision)
        return True
    except (FileNotFoundError, PermissionError, ValueError, TypeError, KeyError):
        return False


def filter_snapshot(registry, snapshot):
    """Exclude stale registry-backed rows and their preferences without mutating history."""
    items, preferences, stale = snapshot
    if not any(registry_item(item) for item in items):
        return snapshot
    with closing(registry.connect()) as db:
        db.execute('BEGIN')
        kept = [item for item in items if not registry_item(item) or current_item(registry,db,item)]
    removed = {item['id'] for item in items if registry_item(item)} - {item['id'] for item in kept}
    active = [p for p in preferences if p['provenance']['chosen_candidate'] not in removed
              and p['provenance']['rejected_candidate'] not in removed]
    return kept, active, stale + len(preferences) - len(active)


class TrainingIntake:
    def __init__(self, registry):
        self.registry = registry
        self.cursor = 0
        self.journal = None
        self.last = {'status':'not-started'}

    def transfer(self, journal, *, limit=100):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('Invalid intake batch limit')
        if journal != self.journal:
            self.journal, self.cursor = journal, 0
        with closing(self.registry.connect()) as db:
            db.execute('BEGIN')
            rows = db.execute("""SELECT rowid,* FROM samples WHERE rowid>? AND status='approved'
                AND json_type(decision,'$.neutral_source') IS NOT NULL
                ORDER BY rowid LIMIT ?""",(self.cursor,limit)).fetchall()
            eligible, blocked = [], 0
            for row in rows:
                item = self.registry._export_row(db,row,'pairs')
                if item is None:
                    blocked += 1
                    continue
                try:
                    check_record({**item,'review':'approved'})
                except (ValueError,TypeError,KeyError):
                    blocked += 1
                    continue
                eligible.append(item)
            result = review.import_rows(journal,eligible)
        self.cursor = rows[-1]['rowid'] if len(rows) == limit else 0
        self.last = {'status':'scanning' if self.cursor else 'cycle-complete',
                     'examined':len(rows),'blocked':blocked,**result}
        return self.last

    def status(self, journal):
        with closing(self.registry.connect()) as db:
            db.execute('BEGIN')
            samples = dict(db.execute('SELECT status,count(*) FROM samples GROUP BY status'))
            approved = db.execute("""SELECT count(*) FROM samples WHERE status='approved'
                AND json_type(decision,'$.neutral_source') IS NOT NULL""").fetchone()[0]
            proposals = db.execute("""SELECT count(*) FROM geezer_pair_proposals p JOIN samples s
                ON p.sample_id=s.id AND p.revision=s.revision
                WHERE s.status='approved'""").fetchone()[0] if db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='geezer_pair_proposals'").fetchone() else 0
        result = {'last_transfer':self.last,'speech_samples':samples,
                  'registry_reviewed_pairs':approved,'current_proposals':proposals,
                  'journal':str(journal.name)}
        if journal.is_file():
            snap = review._snapshot(journal)
            current = filter_snapshot(self.registry,snap)
            result['journal_counts'] = {status:sum(i['status']==status for i in current[0])
                                        for status in ('pending','approved','rejected')}
            result['excluded_stale_registry_rows'] = len(snap[0])-len(current[0])
            result['current_registry_journal_rows'] = sum(registry_item(i) for i in current[0])
        else:
            result['journal_counts'] = None
        if not samples:
            result['next_action'] = 'establish-source-permission-and-attributed-segment-manifest'
        elif samples.get('pending',0):
            result['next_action'] = 'review-attributed-transcripts'
        elif proposals:
            result['next_action'] = 'review-neutral-counterpart-and-style'
        elif result['journal_counts'] and result['journal_counts']['pending']:
            result['next_action'] = 'review-training-pairs-in-journal'
        elif not approved:
            result['next_action'] = 'prepare-reviewed-neutral-counterparts'
        else:
            result['next_action'] = 'check-training-policy-and-distinct-approved-corpus'
        return result
