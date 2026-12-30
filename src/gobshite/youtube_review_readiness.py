"""Read-only preflight for the saved review bundle, never a qualification receipt."""
from contextlib import closing
import sqlite3

from . import youtube_review_disposition as disposition
from . import youtube_review_draft as drafts
from . import youtube_acoustic_draft as acoustic
from . import youtube_phonetic_draft as phonetic

SCHEMA = 'gobshite.youtube-review-readiness.v1'
# These are deliberately NOT inferred from listening declarations.
EXTERNAL = ('independent-alignment-and-speaker-turns',
            'calibrated-quality-and-bandwidth',
            'detector-coverage-and-vetoes',
            'held-out-pipeline-qualification',
            'source-group-independence',
            'active-corpus-grant-and-consent',
            'host-staging-inputs')


def _summary(receipt):
    if receipt is None:
        return None
    r = receipt['record']
    return dict(sha256=receipt['draft_sha256'], revision=r['revision'],
                confirmed=r['human_confirmation_declared'])


def report(bound, transcript, listening, phones):
    """Describe one validated snapshot; no synthetic probabilities or inferred rights."""
    confirmed = transcript is not None and transcript['record']['human_confirmation_declared']
    words = transcript['record']['rows'] if confirmed else []
    span = [int(words[0]['start']), int(words[-1]['end'])] if words else None
    intervals = listening['record']['intervals'] if listening else []
    listening_confirmed = listening is not None and listening['record']['human_confirmation_declared']
    # Coverage only concerns the reviewed word span, not quiet margins or any
    # eventual selected clip. Incomplete fields count as unassessed.
    complete = sum(all(row[k] is not None for k in acoustic.FIELDS) for row in intervals)
    covered = clear = 0
    if span:
        for row in intervals:
            length = max(0, min(span[1], row['end']) - max(span[0], row['start']))
            if all(row[k] is not None for k in acoustic.FIELDS):
                covered += length
                if (row['background']=='clean' and row['overlap']=='absent'
                        and row['music']=='absent' and row['clipping']=='not-audible'
                        and row['clarity']=='clear'):
                    clear += length
    span_frames = span[1]-span[0] if span else 0
    annotations = phones['record']['rows'] if phones else []
    uncertain = sum(row['status']=='uncertain' for row in annotations)
    # Report gaps explicitly; an annotated phone list is not proof of full
    # alignment. Existing selection policy, not this preflight, decides admission.
    gaps = 0
    for row in annotations:
        if row['status'] != 'annotated':
            continue
        word = words[row['word_index']]
        cursor = int(word['start'])
        for p in row['phones']:
            gaps += p['start']-cursor
            cursor = p['end']
        gaps += int(word['end'])-cursor
    blockers = []
    if not confirmed:
        blockers.append('transcript-unconfirmed')
    if not listening_confirmed:
        blockers.append('acoustic-unconfirmed')
    if span and covered < span_frames:
        blockers.append('word-span-acoustic-coverage-incomplete')
    if covered > clear:
        blockers.append('word-span-acoustic-defect-or-uncertainty')
    if not phones or not phones['record']['human_confirmation_declared']:
        blockers.append('phonetic-unconfirmed')
    if uncertain:
        blockers.append('phonetic-uncertainty')
    if gaps:
        blockers.append('phonetic-coverage-gaps')
    return dict(schema=SCHEMA,binding=bound,
                transcript=_summary(transcript), acoustic=_summary(listening), phonetic=_summary(phones),
                word_span=span, word_count=len(words),
                acoustic_interval_count=len(intervals), acoustic_complete_count=complete,
                word_span_frames=span_frames, assessed_word_span_frames=covered,
                clear_word_span_frames=clear, phonetic_word_count=len(annotations),
                uncertain_word_count=uncertain, phonetic_gap_frames=gaps,
                draft_blockers=blockers, external_checks_not_performed=list(EXTERNAL),
                draft_checks_clear=not blockers, submission_authorized=False, training_authorized=False)


def inspect(root, bound, guard):
    """Read all three current drafts in one SQLite snapshot, rechecking eligibility."""
    path = disposition.database(root)
    if not path.exists():
        guard()
        return report(bound, None, None, None)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=5)) as db:
        db.execute('BEGIN')
        drafts._open_item(db, bound)
        transcript = drafts._read(db, bound)
        listening = acoustic._read(db, bound)
        phones = None
        if transcript and transcript['record']['human_confirmation_declared']:
            phones = phonetic._read(db, bound, transcript['draft_sha256'], transcript['record']['rows'])
        guard()
        return report(bound, transcript, listening, phones)
