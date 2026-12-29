"""Private current corpus follow-up for predeclared screening study arms."""
from collections import defaultdict
from datetime import datetime, timezone
import json
import math

from . import synthesis_collection_observations as obs
from . import synthesis_qualification as q
from . import synthesis_review_effort as effort
from .synthesis_source_outcomes import attribution

MAX_ROWS=5000
MAX_METADATA=64*1024**2
MAX_AUDIO=128*1024**2


def epoch(value):
    stamp=datetime.fromisoformat(value)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError('Require timezone-aware review/capture clock')
    return obs.stamp(stamp.timestamp())


def _arm():
    return {'matched_corpus_clips':0,'pending_clips':0,'rejected_clips':0,
            'currently_approved_clips':0,'inactive_approved_clips':0,
            'raw_currently_approved_seconds':0.,'matched_approved_seconds':0.,
            'final_reviews':0,'reviews_with_effort':0,'reviews_without_effort':0,
            'recorded_final_review_seconds':0.,'capture_to_decision_seconds_sum':0.}


def match_runs(rows, comparison, adaptive_pin, rotation_pin):
    """Include competing runs outside the study when resolving receipt times."""
    if comparison['status']!='ready':
        raise ValueError('Screening comparison is incomplete')
    by_policy=defaultdict(list)
    selected={}
    for row in rows:
        obs._validate(row)
        by_policy[row['config_sha256']].append(row)
    for arm,pin in (('adaptive',adaptive_pin),('rotation',rotation_pin)):
        exposure=0.
        for row in sorted((x for x in rows if x['plan_sha256']==pin),
                          key=lambda x:x['started_epoch']):
            ident=obs.key(row)
            selected[ident]=(arm,row)
            exposure+=row['counts']['screened_seconds']
            if math.isclose(exposure,comparison['screened_budget_seconds'],
                            rel_tol=0.,abs_tol=1e-6):
                break
    return by_policy,selected


def summarize(rows, adaptive_pin, rotation_pin, items, *, as_of_epoch):
    """Aggregate bounded, already checked corpus records; no identity is output."""
    as_of_epoch=obs.stamp(as_of_epoch)
    comparison=obs.compare(rows,adaptive_pin,rotation_pin)
    by_policy,selected=match_runs(rows,comparison,adaptive_pin,rotation_pin)
    if any(row['finished_epoch']>as_of_epoch for _,row in selected.values()):
        raise ValueError('Follow-up clock predates completed screening')
    arms={arm:_arm() for arm in obs.ARMS}
    per_run={key:0. for key in selected}
    unmatched=outside=0
    for item in items:
        a=item['attribution']
        if a is None:
            unmatched+=1
            continue
        received=obs.stamp(a['received_epoch'])
        matches=[r for r in by_policy.get(a['analysis_policy_sha256'],[])
                 if r['started_epoch']<=received and
                 (r['finished_epoch'] is None or received<=r['finished_epoch'])]
        if len(matches)!=1:
            unmatched+=1
            continue
        key=obs.key(matches[0])
        if key not in selected:
            outside+=1
            continue
        arm,_=selected[key]
        out=arms[arm]
        out['matched_corpus_clips']+=1
        decision=item['decision']
        if decision=='pending':
            out['pending_clips']+=1
            continue
        if decision not in ('approved','rejected'):
            raise ValueError('Invalid corpus decision')
        out['final_reviews']+=1
        reviewed=obs.stamp(item['reviewed_epoch'])
        if not received<=reviewed<=as_of_epoch:
            raise ValueError('Review decision outside observed clock')
        out['capture_to_decision_seconds_sum']+=reviewed-received
        seconds=item['review_effort_seconds']
        if seconds is None:
            out['reviews_without_effort']+=1
        else:
            out['recorded_final_review_seconds']+=effort.effort(seconds)['seconds']
            out['reviews_with_effort']+=1
        if decision=='rejected':
            out['rejected_clips']+=1
        elif not item['active_approved']:
            out['inactive_approved_clips']+=1
        else:
            duration=item['seconds']
            if type(duration) not in (int,float) or not math.isfinite(duration) or not 0<duration<=60:
                raise ValueError('Invalid qualified clip duration')
            out['currently_approved_clips']+=1
            out['raw_currently_approved_seconds']+=duration
            per_run[key]+=duration
    for key,(arm,row) in selected.items():
        arms[arm]['matched_approved_seconds']+=min(per_run[key],row['counts']['screened_seconds'])
    for arm,out in arms.items():
        screened=comparison['arms'][arm]['screened_seconds']
        approved=out['matched_approved_seconds']
        reviews=out['final_reviews']
        measured=out['recorded_final_review_seconds']
        complete=bool(reviews) and not out['pending_clips'] and not out['reviews_without_effort']
        out['screened_seconds']=screened
        out['observed_approved_seconds_per_screened_hour']=3600*approved/screened
        out['matched_final_review_effort_complete']=complete
        out['approved_seconds_per_recorded_final_review_hour']=(
            3600*approved/measured if complete and measured else None)
        out['mean_capture_to_decision_seconds']=(
            out.pop('capture_to_decision_seconds_sum')/reviews if reviews else None)
        last=max(row['finished_epoch'] for a,row in selected.values() if a==arm)
        out['seconds_since_last_screening_run']=as_of_epoch-last
    return {'schema':'gobshite.collection-corpus-followup.v1',
            'as_of_epoch':as_of_epoch,'arms':arms,
            'unattributed_qualification_clips':unmatched,
            'outside_study_qualification_clips':outside,
            'scope':'current-qualification-corpus-matched-study-prefix',
            'full_pipeline_review_effort_measured':False,
            'all_retained_clips_followed_up':False,
            'causal_effect_established':False,'training_authorized':False}


def report(corpus, rows, adaptive_pin, rotation_pin, *, qualification_report, qualification_sha256):
    """Inspect one bounded corpus transaction; revalidate currently approved PCM."""
    from .synthesis_corpus import Corpus
    if not isinstance(corpus,Corpus) or not corpus.research_only:
        raise PermissionError('Require the separate research corpus')
    pin=q.sha(qualification_sha256)
    q.check(qualification_report,pipeline_sha256=qualification_report['pipeline_sha256'],
            expected_sha256=pin,pcm_sha256='0'*64,group_sha256='0'*64)
    comparison=obs.compare(rows,adaptive_pin,rotation_pin)
    by_policy,selected=match_runs(rows,comparison,adaptive_pin,rotation_pin)
    items=[]
    other=0
    with corpus.tx() as db:
        now=datetime.now(timezone.utc).timestamp()
        sizes=db.execute("""SELECT id,length(CAST(body AS BLOB)),COALESCE(length(CAST(review AS BLOB)),0),
            length(pcm) FROM clips ORDER BY id LIMIT ?""",(MAX_ROWS+1,)).fetchall()
        if len(sizes)>MAX_ROWS or sum(x[1]+x[2] for x in sizes)>MAX_METADATA:
            raise ValueError('Corpus follow-up metadata budget exceeded')
        used=0
        for key,_,_,pcm_size in sizes:
            row=db.execute('SELECT body,decision,review,grant_id FROM clips WHERE id=?',(key,)).fetchone()
            body=json.loads(row['body'])
            if q.digest(body)!=key or body['grant_id']!=row['grant_id']:
                raise ValueError('Corpus follow-up clip binding differs')
            if body['qualification_sha256']!=pin:
                other+=1
                continue
            a=attribution(body)
            item={'attribution':a,'decision':row['decision']}
            if a is None:
                items.append(item)
                continue
            received=a['received_epoch']
            matches=[r for r in by_policy.get(a['analysis_policy_sha256'],[])
                     if r['started_epoch']<=received and
                     (r['finished_epoch'] is None or received<=r['finished_epoch'])]
            if len(matches)!=1 or obs.key(matches[0]) not in selected:
                items.append(item)
                continue
            if row['decision']=='pending':
                if row['review'] is not None:
                    raise ValueError('Pending clip has final review')
                items.append(item)
                continue
            review=json.loads(row['review'])
            if review['decision']!=row['decision']:
                raise ValueError('Review decision differs from corpus state')
            item.update(reviewed_epoch=epoch(review['reviewed_utc']),
                        review_effort_seconds=effort.read(review),
                        active_approved=False)
            if row['decision']=='approved':
                grant=db.execute('SELECT body,revoked FROM grants WHERE id=?',(row['grant_id'],)).fetchone()
                if grant is None:
                    raise ValueError('Missing corpus grant')
                grant_body=json.loads(grant['body'])
                if q.digest(grant_body)!=row['grant_id']:
                    raise ValueError('Corpus grant binding differs')
                if grant['revoked'] is None and epoch(grant_body['expires_utc'])>now:
                    if used+pcm_size>MAX_AUDIO:
                        raise ValueError('Corpus follow-up audio verification budget exceeded')
                    used+=pcm_size
                    entry,pcm=corpus._entry(db,key,qualification_report,pin)
                    del pcm
                    item.update(active_approved=True,
                                seconds=entry['audio']['frames']/entry['audio']['sample_rate'])
            items.append(item)
        result=summarize(rows,adaptive_pin,rotation_pin,items,as_of_epoch=now)
    result['qualification_sha256']=pin
    result['excluded_other_qualification_clips']=other
    return result
