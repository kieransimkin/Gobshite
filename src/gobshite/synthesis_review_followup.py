"""Private follow-up of scheduled collection studies; no new capture or training.

Review effort is explicitly operator-reported active labour. The review
decision timestamp measures latency, not labour. Current qualified approval
is a censored observation, not an eventual acceptance rate.
"""
import argparse
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3

from . import synthesis_collection_observations as obs
from . import synthesis_qualification as q
from .synthesis_source_outcomes import attribution

SCHEMA='gobshite.collection-review-followup.v1'
MAX_ROWS=5000
MAX_BYTES=128*1024**2


def effort(value):
    if value is None:
        return None
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<value<=86400:
        raise ValueError('Invalid reported review effort')
    return value


def epoch(value):
    stamp=datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError('Expected timezone-aware review timestamp')
    return obs.stamp(stamp.timestamp())


def bucket():
    return {'screened_seconds':0.,'matched_corpus_clips':0,
            'approved_decisions':0,'rejected_decisions':0,
            'unresolved_at_cutoff':0,'currently_qualified_approved_clips':0,
            'no_longer_eligible_approved_clips':0,'observed_approved_seconds':0.,
            'completed_reviews_with_effort':0,'completed_reviews_missing_effort':0,
            'reported_active_review_seconds':0.,'review_latency_sum_seconds':0.}


def summarise(rows, items, adaptive_pin, rotation_pin, *, now, followup_seconds):
    """Match by both pins and receipt interval, then count a fixed follow-up."""
    obs.stamp(now)
    if type(followup_seconds) is not int or not 60<=followup_seconds<=365*86400:
        raise ValueError('Require explicit bounded review follow-up seconds')
    comparison=obs.compare(rows,adaptive_pin,rotation_pin)
    declared_horizon=comparison['review_followup_seconds']
    if declared_horizon is not None and declared_horizon!=followup_seconds:
        raise ValueError('Review horizon differs from predeclared study')
    if comparison['status']!='ready':
        return {'schema':SCHEMA,'status':'screening-incomplete','screening':comparison,
                'training_authorized':False}
    selected={}
    for arm,pin in (('adaptive',adaptive_pin),('rotation',rotation_pin)):
        prefix=sorted((r for r in rows if r['plan_sha256']==pin),key=lambda r:r['started_epoch'])
        for row in prefix[:comparison['arms'][arm]['successful_runs']]:
            selected[obs.key(row)]=row
    by_policy=defaultdict(list)
    for row in rows:
        obs._validate(row)
        by_policy[row['config_sha256']].append(row)
    totals={ident:bucket() for ident in selected}
    for ident,row in selected.items():
        if row['finished_epoch']>now:
            raise ValueError('Selected screening run is in the future')
        totals[ident]['screened_seconds']=row['counts']['screened_seconds']
    unmatched=ambiguous=outside=unbound=0
    seen=set()
    for item in items:
        clip=q.sha(item['clip_id'])
        if clip in seen:
            raise ValueError('Duplicate corpus clip in review follow-up')
        seen.add(clip)
        a=item['attribution']
        if a is None:
            unmatched+=1
            continue
        received=obs.stamp(a['received_epoch'])
        policy=q.sha(a['analysis_policy_sha256'])
        grant=q.sha(a['collection_permission_sha256'])
        possible=[r for r in by_policy[policy] if r['started_epoch']<=received
                  and (r['finished_epoch'] is None or received<=r['finished_epoch'])
                  and r.get('collection_permission_sha256',grant)==grant]
        if len(possible)>1:
            ambiguous+=1
            continue
        if not possible:
            unmatched+=1
            continue
        row=possible[0]
        if 'collection_permission_sha256' not in row:
            unbound+=1
            continue
        ident=obs.key(row)
        if ident not in selected:
            outside+=1
            continue
        out=totals[ident]
        seconds=item['seconds']
        if type(seconds) not in (int,float) or not math.isfinite(seconds) or not 0<seconds<=60:
            raise ValueError('Invalid native corpus clip duration')
        out['matched_corpus_clips']+=1
        decision=item['decision']
        if decision not in ('pending','approved','rejected'):
            raise ValueError('Invalid corpus decision')
        if type(item['currently_qualified']) is not bool or (decision!='approved' and item['currently_qualified']):
            raise ValueError('Invalid current approval status')
        review=item['reviewed_epoch']
        active=effort(item['active_review_seconds'])
        if decision=='pending':
            if review is not None or active is not None or item['currently_qualified']:
                raise ValueError('Pending clip has final review evidence')
        else:
            if not received<=obs.stamp(review)<=now:
                raise ValueError('Review time is inconsistent with capture and observation')
        cutoff=row['finished_epoch']+followup_seconds
        if decision=='pending' or review>cutoff:
            out['unresolved_at_cutoff']+=1
            continue
        out[decision+'_decisions']+=1
        out['review_latency_sum_seconds']+=review-received
        if active is None:
            out['completed_reviews_missing_effort']+=1
        else:
            out['completed_reviews_with_effort']+=1
            out['reported_active_review_seconds']+=active
        if decision=='approved':
            if item['currently_qualified']:
                out['currently_qualified_approved_clips']+=1
                out['observed_approved_seconds']+=seconds
            else:
                out['no_longer_eligible_approved_clips']+=1
    arms={arm:bucket() for arm in ('adaptive','rotation')}
    regions={arm:{} for arm in arms}
    maturity={arm:True for arm in arms}
    complete_binding={arm:True for arm in arms}
    runs=[]
    for ident,row in selected.items():
        arm=row['arm']
        out=totals[ident]
        # Credit is bounded by the exact run exposure, not proof of unique audio.
        out['observed_approved_seconds']=min(out['screened_seconds'],out['observed_approved_seconds'])
        mature=now>=row['finished_epoch']+followup_seconds
        bound='collection_permission_sha256' in row
        maturity[arm]&=mature
        complete_binding[arm]&=bound
        region=regions[arm].setdefault(row['region'],bucket())
        for k,v in out.items():
            arms[arm][k]+=v
            region[k]+=v
        runs.append({'run_sha256':ident,'arm':arm,'target_region':row['region'],
                     'followup_mature':mature,'permission_binding_present':bound,**out})
    def finish(out,ready):
        decisions=out['approved_decisions']+out['rejected_decisions']
        active=out['reported_active_review_seconds']
        out['mean_capture_to_review_seconds']=(out['review_latency_sum_seconds']/decisions
                                                 if decisions else None)
        out['approved_seconds_per_screened_hour']=(3600*out['observed_approved_seconds']/out['screened_seconds']
                                                    if ready and out['screened_seconds'] else None)
        out['completed_review_effort_complete']=bool(decisions and not out['completed_reviews_missing_effort'])
        out['approved_seconds_per_reported_completed_review_hour']=(
            3600*out['observed_approved_seconds']/active
            if ready and out['completed_review_effort_complete'] and active else None)
    for arm,out in arms.items():
        ready=maturity[arm] and complete_binding[arm]
        finish(out,ready)
        out['followup_mature']=maturity[arm]
        out['permission_bindings_complete']=complete_binding[arm]
        out['target_regions']=regions[arm]
        for reg in regions[arm].values():
            finish(reg,ready)
    def difference(field):
        a,b=(arms[k][field] for k in ('adaptive','rotation'))
        return a-b if a is not None and b is not None else None
    ready=all(maturity.values()) and all(complete_binding.values())
    return {'schema':SCHEMA,'status':'observed' if ready else 'incomplete-followup',
            'as_of_epoch':now,'followup_seconds':followup_seconds,
            'followup_predeclared':declared_horizon is not None,
            'arms':arms,'private_runs':runs,
            'unmatched_corpus_clips':unmatched,'ambiguous_corpus_clips':ambiguous,
            'unbound_legacy_corpus_clips':unbound,'outside_prefix_corpus_clips':outside,
            'approved_seconds_per_screened_hour_difference':difference('approved_seconds_per_screened_hour'),
            'approved_seconds_per_reported_completed_review_hour_difference':difference(
                'approved_seconds_per_reported_completed_review_hour'),
            'effort_basis':'operator-reported-active-seconds-for-completed-matched-decisions',
            'region_basis':'collection-target-not-verified-speaker-region',
            'corpus_admission_completeness_established':False,
            'qualification_scope':'supplied-private-research-corpus-and-pinned-report',
            'causal_effect_established':False,
            'training_authorized':False}


def corpus_items(db, qualification, pin, *, now):
    """Bounded local scan. Revalidate current approved records, never export."""
    from .synthesis_corpus import Corpus
    q.check(qualification,pipeline_sha256=qualification['pipeline_sha256'],
            expected_sha256=pin,pcm_sha256='0'*64,group_sha256='0'*64)
    if db.execute('PRAGMA user_version').fetchone()[0] not in (2,3):
        raise ValueError('Require existing research-only corpus')
    n,metadata_bytes,pcm_bytes=db.execute("""SELECT count(*),
        coalesce(sum(length(CAST(body AS BLOB))+coalesce(length(CAST(review AS BLOB)),0)),0),
        coalesce(sum(CASE WHEN decision='approved' THEN length(pcm) ELSE 0 END),0)
        FROM clips WHERE json_extract(body,'$.qualification_sha256')=?""",(pin,)).fetchone()
    if n>MAX_ROWS or metadata_bytes+pcm_bytes>MAX_BYTES:
        raise ValueError('Research follow-up scan exceeds bounded input budget')
    for row in db.execute("""SELECT id,body,review,decision,grant_id FROM clips
            WHERE json_extract(body,'$.qualification_sha256')=? ORDER BY id""",(pin,)):
        body=json.loads(row['body'])
        if q.digest(body)!=row['id'] or body['grant_id']!=row['grant_id']:
            raise ValueError('Corpus record binding changed')
        a=attribution(body)
        decision=row['decision']
        review=json.loads(row['review']) if row['review'] is not None else None
        if decision=='pending':
            if review is not None:
                raise ValueError('Unexpected pending review')
        elif decision not in ('approved','rejected') or review is None or review['decision']!=decision:
            raise ValueError('Corpus review decision mismatch')
        eligible=False
        if decision=='approved' and a is not None:
            grant=db.execute('SELECT body,revoked FROM grants WHERE id=?',(row['grant_id'],)).fetchone()
            if grant is None:
                raise ValueError('Approved clip missing grant')
            grant_body=json.loads(grant['body'])
            if q.digest(grant_body)!=row['grant_id']:
                raise ValueError('Approved grant digest differs')
            if grant['revoked'] is None and epoch(grant_body['expires_utc'])>now:
                entry,pcm=Corpus._entry(db,row['id'],qualification,pin)
                del entry,pcm
                eligible=True
        c,src=body['candidate'],body['source']
        yield {'clip_id':row['id'],'attribution':a,'seconds':(c['end']-c['start'])/src['rate'],
               'decision':decision,'reviewed_epoch':epoch(review['reviewed_utc']) if review else None,
               'active_review_seconds':effort(review.get('active_review_seconds')) if review else None,
               'currently_qualified':eligible}


def local_file(path):
    path=Path(path)
    if not path.is_absolute() or path.resolve()!=path or path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError('Require canonical existing private local file')
    return path


def report(ledger, registry, qualification_path, pin, adaptive_pin, rotation_pin, *, followup_seconds):
    registry=local_file(registry)
    qualification_path=local_file(qualification_path)
    with qualification_path.open('rb') as stream:
        raw=stream.read(8*1024**2+1)
    if len(raw)>8*1024**2:
        raise ValueError('Qualification exceeds input budget')
    qualification=json.loads(raw)
    now=datetime.now(timezone.utc).timestamp()
    rows=obs.Ledger(local_file(ledger)).read()
    with closing(sqlite3.connect(registry.as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN')
        items=list(corpus_items(db,qualification,q.sha(pin),now=now))
        result=summarise(rows,items,adaptive_pin,rotation_pin,now=now,followup_seconds=followup_seconds)
        db.commit()
    result['qualification_sha256']=pin
    result['rights_checked_at_report_time']=True
    return result


def main():
    parser=argparse.ArgumentParser(description='Private collection study review follow-up')
    for name in ('ledger','registry','qualification','qualification-sha256','adaptive-plan','rotation-plan'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--followup-seconds',type=int,required=True)
    args=parser.parse_args()
    result=report(args.ledger,args.registry,args.qualification,args.qualification_sha256,
                  args.adaptive_plan,args.rotation_plan,followup_seconds=args.followup_seconds)
    print(json.dumps(result,sort_keys=True,indent=2))
    return 0 if result['status']=='observed' else 2


if __name__=='__main__':
    raise SystemExit(main())
