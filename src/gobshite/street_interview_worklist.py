"""Metadata-only street interview worklist; filming location is not accent."""
from datetime import datetime, timezone
import math
import os
from pathlib import Path
import re

from . import street_interviews as street
from . import youtube_audio as audio

SCHEMA='gobshite.street-interview-worklist.v1'
POLICY='gobshite.street-interview-priority.v1'
MAX_CANDIDATES=2000
MAX_STORED=10000
MAX_COMBINED_CANDIDATES=12000 # 2000 RSS + 10000 historical observations
# Geographic search buckets, not dialect labels or speaker-origin evidence.
GROUPS={
    'scotland':'Ayr|Bellshill|Govanhill|Glasgow|Kilmarnock|Dundee|Edinburgh|Aberdeen|Inverness|Paisley|Perth|Stirling|Falkirk|Dunfermline|Dumfries|Greenock|Motherwell|Cumbernauld',
    'north-west':'Liverpool|Manchester|Blackburn|Blackpool|Bolton|Wigan|Preston|Burnley|Chorley|Salford|Oldham|Rochdale|Stockport|Warrington|Ellesmere Port|Chester|Birkenhead|Southport|St Helens|Carlisle|Macclesfield|Crewe|Bury|Accrington|Morecambe|Lancaster',
    'yorkshire':'Leeds|Hull|Sheffield|Bradford|York|Doncaster|Barnsley|Wakefield|Huddersfield|Halifax|Grimsby|Scarborough|Rotherham|Keighley',
    'north-east':'Newcastle upon Tyne|Sunderland|Middlesbrough|Gateshead|Durham|South Shields|Redcar|Hartlepool|Darlington',
    'east-midlands':'Nottingham|Derby|Leicester|Chesterfield|Mansfield|Belper|Lincoln|Loughborough|Corby|Northampton|Kettering',
    'west-midlands':'Birmingham|Wolverhampton|Walsall|Coventry|Stoke-on-Trent|Sutton Coldfield|Dudley|West Bromwich|Telford|Shrewsbury',
    'south-west':'Bristol|Bath|Plymouth|Exeter|Truro|Torquay|Paignton|Taunton|Weston-super-Mare|Gloucester|Cheltenham|Falmouth|Penzance|Newquay|Bournemouth|Poole',
    'south-east':'Portsmouth|Southampton|Brighton|Hastings|Eastbourne|Reading|Oxford|Canterbury|Worthing|Bognor Regis|Chichester|Crawley|Maidstone|Rochester|Margate|Ramsgate',
    'east-anglia':"Norwich|Ipswich|Cambridge|King's Lynn|Bury St Edmunds|Colchester|Chelmsford|Lowestoft|Great Yarmouth|Peterborough",
    'london':'London|Croydon|Brixton|Hackney|Bethnal Green|Whitechapel','wales':'Cardiff|Swansea|Newport|Wrexham|Pontypridd|Merthyr Tydfil|Llanelli|Aberystwyth',
    'northern-ireland':'Belfast|Derry|Newtownabbey|Lisburn|Armagh|Newry|Omagh|Enniskillen',
}
REGIONS={p:r for r,names in GROUPS.items() for p in names.split('|')}
CHANNEL_URL=re.compile(r'https://www\.youtube\.com/channel/(UC[A-Za-z0-9_-]{22})/?')


def channels(sources):
    return {source_id:{m[1] for ref in row['references'] if (m:=CHANNEL_URL.fullmatch(ref))}
            for source_id,row in sources.items()
            if row['kind']=='creator-interviews' and row['status']=='research-lead'
            and row['evidence']=='publisher'}


def title(value):
    if not isinstance(value,str):
        return None
    value=' '.join(value.split())
    if not 1<=len(value)<=500 or any(ord(c)<32 or 127<=ord(c)<=159 for c in value):
        return None
    return value


def remember(db,source_id,watch_id,episode,episode_id,known,stamp):
    """Only channel-validated metadata from the feed path, never a manifest."""
    video,channel=episode.get('video_id'),episode.get('channel_id')
    if (not isinstance(video,str) or not audio.VIDEO.fullmatch(video)
            or not isinstance(channel,str) or channel not in known.get(source_id,set())
            or episode['url']!='https://www.youtube.com/watch?v='+video):
        return
    name=title(episode.get('title'))
    if name is None:
        return
    # Retain the latest verified title snapshot. Bound new rows, don't evict
    # prior evidence or impede ordinary URL discovery when the cap is reached.
    if (db.execute('SELECT 1 FROM regional_youtube_titles WHERE episode_id=?',(episode_id,)).fetchone() is None
            and db.execute('SELECT count(*) FROM regional_youtube_titles').fetchone()[0]>=MAX_STORED):
        return
    db.execute('''INSERT INTO regional_youtube_titles
        (episode_id,watch_id,video_id,channel_id,title,observed_utc) VALUES(?,?,?,?,?,?)
        ON CONFLICT(episode_id) DO UPDATE SET watch_id=excluded.watch_id,
        title=excluded.title,observed_utc=excluded.observed_utc''',
        (episode_id,watch_id,video,channel,name,stamp))


def timestamp(value):
    dt=datetime.fromisoformat(value.replace('Z','+00:00'))
    if dt.tzinfo is None:
        raise ValueError('Require timezone-aware coverage timestamp')
    return dt.timestamp()


def deficits(report,targets):
    if (not isinstance(report,dict) or report.get('schema')!='gobshite.synthesis-research-coverage.v1'
            or report.get('truncated') is not False or report.get('training_authorized') is not False
            or type(report.get('excluded_other_qualification')) is not int
            or report['excluded_other_qualification']!=0
            or not isinstance(report.get('regions'),dict)
            or not isinstance(targets,dict) or not 1<=len(targets)<=32):
        raise ValueError('Require complete single-qualification coverage snapshot')
    for key in ('qualification_sha256','targets_sha256','profiles_sha256'):
        if not isinstance(report.get(key),str) or not audio.HEX.fullmatch(report[key]):
            raise ValueError('Missing coverage provenance')
    result={}
    for region,target in targets.items():
        if (region not in set(REGIONS.values())|{'east-anglia'} or type(target) not in (int,float)
                or not math.isfinite(target) or not 0<target<=10**7):
            raise ValueError('Invalid regional duration target')
        row=report['regions'].get(region)
        if row is None:
            continue # unmeasured, not zero
        seconds=row.get('approved_seconds')
        if type(seconds) not in (int,float) or not math.isfinite(seconds) or not 0<=seconds<=10**9:
            raise ValueError('Invalid approved regional duration')
        result[region]=max(0.,1-seconds/target)
    return result


DEFAULT_APPROVED_SECONDS=3600
MAX_SNAPSHOT_AGE=7*86400


def automatic_coverage(state,workspace,*,now=None,publishers=False,duration_only=False):
    """Reuse the idle collection controller's atomic aggregate snapshot.

    No model calls, corpus writes, or extra corpus scanning on the REST thread.
    The current host plan, not a pending-audio target, binds this feedback.
    """
    value=os.environ.get('GOBSHITE_SYNTHESIS_COLLECTION_PLAN')
    if not value or state is None:
        return {},None,'not-configured'
    try:
        state=Path(state)
        path=Path(value)
        if (not path.is_absolute() or path.resolve()!=path
                or path.is_relative_to(workspace)):
            raise ValueError('Require private collection plan')
        plan=audio.load_json(path,256*1024)
        if plan.get('schema')!='gobshite.synthesis-collection-plan.v1':
            raise ValueError('Invalid collection plan')
        binding=plan.get('research_corpus')
        if binding is None:
            return {},None,'not-configured'
        if not isinstance(binding,dict) or not audio.HEX.fullmatch(binding['qualification_sha256']):
            raise ValueError('Invalid corpus binding')
        file=state/'synthesis-collection-coverage.json'
        if not file.exists():
            return {},None,'awaiting-feedback'
        report=audio.load_json(file)
        if (report.get('schema')!='gobshite.synthesis-collection-coverage.v1'
                or report.get('plan_sha256')!=audio.digest(plan)):
            raise ValueError('Feedback is not bound to the current plan')
        observed=report['as_of_epoch']
        if type(observed) not in (int,float) or not math.isfinite(observed):
            raise ValueError('Invalid collection feedback time')
        current=(now or datetime.now(timezone.utc)).timestamp()
        if not 0<=current-observed<=MAX_SNAPSHOT_AGE:
            return {},None,'stale'
        feedback=report.get('research_corpus')
        if not isinstance(feedback,dict) or feedback.get('status')!='ready' or feedback.get('feedback_applied') is not True:
            return {},None,'incomplete'
        if (feedback.get('qualification_sha256')!=binding['qualification_sha256']
                or type(feedback.get('unindexed_approved_rows')) is not int
                or feedback['unindexed_approved_rows']!=0
                or feedback.get('training_authorized') is not False):
            raise ValueError('Invalid approved corpus feedback')
        # The controller already excluded incomplete and mixed-qualification
        # data. Independently check the scalar/provenance contract at intake.
        normalized={'schema':'gobshite.synthesis-research-coverage.v1','truncated':False,
                    **{k:feedback[k] for k in ('qualification_sha256','targets_sha256',
                        'profiles_sha256','excluded_other_qualification','regions','training_authorized')}}
        targets={r:DEFAULT_APPROVED_SECONDS for r in set(REGIONS.values())}
        gaps=deficits(normalized,targets)
        # Optional additive evidence: legacy or malformed alias summaries
        # retain duration-based discovery priorities, not inferred diversity.
        if not duration_only and 'target_alias_coverage' in feedback:
            try:
                from . import synthesis_target_diversity as diversity
                alias_gaps=diversity.gaps(feedback['target_alias_coverage'],
                    feedback['regions'],feedback['targets_sha256'])
                gaps=diversity.combine(gaps,alias_gaps)
            except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
                pass
        if publishers:
            from .youtube_catalogue_yield import publisher_bonuses
            outcomes=feedback.get('youtube_publisher_outcomes')
            if outcomes is None or (isinstance(outcomes,dict) and outcomes.get('complete') is False):
                return {},None,'awaiting-publisher-feedback'
            gaps=publisher_bonuses(outcomes,gaps)
            # Efficiency is a separate advisory bonus; malformed, expired or
            # changed inventory feedback must not invalidate baseline coverage.
            try:
                from .youtube_efficiency_feedback import binding as efficiency_binding
                from .youtube_efficiency_policy import bonuses as efficiency_bonuses
                _,bound=efficiency_binding(state,report['plan_sha256'],binding['qualification_sha256'])
                snapshot=report.get('youtube_efficiency')
                if (bound is not None and isinstance(snapshot,dict)
                        and snapshot.get('publisher_outcomes_sha256')==audio.digest(outcomes)):
                    for channel,bonus in efficiency_bonuses(snapshot,bound,current).items():
                        gaps[channel]=gaps.get(channel,0)+bonus
            except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError):
                pass
        return gaps,audio.digest(report),'available'
    except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError):
        return {},None,'invalid'


def coverage_policy(workspace,*,now=None,state=None):
    """Explicit snapshot override, otherwise automatic corpus feedback."""
    value=os.environ.get('GOBSHITE_YOUTUBE_PRIORITY')
    if not value:
        return automatic_coverage(state,workspace,now=now)
    try:
        path=Path(value)
        if not path.is_absolute() or path.resolve()!=path or path.is_relative_to(workspace):
            raise ValueError('Require private priority configuration')
        obj=audio.load_json(path,256*1024)
        if set(obj)!={'schema','coverage','coverage_sha256','observed_utc','target_seconds'} or obj['schema']!=POLICY:
            raise ValueError('Invalid priority configuration')
        t=timestamp(obj['observed_utc'])
        current=(now or datetime.now(timezone.utc)).timestamp()
        if not 0<=current-t<=7*86400:
            return {},None,'stale'
        p=Path(obj['coverage'])
        if not p.is_absolute() or p.resolve()!=p or p.is_relative_to(workspace):
            raise ValueError('Require private coverage snapshot')
        report=audio.load_json(p)
        if audio.digest(report)!=obj['coverage_sha256']:
            raise ValueError('Coverage pin differs')
        return deficits(report,obj['target_seconds']),obj['coverage_sha256'],'available'
    except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError):
        return {},None,'invalid'


def rank(rows,shortfalls,*,existing=(),limit=50,coverage_pin=None,coverage_status='not-configured'):
    if type(limit) is not int or not 1<=limit<=100:
        raise ValueError('Bound street interview worklist to 1–100 rows')
    if len(rows)>MAX_COMBINED_CANDIDATES+1:
        raise ValueError('Unbounded candidate list')
    known=set(existing)
    result={}
    for row in rows[:MAX_COMBINED_CANDIDATES]:
        video=row['video_id']
        if video in known:
            continue
        place=street.title_place(row['title'])
        region=REGIONS.get(place)
        deficit=shortfalls.get(region)
        item={**row,'filming_location_lead':place,'candidate_region':region,
              'relative_approved_duration_shortfall':deficit,'accent_verified':False,
              'download_authorized':False,'training_authorized':False}
        # Measured deficits first, then located unmeasured leads, then other
        # titles. Dated RSS first within a tier; undated catalogue leads
        # retain their listing position rather than an invented timestamp.
        undated=row['published'] is None
        priority=(0 if deficit is not None and deficit>0 else 1 if region and deficit is None
                  else 2 if region else 3,
                  -(deficit or 0),undated,0 if undated else -timestamp(row['published']),
                  row.get('catalogue_position',0),video,row['source_id'])
        # Prefer channel-validated dated RSS evidence over a flat listing
        # even when a stale catalogue title would rank higher.
        if (video not in result or (undated,priority)<
                (result[video][1]['published'] is None,result[video][0])):
            result[video]=(priority,item)
    ordered=sorted(result.values(),key=lambda x:x[0])
    return {'schema':SCHEMA,'coverage_status':coverage_status,'coverage_sha256':coverage_pin,
            'candidate_scan_truncated':len(rows)>MAX_COMBINED_CANDIDATES,
            'candidate_count':len(ordered),'rows':[v for _,v in ordered[:limit]],
            'review_required':True,'download_authorized':False,'training_authorized':False}
