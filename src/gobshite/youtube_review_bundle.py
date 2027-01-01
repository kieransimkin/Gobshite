"""Private host handoff of saved annotations; never an independent review or grant."""
from contextlib import closing
import argparse
import json
from pathlib import Path
import sqlite3

from . import youtube_audio as audio
from . import youtube_review_disposition as disposition
from . import youtube_review_draft as drafts
from . import youtube_acoustic_draft as acoustic
from . import youtube_phonetic_draft as phonetic
from . import youtube_review_readiness as readiness

SCHEMA = 'gobshite.youtube-review-bundle.v1'


def locked_bundle(db, bound):
    """Call under the journal transaction; permit exact reserved retries."""
    transcript = drafts._read(db, bound)
    listening = acoustic._read(db, bound)
    phones = None
    if transcript and transcript['record']['human_confirmation_declared']:
        phones = phonetic._read(db, bound, transcript['draft_sha256'], transcript['record']['rows'])
    preflight = readiness.report(bound, transcript, listening, phones)
    if not preflight['draft_checks_clear']:
        raise ValueError('Outstanding saved review draft checks')
    return dict(schema=SCHEMA, binding=bound, transcript=transcript,
                acoustic=listening, phonetic=phones, training_authorized=False,
                submission_authorized=False)


def snapshot(root, bound, guard):
    path = disposition.database(root)
    if not path.exists():
        raise ValueError('No saved review bundle')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=5)) as db:
        db.execute('BEGIN')
        drafts._open_item(db, bound)
        bundle = locked_bundle(db, bound)
        guard()
        return bundle


def match_review(bundle, review):
    """Compare exact word clocks/text and phone sequences; never derive scores.

    The independent review still supplies its own speaker turns, clause
    boundaries, calibrated confidence and quality evidence. Phone boundaries
    remain in the private bundle; the existing review schema takes sequences.
    """
    if not isinstance(review, dict) or review.get('observation_sha256') != bundle['binding']['observation_sha256']:
        raise ValueError('Independent review observation differs')
    offset = bundle['binding']['source_start']
    words = bundle['transcript']['record']['rows']
    phones = bundle['phonetic']['record']['rows']
    expected = [(offset+int(w['start']), offset+int(w['end']), w['text'].strip(),
                 [p['phone'] for p in phones[i]['phones']]) for i,w in enumerate(words)]
    turns = review.get('turns')
    if not isinstance(turns, list) or len(turns)>1000:
        raise ValueError('Invalid independent turns')
    actual = []
    for turn in turns:
        if not isinstance(turn, dict) or not isinstance(turn.get('words'), list):
            raise ValueError('Invalid independent turn')
        for w in turn['words']:
            if (not isinstance(w, dict) or type(w.get('start')) is not int
                    or type(w.get('end')) is not int or not isinstance(w.get('text'), str)
                    or not isinstance(w.get('phones'), list)):
                raise ValueError('Invalid independent word')
            actual.append((w['start'],w['end'],w['text'],w['phones']))
            if len(actual)>len(expected):
                raise ValueError('Independent review words differ from saved bundle')
    actual.sort(key=lambda w:(w[0],w[1]))
    if actual != expected:
        raise ValueError('Independent review words differ from saved bundle')


def verify_locked(db, bound, bundle_pin, review):
    bundle = locked_bundle(db,bound)
    if audio.digest(bundle)!=disposition.pin(bundle_pin):
        raise ValueError('Saved review bundle changed')
    match_review(bundle,review)
    return bundle


def main():
    from . import youtube_collection as collection
    from . import youtube_panel as panel
    from . import youtube_corpus_review as handoff
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state',type=Path,required=True)
    parser.add_argument('--inventory',type=Path,required=True)
    parser.add_argument('--item',required=True)
    parser.add_argument('--prepared-sha256',required=True)
    parser.add_argument('--observation-sha256',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    state=collection.canonical(args.state,directory=True)
    if state.name!='.gobshite':
        raise ValueError('Require private daemon state')
    doc,rows,_=collection.load(args.inventory,state)
    root=collection.canonical(state/'youtube-collection',directory=True)
    full_pin=disposition.pin(doc['full_analysis']['config_sha256'])
    def current():
        result=panel.resolve(root,rows,full_pin,args.item,args.prepared_sha256)
        if result[4]['observation_sha256']!=disposition.pin(args.observation_sha256):
            raise ValueError('Observation changed')
        return result
    evidence,block,_,_,status=current()
    bound=drafts.binding(args.item,args.prepared_sha256,args.observation_sha256,block.frames,block.start)
    output=args.output
    handoff.private_destination(root/status['binding']['video_id'],output)
    if output.exists() or not output.parent.is_dir():
        raise ValueError('Require a new private bundle file')
    bundle=snapshot(root,bound,current)
    raw=json.dumps(bundle,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode()
    # Create exclusively and privately; the file is a local evidence artifact,
    # not a staged clip. No source PCM or provider secrets are copied.
    import os
    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    print(json.dumps({'bundle_sha256':audio.digest(bundle),'training_authorized':False,'submission_authorized':False}))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
