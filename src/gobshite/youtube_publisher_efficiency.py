"""Host-local bounded publisher efficiency audit; never reads PCM or starts models."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from . import youtube_audio as audio
from . import youtube_collection as collection
from . import youtube_stemlab as bridge
from . import youtube_efficiency_metrics as metrics
from . import synthesis_qualification as q
from . import synthesis_coverage_index as index
from . import synthesis_youtube_outcomes as attribution
from .synthesis_corpus import Corpus, CHECKS

MAX_EVIDENCE_BYTES=128*1024**2
MAX_CORPUS_BYTES=32*1024**2
MAX_ROWS=500
MAX_INDEXED_ROWS=100000


def exposure_inventory(root,rows,*,cancelled=lambda:False,cache=None):
    """Reverify committed analysis manifests and evidence, never native audio."""
    exposures=[]
    used=uncertain=unstarted=omitted=0
    complete=True
    from .youtube_efficiency_exposure_cache import BudgetExhausted
    if root.exists():
        collection.canonical(root,directory=True)
    for row in rows:
        if cancelled():
            raise InterruptedError('Efficiency audit stopping')
        directory=root/row['video_id']
        if not directory.exists():
            unstarted+=1
            continue
        collection.canonical(directory,directory=True)
        status=collection.prior(directory,row)
        if status['state'] in ('running','blocked'):
            uncertain+=1
            complete=False
            continue
        if status['receipt_sha256'] is None:
            collection.verify_progress(directory,status)
            unstarted+=1
            continue
        if not 0<=status['next_block']==len(status['batches'])<=180:
            raise ValueError('Invalid committed analysis count')
        if cache is not None:
            try:
                exposure=collection.verify_progress(directory,status,verify_asset=cache.verify)
            except BudgetExhausted:
                omitted+=1
                complete=False
                continue
            if audio.digest(audio.load_json(directory/'status.json'))!=audio.digest(status):
                raise ValueError('Collection progress changed during efficiency audit')
            exposures.append(exposure)
            continue
        receipt_path=collection.canonical(directory/'acquisition/receipt.json')
        receipt=audio.load_json(receipt_path)
        rate=receipt['sample_rate']
        if type(rate) is not int or not 24000<=rate<=96000:
            raise ValueError('Invalid exposure sample rate')
        step=rate*bridge.CORE_SECONDS
        size=receipt_path.stat().st_size
        for i in range(status['next_block']):
            target=directory/f'analysis-{i:06d}'
            for name in ('manifest.json',f'block-{i*step}.json'):
                size+=collection.canonical(target/name).stat().st_size
        if used+size>MAX_EVIDENCE_BYTES:
            omitted+=1
            complete=False
            continue
        used+=size
        exposure=collection.verify_progress(directory,status)
        if audio.digest(audio.load_json(directory/'status.json'))!=audio.digest(status):
            raise ValueError('Collection progress changed during efficiency audit')
        exposures.append(exposure)
    return exposures,dict(complete=complete,evidence_bytes_checked=used if cache is None else cache.used,
        uncertain_videos=uncertain,unstarted_videos=unstarted,budget_omitted_videos=omitted,
        incremental=cache is not None,cached_block_checks=0 if cache is None else cache.hits,
        new_block_hashes=0 if cache is None else cache.checked)


def approval_state(db,row,body,review,channel,policy_valid):
    """Existing validated index evidence, not a substitute for export revalidation."""
    grant_row=db.execute('SELECT body,revoked FROM grants WHERE id=?',(row['grant_id'],)).fetchone()
    if grant_row is None:
        return 'unverified'
    grant=json.loads(grant_row['body'])
    if q.digest(grant)!=row['grant_id']:
        return 'unverified'
    expiry=datetime.fromisoformat(grant['expires_utc'])
    if grant_row['revoked'] is not None or expiry<=datetime.now(timezone.utc):
        return 'inactive'
    try:
        Corpus._active(db,row['grant_id'])
    except (PermissionError,ValueError,KeyError,TypeError):
        return 'unverified'
    if (not policy_valid or row['indexed'] is None
            or row['indexed_grant']!=row['grant_id'] or row['indexed_expiry']!=grant['expires_utc']):
        return 'unverified'
    item=json.loads(row['indexed'])
    candidate,source=body['candidate'],body['source']
    if (item.get('status')!='counted' or item.get('youtube_publisher')!=channel
            or abs(item['seconds']-(candidate['end']-candidate['start'])/source['rate'])>1e-8
            or grant['source_pcm_sha256']!=source['pcm_sha256']
            or grant['group_sha256']!=body['group_sha256']
            or grant['capture_receipt_sha256']!=body['context']['origin']['capture_receipt_sha256']
            or grant['speaker']!=review['speaker'] or set(review['checks'])!=set(CHECKS)
            or not all(v is True for v in review['checks'].values())):
        return 'unverified'
    return 'current'


def _compact(db,key,qualification_sha256,policy_valid):
    row=db.execute("""SELECT c.body,c.review,c.decision,c.grant_id,
            i.body AS indexed,i.grant_id AS indexed_grant,i.expires_utc AS indexed_expiry
        FROM clips c LEFT JOIN coverage_entries i ON i.clip_id=c.id
        WHERE c.id=?""",(key,)).fetchone()
    body=json.loads(row['body'])
    if (q.digest(body)!=key or body['grant_id']!=row['grant_id']
            or body['qualification_sha256']!=qualification_sha256):
        raise ValueError('Staged corpus record changed')
    channel=attribution.publisher(body)
    if channel is None:
        return None,row['grant_id'],None
    decision=row['decision']
    review=json.loads(row['review']) if row['review'] is not None else None
    if ((decision=='pending' and review is not None)
            or (decision in ('approved','rejected') and
                (not isinstance(review,dict) or review.get('decision')!=decision))
            or decision not in ('pending','approved','rejected')):
        raise ValueError('Corpus decision record differs')
    origin=body['context']['origin']
    candidate,source=body['candidate'],body['source']
    state=approval_state(db,row,body,review,channel,policy_valid) if decision=='approved' else None
    expires=None
    if decision=='approved' and state!='inactive':
        grant_row=db.execute('SELECT body FROM grants WHERE id=?',(row['grant_id'],)).fetchone()
        if grant_row is not None:
            grant=json.loads(grant_row['body'])
            if q.digest(grant)==row['grant_id']:
                expires=datetime.fromisoformat(grant['expires_utc']).timestamp()
    return dict(receipt_sha256=origin['capture_receipt_sha256'],
        video_id=origin['source_id'][8:],channel_id=channel,rate=source['rate'],
        start=candidate['start'],end=candidate['end'],decision=decision,
        approval_state=state),row['grant_id'],expires


def corpus_rows(registry,qualification_sha256,*,cancelled=lambda:False,incremental=False):
    """Bound full-record reads; automatic audits retain compact derived rows."""
    from . import youtube_efficiency_corpus_index as derived
    q.sha(qualification_sha256)
    registry=collection.canonical(registry)
    for suffix in ('-journal','-wal','-shm'):
        sidecar=Path(str(registry)+suffix)
        if sidecar.is_symlink() or sidecar.is_junction() or (sidecar.exists() and not sidecar.is_file()):
            raise ValueError('Invalid corpus journal path')
    clips=[]
    used=processed=0
    complete=True
    more=False
    mode='rw' if incremental else 'ro'
    with closing(sqlite3.connect(registry.as_uri()+'?mode='+mode,uri=True,timeout=5)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE' if incremental else 'BEGIN')
        if db.execute('PRAGMA user_version').fetchone()[0]!=3:
            raise ValueError('Require existing research corpus coverage index')
        index.check_schema(db)
        if incremental:
            derived.ensure(db)
        policy_row=db.execute('SELECT body FROM coverage_policy WHERE id=1').fetchone()
        policy_valid=False
        if policy_row is not None:
            policy,_=index.unpack_policy(json.loads(policy_row[0]))
            policy_valid=(policy['schema']==index.SCHEMA
                          and policy['qualification_sha256']==qualification_sha256)
        if incremental:
            rows=derived.missing(db,qualification_sha256,MAX_ROWS+1)
        else:
            rows=db.execute("""SELECT c.id,length(CAST(c.body AS BLOB)),
                    coalesce(length(CAST(c.review AS BLOB)),0),
                    coalesce(length(CAST(i.body AS BLOB)),0)
                FROM clips c LEFT JOIN coverage_entries i ON i.clip_id=c.id
                WHERE json_extract(c.body,'$.qualification_sha256')=?
                    AND substr(json_extract(c.body,'$.context.origin.source_id'),1,8)='youtube-'
                ORDER BY c.id LIMIT ?""",(qualification_sha256,MAX_ROWS+1)).fetchall()
        if len(rows)>MAX_ROWS:
            more=True
        for key,body_size,review_size,index_size in rows[:MAX_ROWS]:
            if cancelled():
                raise InterruptedError('Efficiency audit stopping')
            if any(type(n) is not int or n<0 for n in (body_size,review_size,index_size)):
                raise ValueError('Invalid corpus metadata size')
            size=body_size+review_size+index_size
            if size>MAX_CORPUS_BYTES:
                raise ValueError('Single corpus metadata row exceeds audit budget')
            if used+size>MAX_CORPUS_BYTES:
                more=True
                break
            used+=size
            clip,grant_id,expires=_compact(db,key,qualification_sha256,policy_valid)
            processed+=1
            if incremental:
                db.execute('INSERT INTO youtube_efficiency_entries VALUES(?,?,?,?,?)',
                    (key,grant_id,qualification_sha256,json.dumps(clip,allow_nan=False),expires))
            elif clip is None:
                complete=False
            else:
                clips.append(clip)
        if incremental:
            # All compact rows and their invalidation state are read from
            # the same transaction; time-based expiry needs no writer.
            now=datetime.now(timezone.utc).timestamp()
            indexed=db.execute("""SELECT body,expires_epoch FROM youtube_efficiency_entries
                WHERE qualification_sha256=? ORDER BY clip_id LIMIT ?""",
                (qualification_sha256,MAX_INDEXED_ROWS+1))
            for n,(body,expires) in enumerate(indexed):
                if cancelled():
                    raise InterruptedError('Efficiency audit stopping')
                if n>=MAX_INDEXED_ROWS:
                    complete=False
                    break
                clip=json.loads(body)
                if clip is None:
                    complete=False
                    continue
                if expires is not None and expires<=now:
                    clip['approval_state']='inactive'
                clips.append(clip)
            if not cancelled():
                db.commit()
            else:
                raise InterruptedError('Efficiency audit stopping')
    return clips,dict(complete=complete and not more,corpus_metadata_bytes_checked=used,
        staged_rows_checked=len(clips),newly_indexed_rows=processed if incremental else 0,
        incremental=incremental,budget_pending=more,qualification_sha256=qualification_sha256)


def report(state,inventory,registry,qualification_sha256,*,cancelled=lambda:False,incremental=False):
    state=collection.canonical(state,directory=True)
    if state.name!='.gobshite':
        raise ValueError('Require private daemon state directory')
    _,rows,_=collection.load(inventory,state)
    registry=collection.canonical(registry)
    if registry.is_relative_to(state.parent):
        raise ValueError('Require private corpus outside daemon workspace')
    root=state/'youtube-collection'
    cache=None
    if incremental:
        from . import youtube_efficiency_exposure_cache as hashes
        cache_path=state/'youtube-efficiency-exposure-cache.json'
        if cache_path.is_symlink() or cache_path.is_junction():
            raise ValueError('Invalid efficiency cache location')
        old=audio.load_json(cache_path) if cache_path.exists() else hashes.empty()
        cache=hashes.Cache(root,old,budget=MAX_EVIDENCE_BYTES)
        cache.prune(row['video_id'] for row in rows)
    try:
        exposures,exposure_status=exposure_inventory(root,rows,cancelled=cancelled,cache=cache)
    finally:
        if cache is not None:
            collection.save(cache_path,cache.report())
    clips,corpus_status=corpus_rows(registry,qualification_sha256,cancelled=cancelled,incremental=incremental)
    if cancelled():
        raise InterruptedError('Efficiency audit stopping')
    result=metrics.summarize(exposures,clips,complete=exposure_status['complete'] and corpus_status['complete'])
    return {**result,'exposure_audit':exposure_status,'corpus_audit':corpus_status,
            'cohort':'current-inventory-committed-receipts','scheduling_applied':False}


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('state','inventory','corpus'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--qualification-sha256',required=True)
    args=parser.parse_args()
    print(json.dumps(report(args.state,args.inventory,args.corpus,args.qualification_sha256),
                     sort_keys=True,allow_nan=False))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
