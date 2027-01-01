"""Exact, transactional final corpus decisions and redacted recovery receipts."""
import json
from . import panel_pending_corpus as pending
from . import synthesis_corpus as corpus
from . import synthesis_qualification as q
from .synthesis_review_record import build

SCHEMA='gobshite.panel-corpus-decision.v1'
FIELDS={'decision','speaker','dialect','transcript','checks','evidence'}


def record(db,key):
    q.sha(key)
    row=db.execute('SELECT decision,length(CAST(review AS BLOB)),length(CAST(body AS BLOB)) FROM clips WHERE id=?',(key,)).fetchone()
    if row is None or not 0<row[2]<=pending.MAX_BODY:
        raise ValueError('Unknown or oversized clip')
    body=json.loads(db.execute('SELECT body FROM clips WHERE id=?',(key,)).fetchone()[0])
    if body.get('schema')!=corpus.SCHEMA or q.digest(body)!=key:
        raise ValueError('Clip record changed')
    if row[1] is not None and not 0<row[1]<=corpus.MAX_CONTEXT:
        raise ValueError('Oversized final review record')
    return db.execute('SELECT decision,review FROM clips WHERE id=?',(key,)).fetchone(),body


def receipt(key,decision,review):
    if (decision not in ('approved','rejected') or not isinstance(review,dict)
            or review.get('decision')!=decision or review.get('corrected_text_has_verified_alignment') is not False
            or set(review) not in (
                {'decision','speaker','dialect','transcript','context','checks','evidence_sha256','reviewed_utc','corrected_text_has_verified_alignment'},
                {'decision','speaker','dialect','transcript','context','checks','evidence_sha256','reviewed_utc','corrected_text_has_verified_alignment','active_review_seconds'})):
        raise ValueError('Invalid final review record')
    if (not isinstance(review['checks'],dict) or set(review['checks'])!=set(corpus.CHECKS)
            or any(type(v) is not bool for v in review['checks'].values())
            or (decision=='approved' and not all(review['checks'].values()))):
        raise ValueError('Invalid final checklist')
    q.sha(review['evidence_sha256'])
    timestamp=corpus.utc(review['reviewed_utc'])
    request={k:v for k,v in review.items() if k!='reviewed_utc'}
    return dict(schema=SCHEMA,clip_id=key,decision=decision,
                request_sha256=q.digest({'clip_id':key,'review':request}),
                review_sha256=q.digest(review),reviewed_utc=timestamp,
                training_authorized=False,export_authorized=False)


def status(path,key):
    with pending.read_registry(path) as db:
        row,_=record(db,key)
        if row['decision']=='pending' and row['review'] is None:
            return dict(schema=SCHEMA,clip_id=key,decision='pending',receipt=None,
                        training_authorized=False,export_authorized=False)
        result=receipt(key,row['decision'],json.loads(row['review']))
        return dict(schema=SCHEMA,clip_id=key,decision=row['decision'],receipt=result,
                    training_authorized=False,export_authorized=False)


def decide(path,key,values):
    if not isinstance(values,dict) or set(values)!=FIELDS:
        raise ValueError('Require exact final review fields')
    if any(not isinstance(values[k],str) or len(values[k])>limit for k,limit in
           (('speaker',128),('dialect',100),('transcript',16000),('evidence',2000))):
        raise ValueError('Final review fields exceed panel bounds')
    with pending.read_registry(path,write=True) as db:
        row,body=record(db,key)
        # All context additions remain a separate host operation. The panel
        # never fabricates new contextual claims or alignment evidence.
        requested=build(body,context=[],**values)
        if row['decision']!='pending':
            old=json.loads(row['review'])
            result=receipt(key,row['decision'],old)
            if {k:v for k,v in old.items() if k!='reviewed_utc'}!=requested:
                raise ValueError('Final decision already recorded with different inputs')
            return result
        if row['review'] is not None:
            raise ValueError('Unexpected pending review record')
        if requested['decision']=='approved':
            # Exact PCM integrity, source/group/capture and live grant checks
            # run inside the same write transaction as the final decision.
            verified,_=pending.pending(db,key)
            grant=corpus.Corpus._active(db,verified['grant_id'])
            if grant['speaker']!=requested['speaker']:
                raise PermissionError('Reviewed speaker differs from consent grant')
        # Rejection does not disclose audio or require an active grant.
        # A revoked grant must not prevent an explicit rejection.
        review={**requested,'reviewed_utc':corpus.now_utc()}
        if len(corpus.encoded(review).encode())>corpus.MAX_CONTEXT:
            raise ValueError('Review record exceeds size limit')
        result=receipt(key,requested['decision'],review)
        if db.execute("UPDATE clips SET decision=?,review=? WHERE id=? AND decision='pending'",
                      (requested['decision'],corpus.encoded(review),key)).rowcount!=1:
            raise ValueError('Pending state changed')
        return result


def dispatch(path,req):
    if not isinstance(req,dict):
        raise ValueError('Invalid final review request')
    op=req.get('operation')
    if op=='corpus-review-status' and set(req)=={'operation','clip_id'}:
        return status(path,req['clip_id'])
    if op=='corpus-review' and set(req)=={'operation','clip_id'}|FIELDS:
        return decide(path,req['clip_id'],{k:req[k] for k in FIELDS})
    raise ValueError('Unknown final review operation')
