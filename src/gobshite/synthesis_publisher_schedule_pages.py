"""Source-specific parsers for published daily and weekday schedule pages.

Parse semantic headings and explicit time ranges; never infer a show from
the next start time, a presenter name or a now-playing widget.
"""
from datetime import datetime, timedelta
from html.parser import HTMLParser
import re
from zoneinfo import ZoneInfo

from . import synthesis_programme_schedule as ps
from .synthesis_shmu_schedule import DAYS, local_utc, minutes

BLOCKS={'address','article','aside','blockquote','br','dd','div','dl','dt','figcaption',
        'figure','footer','form','header','hr','li','main','nav','ol','p','section',
        'table','tbody','td','th','tr','ul'}
HEADINGS={'h1','h2','h3','h4','h5','h6'}
HIDDEN={'script','style','template','noscript'}
RANGE=re.compile(r'(\d{1,2})(?::(\d{2}))?\s*(am|pm)\s*[-–—]\s*'
                 r'(\d{1,2})(?::(\d{2}))?\s*(am|pm)',re.I)
DATE=re.compile(r'('+'|'.join(DAYS)+r')\s+(\d{1,2})(st|nd|rd|th)\s+'
                r'(January|February|March|April|May|June|July|August|September|October|November|December)(?:\s+(\d{4}))?',re.I)
MONTHS=('January','February','March','April','May','June','July','August','September','October','November','December')


class Blocks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.events=[]
        self.parts=[]
        self.heading=None
        self.hidden=[]

    def flush(self):
        text=' '.join(''.join(self.parts).split())
        if text:
            self.events.append((self.heading or 'text',text))
            if len(self.events)>12000:
                raise ValueError('Publisher page block budget exceeded')
        self.parts=[]

    def handle_starttag(self,tag,attrs):
        if tag in HIDDEN:
            if not self.hidden:
                self.flush()
            self.hidden.append(tag)
            return
        if self.hidden:
            return
        if tag in HEADINGS:
            self.flush()
            self.heading=tag
        elif tag in BLOCKS and self.heading is None:
            self.flush()

    def handle_endtag(self,tag):
        if self.hidden:
            if tag==self.hidden[-1]:
                self.hidden.pop()
            return
        if tag==self.heading:
            self.flush()
            self.heading=None
        elif tag in BLOCKS and self.heading is None:
            self.flush()

    def handle_data(self,data):
        if not self.hidden:
            self.parts.append(data)


def events(raw):
    parser=Blocks()
    parser.feed(raw.decode('utf-8-sig'))
    parser.close()
    parser.flush()
    return parser.events


def time_range(text):
    found=RANGE.fullmatch(text.strip())
    if found is None:
        return None
    h,m,am,eh,em,pm=found.groups()
    a,b=minutes(h,m,am),minutes(eh,em,pm)
    if b<a:
        b+=1440
    if not 0<b-a<=720:
        raise ValueError('Invalid publisher time interval')
    return a,b


def programme(day,bounds,title,zone):
    if not ps.short(title,300):
        raise ValueError('Invalid programme title')
    a,b=(local_utc(day,n,zone) for n in bounds)
    if a is None or b is None or a>=b:
        return None
    return {'title':title,'start_utc':a.isoformat(),'end_utc':b.isoformat(),'format':None}


def unique(rows):
    # Duplicate FM/online renderings may agree. Conflicting titles or
    # partially overlapping times remain distinct for the ambiguity gate.
    return list({(r['start_utc'],r['end_utc'],r['title']):r for r in rows if r is not None}.values())


def bolton(raw,now):
    zone=ZoneInfo('Europe/London')
    day=now.astimezone(zone).date()
    active=False
    seen=False
    pending=None
    rows=[]
    for kind,text in events(raw):
        if kind=='h1':
            found=DATE.fullmatch(text)
            if found is None:
                if active:
                    break
                continue
            weekday,num,_,month,year=found.groups()
            if (weekday.casefold()!=DAYS[day.weekday()].casefold() or int(num)!=day.day
                    or month.casefold()!=MONTHS[day.month-1].casefold()
                    or year is not None and int(year)!=day.year):
                raise ValueError('Bolton publisher day heading is not current')
            seen=active=True
            pending=None
            continue
        if not active:
            continue
        if text.casefold() in ('up next','on air','schedule','now playing'):
            break
        bounds=time_range(text)
        if bounds is not None:
            pending=bounds
        elif kind=='h5':
            if pending is not None:
                rows.append(programme(day,pending,text,zone))
            pending=None
        elif kind in HEADINGS:
            pending=None
        elif pending is not None:
            # Do not pair a distant title with an unrelated time.
            pending=None
    result=unique(rows)
    if not seen or not result:
        raise ValueError('No dated Bolton programme rows')
    return result


def erewash(raw,now):
    zone=ZoneInfo('Europe/London')
    day=now.astimezone(zone).date()
    active=False
    sections=[]
    weekly=[[] for _ in DAYS]
    title=None
    for kind,text in events(raw):
        if kind=='h2' and text.casefold()=='erewash sound schedule':
            if active:
                raise ValueError('Duplicate Erewash schedule heading')
            active=True
            continue
        if not active:
            continue
        if kind in ('h1','h2'):
            break
        if kind=='h3':
            if text in DAYS:
                sections.append(text)
                title=None
            elif sections:
                title=text
            continue
        bounds=time_range(text)
        if bounds is not None and title is not None and sections:
            weekly[DAYS.index(sections[-1])].append((bounds,title))
            title=None
        elif title is not None and kind!='h3':
            title=None
    if sections!=list(DAYS) or not all(weekly):
        raise ValueError('Incomplete or changed Erewash weekday schedule')
    rows=[]
    for offset in (-1,0,1):
        date=day+timedelta(days=offset)
        rows.extend(programme(date,bounds,title,zone)
                    for bounds,title in weekly[date.weekday()])
    return unique(rows)


def local_day_end(now):
    zone=ZoneInfo('Europe/London')
    day=now.astimezone(zone).date()
    return local_utc(day+timedelta(days=1),0,zone)


# Brum's schedule may be filled by a client-side script. Accept only a
# complete static week, never the separate "on air" widget or a partial day.
BRUM_DAYS=('Mon','Tue','Wed','Thu','Fri','Sat','Sun')
CLOCK24=re.compile(r'(\d{2}):(\d{2})\s*[-–—]\s*(\d{2}):(\d{2})')


def range24(text):
    match=CLOCK24.fullmatch(text)
    if match is None:
        return None
    h,m,eh,em=map(int,match.groups())
    if not (0<=h<24 and 0<=m<60 and 0<=eh<=24 and 0<=em<60
            and (eh!=24 or em==0)):
        raise ValueError('Invalid 24-hour publisher interval')
    a,b=h*60+m,eh*60+em
    if b==0:
        b=1440
    if not a<b<=1440:
        raise ValueError('Brum interval must stay within the labelled day')
    return a,b


def brum(raw,now):
    zone=ZoneInfo('Europe/London')
    day=now.astimezone(zone).date()
    items=events(raw)
    headings=[i for i,(kind,text) in enumerate(items)
              if kind=='h1' and text.casefold().rstrip('> ').strip()=='this week on brum radio']
    if len(headings)!=1:
        raise ValueError('No unique Brum weekly schedule heading')
    active=items[headings[0]+1:]
    stops=[i for i,(_,text) in enumerate(active) if text.casefold()=='all times are uk time']
    if len(stops)!=1:
        raise ValueError('Brum schedule timezone marker missing or ambiguous')
    active=active[:stops[0]]
    tabs=[(i,text) for i,(kind,text) in enumerate(active) if kind=='h2' and text in BRUM_DAYS]
    if [t for _,t in tabs]!=list(BRUM_DAYS):
        raise ValueError('Incomplete Brum weekday tabs')
    # The published rendering lists all tabs followed by day-by-day rows.
    # Do not assign a date if there are schedule rows between tab labels.
    if any(range24(text) is not None for _,text in active[:tabs[-1][0]+1]):
        raise ValueError('Unexpected Brum schedule layout')
    rows=[]
    cursor=0
    index=0
    pending=None
    for kind,text in active[tabs[-1][0]+1:]:
        bounds=range24(text)
        if pending is None:
            if bounds is None:
                raise ValueError('Unexpected Brum programme row')
            if index>=7 or bounds[0]!=cursor:
                raise ValueError('Brum timetable is incomplete or overlapping')
            pending=bounds
            continue
        if bounds is not None or kind not in ('text','h4') or not ps.short(text,300):
            raise ValueError('Missing Brum programme title')
        rows.append((index,pending,text))
        cursor=pending[1]
        pending=None
        if cursor==1440:
            index+=1
            cursor=0
    if pending is not None or index!=7 or cursor:
        raise ValueError('Incomplete Brum weekly schedule')
    result=[]
    for offset in (-1,0,1):
        date=day+timedelta(days=offset)
        result.extend(programme(date,bounds,title,zone)
                      for weekday,bounds,title in rows if weekday==date.weekday())
    return unique(result)
