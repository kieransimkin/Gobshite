"""Bounded publisher schedule snapshots and station-level response metadata.

A match is a received-time lead, not an on-air timestamp or proof of content.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from urllib.parse import urlsplit

from . import synthesis_qualification as q

SCHEMA = 'gobshite.publisher-programme-schedule.v1'
MAX_BYTES = 512*1024
MAX_ENTRIES = 1024
FORMATS = ('interview','discussion','monologue','narration','spontaneous-dialogue','other')
LEADS = {'scheduled-lead','weekly-template-lead','dated-page-lead','recurrence-template-lead'}


def stamp(raw):
    if not isinstance(raw,str) or len(raw)>48:
        raise ValueError('Expected timezone-aware schedule timestamp')
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        raise ValueError('Expected timezone-aware schedule timestamp')
    return value.astimezone(timezone.utc)


def short(value, limit):
    return (isinstance(value,str) and 0<len(value)<=limit
            and all(c.isprintable() for c in value))


def validate(obj, source_id):
    if (not isinstance(obj,dict) or set(obj)-{'schedule_basis','recurrence_sha256'}!={'schema','source_id','published_reference',
            'retrieved_utc','valid_until_utc','programmes'} or obj['schema']!=SCHEMA
            or obj['source_id']!=source_id):
        raise ValueError('Invalid source-bound programme schedule')
    if 'schedule_basis' in obj and obj['schedule_basis'] not in ('recurring-weekly-template','publisher-day-heading','recurring-rule-template'):
        raise ValueError('Unknown programme schedule basis')
    if obj.get('schedule_basis')=='recurring-rule-template':
        q.sha(obj.get('recurrence_sha256'))
    elif 'recurrence_sha256' in obj:
        raise ValueError('Recurrence digest requires recurrence basis')
    ref=obj['published_reference']
    if not short(ref,1000):
        raise ValueError('Invalid publisher reference')
    url=urlsplit(ref)
    if (url.scheme!='https' or not url.hostname or url.username is not None
            or url.password is not None or url.query or url.fragment):
        raise ValueError('Expected credential-free publisher HTTPS reference')
    fetched,expiry=stamp(obj['retrieved_utc']),stamp(obj['valid_until_utc'])
    if not fetched<expiry<=fetched+timedelta(days=14):
        raise ValueError('Bound publisher snapshot freshness')
    rows=obj['programmes']
    if not isinstance(rows,list) or len(rows)>MAX_ENTRIES:
        raise ValueError('Bound publisher programme inventory')
    for row in rows:
        if (not isinstance(row,dict) or set(row)!={'title','start_utc','end_utc','format'}
                or not short(row['title'],300)
                or row['format'] not in (None,*FORMATS)):
            raise ValueError('Invalid publisher programme entry')
        a,b=stamp(row['start_utc']),stamp(row['end_utc'])
        if not a<b<=a+timedelta(days=1):
            raise ValueError('Invalid programme time range')
    return obj


def load(path, source_id, expected_sha256, *, now=None):
    path=Path(path)
    if (not path.is_absolute() or path.resolve()!=path or path.is_symlink()
            or path.is_junction() or not path.is_file()):
        raise ValueError('Use an existing canonical local schedule snapshot')
    with path.open('rb') as stream:
        raw=stream.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError('Publisher schedule exceeds byte budget')
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out:
                raise ValueError('Duplicate publisher schedule field')
            out[k]=v
        return out
    obj=json.loads(raw,object_pairs_hook=unique)
    if q.digest(obj)!=q.sha(expected_sha256):
        raise ValueError('Publisher schedule digest changed')
    from . import synthesis_programme_recurrence as recurrence
    if isinstance(obj,dict) and obj.get('schema')==recurrence.SCHEMA:
        return recurrence.expand(obj,source_id,now or datetime.now(timezone.utc))
    return validate(obj,source_id)


def bundled_snapshot(source_id, *, now=None):
    """Use a dated bundled publisher document only for its exact source/window."""
    if source_id!='gtfm':
        return None
    from importlib.resources import files
    from . import synthesis_programme_recurrence as recurrence
    raw=files('gobshite.data').joinpath('publisher-holiday-schedules.json').read_bytes()
    if len(raw)>MAX_BYTES:
        raise ValueError('Bundled holiday schedule exceeds size limit')
    obj=json.loads(raw)
    now=now or datetime.now(timezone.utc)
    if not stamp(obj['retrieved_utc'])<=now<stamp(obj['valid_until_utc']):
        return None
    return recurrence.expand(obj,source_id,now)


def match(obj, source_id, received_utc, configured_programme):
    validate(obj,source_id)
    received=stamp(received_utc)
    base={'snapshot_sha256':q.digest(obj),'publisher_reference':obj['published_reference'],
          'retrieved_utc':obj['retrieved_utc'],'clock_basis':'receiver-wall-clock',
          'broadcast_identity_verified':False}
    if 'schedule_basis' in obj:
        base['schedule_basis']=obj['schedule_basis']
    if 'recurrence_sha256' in obj:
        base['recurrence_sha256']=obj['recurrence_sha256']
    if not stamp(obj['retrieved_utc'])<=received<stamp(obj['valid_until_utc']):
        return {**base,'status':'snapshot-not-current'}
    rows=[r for r in obj['programmes'] if stamp(r['start_utc'])<=received<stamp(r['end_utc'])]
    if len(rows)!=1:
        return {**base,'status':'ambiguous' if rows else 'no-match'}
    row=rows[0]
    # A two-minute guard avoids treating a near-boundary timestamp as a
    # confident show lead. Actual stream lag can be longer.
    if min(received-stamp(row['start_utc']),stamp(row['end_utc'])-received)<timedelta(minutes=2):
        return {**base,'status':'near-boundary'}
    conflict=configured_programme is not None and configured_programme.strip().casefold()!=row['title'].strip().casefold()
    status = {'recurring-weekly-template':'weekly-template-lead',
              'publisher-day-heading':'dated-page-lead',
              'recurring-rule-template':'recurrence-template-lead'}.get(base.get('schedule_basis'),'scheduled-lead')
    return {**base,'status':'configured-title-conflict' if conflict else status,
            'programme':row}


def response_metadata(response):
    """Bound station-level ICY response headers; never request interleaved metadata."""
    get=getattr(response,'getheader',None)
    if get is None:
        return {}
    result={}
    for name in ('icy-name','icy-genre','icy-description'):
        value=get(name)
        if short(value,300):
            result[name]=value
    return result
