"""Read-only, bounded pending corpus inspection for the private operator panel."""
from contextlib import closing, contextmanager
import base64
import io
import json
from pathlib import Path
import sqlite3
import wave

from . import synthesis_corpus as corpus
from . import synthesis_qualification as q

SCHEMA = 'gobshite.panel-pending-corpus.v1'
PAGE = 12
MAX_BODY = 6*1024**2
MAX_PCM = 8*1024**2-44


@contextmanager
def read_registry(path, *, write=False):
    path = Path(path)
    if (not path.is_absolute() or path.resolve()!=path or not path.is_file()
            or path.is_symlink() or path.is_junction()):
        raise ValueError('Require existing canonical private corpus registry')
    for suffix in ('-journal','-wal','-shm'):
        side = Path(str(path)+suffix)
        if side.is_symlink() or side.is_junction() or (side.exists() and not side.is_file()):
            raise ValueError('Invalid corpus sidecar')
    # Never instantiate Corpus here: its constructor may create/migrate tables.
    with closing(sqlite3.connect(path.as_uri()+('?mode=rw' if write else '?mode=ro'), uri=True, timeout=5)) as db:
        db.row_factory=sqlite3.Row
        if not write:
            db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        if db.execute('PRAGMA user_version').fetchone()[0] not in (2,3):
            raise ValueError('Require existing research corpus registry')
        try:
            yield db
            if write:
                db.commit()
        except BaseException:
            db.rollback()
            raise


def list_pending(path, after):
    if after is not None:
        q.sha(after)
    with read_registry(path) as db:
        rows=db.execute("SELECT id FROM clips WHERE decision='pending' AND id>? ORDER BY id LIMIT ?",
                        (after or '',PAGE+1)).fetchall()
        ids=[q.sha(r['id']) for r in rows[:PAGE]]
        return dict(schema=SCHEMA,clip_ids=ids,next_after=ids[-1] if len(rows)>PAGE else None,
                    training_authorized=False)


def pending(db, key):
    q.sha(key)
    meta=db.execute('SELECT decision,length(CAST(body AS BLOB)),length(pcm) FROM clips WHERE id=?',(key,)).fetchone()
    if meta is None or meta[0]!='pending':
        raise PermissionError('Expected pending clip')
    if not 0<meta[1]<=MAX_BODY or not 0<meta[2]<=MAX_PCM:
        raise ValueError('Pending clip exceeds panel bounds')
    row=db.execute('SELECT * FROM clips WHERE id=?',(key,)).fetchone()
    body=json.loads(row['body'])
    if (body.get('schema')!=corpus.SCHEMA or q.digest(body)!=key
            or corpus.sha_bytes(row['pcm'])!=body['pcm_sha256']
            or row['pcm_sha256']!=body['pcm_sha256'] or row['grant_id']!=body['grant_id']):
        raise ValueError('Pending clip data changed')
    grant=corpus.Corpus._active(db,row['grant_id'])
    if (grant['source_pcm_sha256']!=body['source']['pcm_sha256']
            or grant['group_sha256']!=body['group_sha256']
            or grant['capture_receipt_sha256']!=body['context']['origin']['capture_receipt_sha256']):
        raise PermissionError('Pending clip grant binding changed')
    src,c=body['source'],body['candidate']
    if (any(type(v) is not int for v in (src['rate'],src['channels'],src['start'],src['end'],c['start'],c['end']))
            or not 8000<=src['rate']<=192000 or src['channels'] not in (1,2)
            or not 0<=src['start']<=c['start']<c['end']<=src['end']
            or c['rate']!=src['rate'] or len(row['pcm'])!=(c['end']-c['start'])*src['channels']*2):
        raise ValueError('Invalid native clip clock')
    return body,row['pcm']


def detail(path,key):
    with read_registry(path) as db:
        body,pcm=pending(db,key)
        c,src,origin=body['candidate'],body['source'],body['context']['origin']
        evidence=body['reviewed_candidate_evidence']
        # Keep private proof references, arbitrary contextual values, grant
        # documents and model/provider provenance out of the browser.
        words=[{k:w[k] for k in ('text','start','end','confidence','phones')} for w in evidence['words']]
        intervals=[{k:r[k] for k in ('start','end','speech_quality','clean_background','overlap','music','clipped','bandwidth_hz','aligned')}
                   for r in evidence['quality_intervals']]
        result=dict(schema=SCHEMA,clip_id=key,decision='pending',training_authorized=False,
            audio=dict(sample_rate=src['rate'],channels=src['channels'],frames=c['end']-c['start'],
                       source_frames=[c['start'],c['end']],pcm_sha256=body['pcm_sha256']),
            transcript=c['text'],words=words,quality_intervals=intervals,
            origin={k:origin[k] for k in ('source_id','source_kind','publisher','received_utc','capture_receipt_sha256')},
            context_inventory=[{k:r[k] for k in ('field','status','interval')} for r in body['context']['claims']],
            qualification_sha256=body['qualification_sha256'],pipeline_sha256=body['pipeline_sha256'],
            final_review_required=True,export_authorized=False)
        if len(corpus.encoded(result).encode())>1024**2:
            raise ValueError('Pending clip inspection exceeds panel bounds')
        return result


def audio(path,key):
    with read_registry(path) as db:
        body,pcm=pending(db,key)
        out=io.BytesIO()
        with wave.open(out,'wb') as stream:
            stream.setnchannels(body['source']['channels'])
            stream.setsampwidth(2)
            stream.setframerate(body['source']['rate'])
            stream.writeframes(pcm)
        return {'wav_base64':base64.b64encode(out.getvalue()).decode('ascii')}


def dispatch(path,req):
    if not isinstance(req,dict):
        raise ValueError('Invalid corpus request')
    op=req.get('operation')
    if op=='corpus-list' and set(req)=={'operation','after'}:
        return list_pending(path,req['after'])
    if op in ('corpus-detail','corpus-audio') and set(req)=={'operation','clip_id'}:
        return (detail if op=='corpus-detail' else audio)(path,req['clip_id'])
    raise ValueError('Unknown bounded corpus inspection operation')
