"""Permission-scoped publication metadata adapters. No media or post-body retention.

Host operator configures credentials and confirms that API use is authorised.
A missing permission, identity or public-visibility signal fails closed.
"""
from datetime import datetime, timezone
import hashlib
import os
import re
from urllib.parse import urlencode, urlsplit

from .social_connectors import get_json

NUMERIC = re.compile(r'[0-9]{1,24}')
HANDLE = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.]{0,29}')
OPEN_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}')
CODE = r'[A-Za-z0-9_-]{1,100}'
MODES = {'facebook-api':'facebook', 'instagram-api':'instagram',
         'threads-api':'threads', 'tiktok-api':'tiktok'}


def credential(platform, account=None):
    prefix='GOBSHITE_'+platform.upper()
    if os.environ.get(prefix+'_ALLOW_DISCOVERY')!='1':
        raise PermissionError('Platform discovery not authorised by host')
    # TikTok access tokens are creator/app scoped, never shared across watches.
    suffix='_'+hashlib.sha256(account.encode()).hexdigest().upper() if account else ''
    token=os.environ.get(prefix+'_ACCESS_TOKEN'+suffix,'')
    if not token or not token.isascii() or any(c.isspace() or ord(c)<33 for c in token):
        raise PermissionError('Host provisioned platform credential required')
    return token


def check_binding(mode, account, handle, profile):
    if mode not in MODES or not (OPEN_ID if mode=='tiktok-api' else NUMERIC).fullmatch(account):
        raise ValueError('Stable platform account ID required')
    path=urlsplit(profile).path.rstrip('/')
    if mode=='facebook-api':
        if handle is not None or path!='/'+account:
            raise ValueError('Use canonical numeric public Page URL')
    else:
        if not isinstance(handle,str) or not HANDLE.fullmatch(handle):
            raise ValueError('Exact verified account handle required')
        expected=('/' if mode=='instagram-api' else '/@')+handle
        if path.casefold()!=expected.casefold():
            raise ValueError('Profile handle mismatch')


def graph_version():
    v=os.environ.get('GOBSHITE_META_GRAPH_VERSION','v24.0')
    if not re.fullmatch(r'v[0-9]{1,2}\.0',v):
        raise ValueError('Invalid host Graph API version')
    return v


def entries(obj, field='data'):
    if obj.get('error') or obj.get('errors') or not isinstance(obj.get(field),list) or len(obj[field])>25:
        raise ValueError('Unexpected platform list')
    if any(not isinstance(x,dict) for x in obj[field]):
        raise ValueError('Invalid platform entry')
    return obj[field]


def public_link(value, hosts, path_pattern):
    if not isinstance(value,str) or any(c.isspace() or ord(c)<32 for c in value):
        raise ValueError('Invalid platform permalink')
    u=urlsplit(value)
    if u.scheme!='https' or u.netloc not in hosts or not re.fullmatch(path_pattern,u.path):
        raise ValueError('Unexpected platform permalink')
    return 'https://'+u.netloc+u.path  # drop share/tracking queries and fragments


def row(identifier, link, stamp):
    if not isinstance(identifier,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}',identifier):
        raise ValueError('Unexpected publication ID')
    return {'id':identifier,'url':link,'published':stamp,'public':True}


def facebook_items(account, handle=None, *, get=get_json):
    token=credential('facebook'); prefix='/'+graph_version()+'/'+account
    def lookup():
        p=get('graph.facebook.com',prefix+'?fields=id,is_published',token)
        if p.get('id')!=account or p.get('is_published') is not True:
            raise PermissionError('Published Page identity not confirmed')
    lookup()
    fields='id,from,permalink_url,created_time,is_published,privacy,status_type,parent_id'
    data=get('graph.facebook.com',prefix+'/published_posts?'+urlencode({'fields':fields,'limit':25}),token)
    result=[]
    for p in entries(data):
        if p.get('from',{}).get('id')!=account or p.get('is_published') is not True or p.get('privacy',{}).get('value')!='EVERYONE':
            continue
        if p.get('parent_id') or p.get('status_type') in (None,'shared_story'):
            continue
        ident=p['id']
        if not re.fullmatch(re.escape(account)+r'_[0-9]+',ident):
            raise ValueError('Page post identity mismatch')
        link=public_link(p['permalink_url'],{'www.facebook.com','facebook.com'},r'/[A-Za-z0-9_.-]+/posts/[A-Za-z0-9_-]+/?')
        result.append(row(ident,link,p['created_time']))
    lookup()
    return result


def instagram_items(account, handle, *, get=get_json):
    token=credential('instagram')
    owner=os.environ.get('GOBSHITE_INSTAGRAM_BUSINESS_ID','')
    if not NUMERIC.fullmatch(owner):
        raise PermissionError('Host linked Instagram professional account required')
    # Business Discovery is limited to supported public professional accounts.
    fields='business_discovery.username('+handle+'){id,username,media.limit(25){id,permalink,timestamp}}'
    p=get('graph.facebook.com','/'+graph_version()+'/'+owner+'?'+urlencode({'fields':fields}),token)
    profile=p.get('business_discovery',{})
    if profile.get('id')!=account or profile.get('username','').casefold()!=handle.casefold():
        raise PermissionError('Public professional account identity not confirmed')
    return [row(x['id'],public_link(x['permalink'],{'www.instagram.com','instagram.com'},r'/(?:p|reel|tv)/'+CODE+'/?'),x['timestamp'])
            for x in entries(profile.get('media',{}))]


def threads_items(account, handle, *, get=get_json):
    token=credential('threads')
    # Profile discovery requires approved threads_profile_discovery access.
    fields='id,owner,username,permalink,timestamp,is_quote_post,reposted_post'
    p=get('graph.threads.com','/v1.0/profile_posts?'+urlencode({'username':handle,'fields':fields,'limit':25}),token)
    result=[]
    for x in entries(p):
        if x.get('owner',{}).get('id')!=account or x.get('username','').casefold()!=handle.casefold():
            raise PermissionError('Stable public Threads author identity not confirmed')
        if x.get('is_quote_post') is not False or x.get('reposted_post'):
            continue
        link=public_link(x['permalink'],{'threads.net','www.threads.net','threads.com','www.threads.com'},r'/@'+re.escape(x['username'])+r'/post/'+CODE+'/?')
        result.append(row(x['id'],link,x['timestamp']))
    return result


def tiktok_items(account, handle, *, get=get_json):
    token=credential('tiktok',account)
    def lookup():
        p=get('open.tiktokapis.com','/v2/user/info/?fields=open_id,profile_deep_link',token)
        if p.get('error',{}).get('code')!='ok':
            raise PermissionError('TikTok creator authorisation unavailable')
        u=p.get('data',{}).get('user',{})
        if u.get('open_id')!=account:
            raise PermissionError('TikTok app-scoped identity mismatch')
        public_link(u.get('profile_deep_link'),{'www.tiktok.com','tiktok.com'},r'/@'+re.escape(handle)+'/?')
    lookup()
    p=get('open.tiktokapis.com','/v2/video/list/?fields=id,create_time,share_url,is_aigc',token,body={'max_count':20})
    if p.get('error',{}).get('code')!='ok':
        raise PermissionError('TikTok public video list unavailable')
    result=[]
    for x in entries(p.get('data',{}),'videos'):
        ident=x['id']
        if not NUMERIC.fullmatch(ident) or type(x.get('create_time')) is not int:
            raise ValueError('Invalid TikTok video metadata')
        if x.get('is_aigc') is not False:
            continue
        link=public_link(x['share_url'],{'www.tiktok.com','tiktok.com'},r'/@'+re.escape(handle)+r'/video/'+ident+'/?')
        result.append(row(ident,link,datetime.fromtimestamp(x['create_time'],timezone.utc).isoformat()))
    lookup()
    return result


FETCHERS={'facebook-api':facebook_items,'instagram-api':instagram_items,'threads-api':threads_items,'tiktok-api':tiktok_items}
