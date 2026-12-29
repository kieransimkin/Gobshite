"""Conservative adapter for shmuFM's published recurring weekly timetable.

This adapter does not infer a dated broadcast schedule. The weekly template
is a lead only, and no programme format or speaker identity is inferred.
"""
from datetime import datetime, time, timedelta, timezone
from html.parser import HTMLParser
import re
from zoneinfo import ZoneInfo

from . import synthesis_programme_schedule as ps

DAYS=('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday')
HEADER=('Time',*DAYS)
RANGE=re.compile(r'^\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*[-–—]\s*'
                 r'(\d{1,2})(?::(\d{2}))?\s*(am|pm)\s*(.+)$',re.I)


class TableParser(HTMLParser):
    """Keep only table-cell text and linked labels; never execute scripts."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth=0
        self.tables=[]
        self.rows=[]
        self.row=None
        self.cell=None
        self.anchor=None
        self.hidden=0

    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):
            self.hidden+=1
        if self.hidden:
            return
        if tag=='table':
            self.depth+=1
            if self.depth==1:
                self.rows=[]
        if self.depth!=1:
            return
        if tag=='tr':
            self.row=[]
        elif tag in ('td','th') and self.row is not None:
            self.cell={'text':[],'links':[]}
        elif tag=='a' and self.cell is not None:
            self.anchor=[]
        elif tag=='br' and self.cell is not None:
            self.handle_data(' ')

    def handle_data(self,data):
        if self.hidden or self.depth!=1 or self.cell is None:
            return
        self.cell['text'].append(data)
        if self.anchor is not None:
            self.anchor.append(data)

    def handle_endtag(self,tag):
        if tag in ('script','style'):
            self.hidden=max(0,self.hidden-1)
            return
        if self.hidden:
            return
        if self.depth==1:
            if tag=='a' and self.anchor is not None:
                self.cell['links'].append(' '.join(''.join(self.anchor).split()))
                self.anchor=None
            elif tag in ('td','th') and self.cell is not None:
                self.row.append(self.cell)
                self.cell=None
                self.anchor=None
            elif tag=='tr' and self.row is not None:
                self.rows.append(self.row)
                self.row=None
            elif tag=='table':
                self.tables.append(self.rows)
                self.row=self.cell=self.anchor=None
        if tag=='table' and self.depth:
            self.depth-=1


def minutes(hour,minute,meridiem):
    h,m=int(hour),int(minute or 0)
    if not 1<=h<=12 or not 0<=m<60:
        raise ValueError('Invalid timetable hour')
    return (h%12+(12 if meridiem.lower()=='pm' else 0))*60+m


def interval(label):
    match=RANGE.fullmatch(label)
    if match is None:
        return None
    h,m,meridiem,eh,em,end_meridiem,title=match.groups()
    end=minutes(eh,em,end_meridiem)
    if meridiem:
        start=minutes(h,m,meridiem)
        duration=(end-start)%1440
    else:
        # Conventional shorthand, e.g. 11am-1pm or 11-1pm. Choose the
        # closest preceding occurrence, never infer a whole-day duration.
        possibilities=[minutes(h,m,a) for a in ('am','pm')]
        duration,start=min(((end-x)%1440,x) for x in possibilities)
    title=title.strip()
    if not 0<duration<=12*60 or not ps.short(title,300):
        return None
    return start,start+duration,title


def local_utc(day,offset,zone):
    wall=datetime.combine(day,time())+timedelta(minutes=offset)
    # Reject nonexistent or ambiguous clock times on DST transition days.
    candidates={wall.replace(tzinfo=zone,fold=fold).astimezone(timezone.utc)
                for fold in (0,1)}
    candidates={v for v in candidates if v.astimezone(zone).replace(tzinfo=None)==wall}
    return next(iter(candidates)) if len(candidates)==1 else None


def rows(raw,now):
    parser=TableParser()
    parser.feed(raw.decode('utf-8-sig'))
    parser.close()
    matches=[]
    for table in parser.tables:
        if len(table)<2:
            continue
        headings=tuple(' '.join(''.join(c['text']).split()) for c in table[0])
        if headings==HEADER:
            matches.append(table[1:])
    if len(matches)!=1:
        raise ValueError('No unique shmuFM weekly timetable')
    weekly=[[] for _ in DAYS]
    for row in matches[0]:
        if len(row)!=8:
            raise ValueError('Unexpected shmuFM timetable column layout')
        for day,cell in enumerate(row[1:]):
            for label in cell['links']:
                item=interval(label)
                if item is not None:
                    weekly[day].append(item)
    if not any(weekly):
        raise ValueError('No explicit programme intervals in weekly timetable')
    zone=ZoneInfo('Europe/London')
    day=now.astimezone(zone).date()
    result=[]
    for delta in (-1,0,1):
        date=day+timedelta(days=delta)
        for start,end,title in weekly[date.weekday()]:
            a,b=local_utc(date,start,zone),local_utc(date,end,zone)
            if a is not None and b is not None and a<b:
                result.append({'title':title,'start_utc':a.isoformat(),
                               'end_utc':b.isoformat(),'format':None})
    return result
