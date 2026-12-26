"""Radio Browser discovery only. Directory metadata never establishes rights or accent."""
from __future__ import annotations

import ipaddress
import json
import re
import socket
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from .geezer_media import PinnedHTTPS
from .radio_capture import stations, stream_url

SERVERS = ('de1.api.radio-browser.info','de2.api.radio-browser.info')
MAX_RESPONSE = 4 * 1024 * 1024
API_REFERENCE = 'https://docs.radio-browser.info/'


def fetch(params):
    query = urlencode(params)
    last = None
    for host in SERVERS:
        conn = None
        try:
            ips = sorted({x[4][0] for x in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)})
            if not ips or any(not ipaddress.ip_address(x).is_global or ipaddress.ip_address(x).is_multicast for x in ips):
                raise PermissionError('Directory API must resolve to public unicast')
            conn = PinnedHTTPS(host,ips[0])
            conn.request('GET','/json/stations/search?'+query,headers={
                'User-Agent':'Gobshite/0.1 (regional-radio-research; https://github.com/kieransimkin/Gobshite)',
                'Accept':'application/json','Accept-Encoding':'identity'})
            with conn.getresponse() as response:
                if response.status != 200 or response.getheader('Content-Encoding','identity').lower() != 'identity':
                    raise RuntimeError('Directory API unavailable')
                data = response.read(MAX_RESPONSE+1)
            if len(data)>MAX_RESPONSE:
                raise ValueError('Directory response exceeds limit')
            result=json.loads(data)
            if not isinstance(result,list) or len(result)>params['limit']:
                raise ValueError('Invalid directory response')
            return result
        except (OSError,RuntimeError,ValueError) as exc:
            last=exc
        finally:
            if conn is not None:
                conn.close()
    raise RuntimeError('Radio Browser directory unavailable') from last


def safe_url(value):
    if not isinstance(value,str) or len(value)>2000 or any(c.isspace() or ord(c)<32 for c in value):
        return None
    try:
        u=urlsplit(value)
        if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None or u.query or u.fragment:
            return None
        _=u.port
        return value
    except ValueError:
        return None


def normalized(value):
    return re.sub(r'[^a-z0-9]','',value.casefold())


def catalogue_name(source):
    return re.sub(r'\s+(?:video\s+)?archive, tag=None, country='GB', dialect=None, limit=100, confirmed_studios=False, requester=fetch):
    if country not in ('GB','IE') or type(limit) is not int or not 1<=limit<=500:
        raise ValueError('Choose GB or IE and a limit of 1–500')
    for term in (name,tag):
        if term is not None and (not isinstance(term,str) or not 1<=len(term.strip())<=100):
            raise ValueError('Invalid search term')
    sources=stations(dialect,confirmed_studios=confirmed_studios)
    # Search reviewed catalogue names when targeting a dialect, not arbitrary
    # inferred geography from a station name or the stream server's IP.
    if (dialect is not None or confirmed_studios) and not name:
        queries=[{'name':catalogue_name(r)} for r in sources[:12]]
        if not queries:
            return {'stations':[],'queries':0,'truncated':False,'directory':API_REFERENCE}
    else:
        queries=[{'name':name} if name else {}]
    candidates={}
    examined=0
    for q in queries:
        params={'countrycode':country,'hidebroken':'true','order':'votes','reverse':'true','limit':limit,**q}
        if tag: params['tag']=tag
        elif not q: params['tag']='community'
        for row in requester(params):
            examined+=1
            if not isinstance(row,dict) or row.get('countrycode')!=country or row.get('lastcheckok')!=1:
                continue
            try:
                ident=str(UUID(row['stationuuid']))
            except (ValueError,TypeError,KeyError,AttributeError):
                continue
            title=row.get('name')
            if not isinstance(title,str) or not title.strip() or len(title)>300:
                continue
            homepage=safe_url(row.get('homepage'))
            resolved=safe_url(row.get('url_resolved'))
            if not resolved:
                continue
            direct=False
            try:
                stream_url(resolved)
                direct=row.get('hls')==0 and str(row.get('codec','')).upper() in ('MP3','AAC','AAC+','OGG','VORBIS','OPUS')
            except ValueError:
                pass
            matches=[s for s in sources if normalized(catalogue_name(s))==normalized(title)]
            if confirmed_studios and not matches:
                continue
            tags=[x.strip().lower() for x in str(row.get('tags','')).split(',') if x.strip()][:30]
            candidates[ident]={'station_uuid':ident,'name':title.strip(),'countrycode':country,
                'homepage':homepage,'resolved_stream':resolved,'codec':str(row.get('codec',''))[:30],
                'hls':row.get('hls')==1,'directory_tags':tags,
                'directory_lastcheckok':True,'direct_capture_candidate':direct,
                'catalogue_matches':[s['id'] for s in matches],
                'candidate_dialects':sorted({d for s in matches for d in s['candidate_dialects']}),
                'studio_evidence':[{'source_id':s['id'],**s['local_studio']} for s in matches if s['local_studio']],
                'local_production':'programme-review-required' if any(s['local_studio'] for s in matches) else 'unverified','recording_permission':'unverified',
                'accent_confirmed':False,'training_eligible':False}
    rows=sorted(candidates.values(),key=lambda r:(not bool(r['catalogue_matches']),
               not r['direct_capture_candidate'],r['name'].casefold(),r['station_uuid']))
    return {'directory':API_REFERENCE,'queries':len(queries),'examined':examined,
            'stations':rows[:limit],'truncated':len(rows)>limit or len(sources)>12 and (dialect is not None or confirmed_studios) and not name,
            'note':'Directory health, tags and name matches are discovery leads only. Verify independent local production, programme and recording permission before capture.'}
, '', source['name'], flags=re.I)


def discover(*, name=None, tag=None, country='GB', dialect=None, limit=100, requester=fetch):
    if country not in ('GB','IE') or type(limit) is not int or not 1<=limit<=500:
        raise ValueError('Choose GB or IE and a limit of 1–500')
    for term in (name,tag):
        if term is not None and (not isinstance(term,str) or not 1<=len(term.strip())<=100):
            raise ValueError('Invalid search term')
    sources=stations(dialect)
    # Search reviewed catalogue names when targeting a dialect, not arbitrary
    # inferred geography from a station name or the stream server's IP.
    if dialect is not None and not name:
        queries=[{'name':r['name']} for r in sources[:12]]
        if not queries:
            return {'stations':[],'queries':0,'truncated':False,'directory':API_REFERENCE}
    else:
        queries=[{'name':name} if name else {}]
    candidates={}
    examined=0
    for q in queries:
        params={'countrycode':country,'hidebroken':'true','order':'votes','reverse':'true','limit':limit,**q}
        if tag: params['tag']=tag
        elif not q: params['tag']='community'
        for row in requester(params):
            examined+=1
            if not isinstance(row,dict) or row.get('countrycode')!=country or row.get('lastcheckok')!=1:
                continue
            try:
                ident=str(UUID(row['stationuuid']))
            except (ValueError,TypeError,KeyError,AttributeError):
                continue
            title=row.get('name')
            if not isinstance(title,str) or not title.strip() or len(title)>300:
                continue
            homepage=safe_url(row.get('homepage'))
            resolved=safe_url(row.get('url_resolved'))
            if not resolved:
                continue
            direct=False
            try:
                stream_url(resolved)
                direct=row.get('hls')==0 and str(row.get('codec','')).upper() in ('MP3','AAC','AAC+','OGG','VORBIS','OPUS')
            except ValueError:
                pass
            matches=[s for s in sources if normalized(s['name'])==normalized(title)]
            tags=[x.strip().lower() for x in str(row.get('tags','')).split(',') if x.strip()][:30]
            candidates[ident]={'station_uuid':ident,'name':title.strip(),'countrycode':country,
                'homepage':homepage,'resolved_stream':resolved,'codec':str(row.get('codec',''))[:30],
                'hls':row.get('hls')==1,'directory_tags':tags,
                'directory_lastcheckok':True,'direct_capture_candidate':direct,
                'catalogue_matches':[s['id'] for s in matches],
                'candidate_dialects':sorted({d for s in matches for d in s['candidate_dialects']}),
                'local_production':'unverified','recording_permission':'unverified',
                'accent_confirmed':False,'training_eligible':False}
    rows=sorted(candidates.values(),key=lambda r:(not bool(r['catalogue_matches']),
               not r['direct_capture_candidate'],r['name'].casefold(),r['station_uuid']))
    return {'directory':API_REFERENCE,'queries':len(queries),'examined':examined,
            'stations':rows[:limit],'truncated':len(rows)>limit or len(sources)>12 and dialect is not None and not name,
            'note':'Directory health, tags and name matches are discovery leads only. Verify independent local production, programme and recording permission before capture.'}
