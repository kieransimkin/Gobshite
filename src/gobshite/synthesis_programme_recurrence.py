"""Expand explicit, publisher-referenced recurrence rules into provisional leads.

No recurrence anchor, end time or holiday schedule is inferred. Full-day
dated replacements suppress the ordinary timetable, including spillover
from adjacent nights. Missing rows are gaps rather than guessed shows.
"""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import synthesis_programme_schedule as ps
from . import synthesis_qualification as q
from .synthesis_shmu_schedule import local_utc

SCHEMA = 'gobshite.publisher-programme-recurrence.v1'
MAX_RULES = 128
MAX_EXCEPTIONS = 32
HORIZON = timedelta(hours=24)


def local_date(value):
    if not isinstance(value,str) or len(value)!=10:
        raise ValueError('Expected explicit ISO local date')
    parsed=date.fromisoformat(value)
    if parsed.isoformat()!=value:
        raise ValueError('Expected canonical local date')
    return parsed


def integer(value,lo,hi):
    return type(value) is int and lo<=value<=hi


def show(row, *, replacement=False):
    if (not isinstance(row,dict)
            or not {'title','start_minute','end_minute','format'}<=set(row)
            or not ps.short(row['title'],300) or row['format'] not in (None,*ps.FORMATS)
            or not integer(row['start_minute'],0,1439)
            or not integer(row['end_minute'],1,1440 if replacement else 2879)
            or not 0<row['end_minute']-row['start_minute']<=1440):
        raise ValueError('Invalid explicit programme wall-clock interval')


def rule(row):
    if not isinstance(row,dict):
        raise ValueError('Invalid recurrence rule')
    show(row)
    keys={'title','start_minute','end_minute','format','kind'}
    if row.get('kind')=='weekly':
        if (set(row)!=keys|{'anchor_monday','interval_weeks','weekdays'}
                or not integer(row['interval_weeks'],1,8)
                or not isinstance(row['weekdays'],list)
                or not 1<=len(row['weekdays'])<=7
                or any(not integer(v,0,6) for v in row['weekdays'])
                or len(set(row['weekdays']))!=len(row['weekdays'])
                or local_date(row['anchor_monday']).weekday()!=0):
            raise ValueError('Weekly recurrence requires an explicit Monday anchor and weekdays')
    elif row.get('kind')=='monthly':
        if (set(row)!=keys|{'ordinal','weekday'}
                or type(row['ordinal']) is not int or row['ordinal'] not in (-1,1,2,3,4,5)
                or not integer(row['weekday'],0,6)):
            raise ValueError('Monthly recurrence requires an explicit ordinal weekday')
    else:
        raise ValueError('Unsupported recurrence kind')


def occurs(row, day):
    if row['kind']=='weekly':
        anchor=local_date(row['anchor_monday'])
        weeks=(day-anchor).days//7
        return weeks>=0 and weeks%row['interval_weeks']==0 and day.weekday() in row['weekdays']
    if day.weekday()!=row['weekday']:
        return False
    if row['ordinal']==-1:
        return (day+timedelta(days=7)).month!=day.month
    return (day.day-1)//7+1==row['ordinal']


def expand(obj,source_id,now):
    keys={'schema','source_id','published_reference','retrieved_utc','valid_until_utc',
          'valid_from_date','valid_through_date','rules','exceptions'}
    if (not isinstance(obj,dict) or set(obj)!=keys or obj['schema']!=SCHEMA
            or obj['source_id']!=source_id):
        raise ValueError('Invalid source-bound programme recurrence')
    if now.tzinfo is None:
        raise ValueError('Expected timezone-aware expansion clock')
    now=now.astimezone(timezone.utc)
    zone=ZoneInfo('Europe/London')
    today=now.astimezone(zone).date()
    first,last=local_date(obj['valid_from_date']),local_date(obj['valid_through_date'])
    if not first<=today<=last or not 0<=(last-first).days<=366:
        raise ValueError('Recurrence is outside its explicit local validity dates')
    fetched,expiry=ps.stamp(obj['retrieved_utc']),ps.stamp(obj['valid_until_utc'])
    if not fetched<=now<expiry or not fetched<expiry<=fetched+timedelta(days=14):
        raise ValueError('Recurrence snapshot is stale or not current')
    rules,exceptions=obj['rules'],obj['exceptions']
    if (not isinstance(rules,list) or len(rules)>MAX_RULES
            or not isinstance(exceptions,list) or len(exceptions)>MAX_EXCEPTIONS):
        raise ValueError('Bound recurrence inventory')
    for row in rules:
        rule(row)
    if len({q.digest(row) for row in rules})!=len(rules):
        raise ValueError('Duplicate recurrence rule')
    overrides={}
    for entry in exceptions:
        if not isinstance(entry,dict) or set(entry)!={'date','programmes'}:
            raise ValueError('Require full-day dated replacement')
        day=local_date(entry['date'])
        rows=entry['programmes']
        if not first<=day<=last or day in overrides or not isinstance(rows,list) or len(rows)>64:
            raise ValueError('Invalid or duplicate dated replacement')
        for row in rows:
            show(row,replacement=True)
            if set(row)!={'title','start_minute','end_minute','format'}:
                raise ValueError('Unexpected dated replacement fields')
        overrides[day]=rows
    limit=local_utc(last+timedelta(days=1),0,zone)
    if limit is None:
        raise ValueError('Ambiguous recurrence validity boundary')
    expiry=min(expiry,now+HORIZON,limit)
    programmes=[]
    for offset in (-1,0,1,2):
        day=today+timedelta(days=offset)
        if not first<=day<=last:
            continue
        if day in overrides:
            rows=overrides[day]
        else:
            rows=[row for row in rules if occurs(row,day)]
        for row in rows:
            # Never let an ordinary overnight slot spill into a replacement
            # day. Suppress the whole occurrence rather than invent a cut.
            tomorrow=day+timedelta(days=1)
            if day not in overrides and row['end_minute']>1440 and (tomorrow in overrides or tomorrow>last):
                continue
            a,b=(local_utc(day,row[k],zone) for k in ('start_minute','end_minute'))
            if a is None or b is None or not a<b<=a+timedelta(days=1):
                continue
            if b<=now or a>=expiry:
                continue
            programmes.append({'title':row['title'],'start_utc':a.isoformat(),
                               'end_utc':b.isoformat(),'format':row['format']})
    programmes.sort(key=lambda row:(row['start_utc'],row['end_utc'],row['title']))
    snapshot={'schema':ps.SCHEMA,'source_id':source_id,
        'published_reference':obj['published_reference'],'retrieved_utc':obj['retrieved_utc'],
        'valid_until_utc':expiry.isoformat(),'programmes':programmes,
        'schedule_basis':'recurring-rule-template','recurrence_sha256':q.digest(obj)}
    return ps.validate(snapshot,source_id)
