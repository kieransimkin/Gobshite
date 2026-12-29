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
