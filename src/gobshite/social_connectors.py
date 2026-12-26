"""Bounded publication-metadata adapters for fixed official API hosts.

Never persist response bodies, credentials, replies, reposts or quoted content.
No implicit credentials, redirects, scraping, or training-rights inference.
"""
from __future__ import annotations

import http.client
import json
import os
import re
from urllib.parse import urlencode

MAX_RESPONSE = 512 * 1024
DID = re.compile(r'did:plc:[a-z2-7]{24}')
RKEY = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}')
X_ID = re.compile(r'[0-9]{1,19}')


def get_json(host, path, token=None, *, body=None):
    if host not in ('public.api.bsky.app', 'api.x.com', 'graph.facebook.com', 'graph.threads.com', 'open.tiktokapis.com'):
        raise ValueError('Unknown platform API host')
    headers = {'Accept':'application/json', 'User-Agent':'Gobshite-public-publications/0.1'}
    if token:
        headers['Authorization'] = 'Bearer '+token
    conn = http.client.HTTPSConnection(host, timeout=8)
    try:
        if body is not None:
            if host!='open.tiktokapis.com' or not path.startswith('/v2/video/list/?'):
                raise ValueError('Only TikTok read-only video list supports POST')
            headers['Content-Type']='application/json'
        conn.request('POST' if body is not None else 'GET', path, body=json.dumps(body) if body is not None else None, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError('Platform API HTTP '+str(response.status))
        raw = response.read(MAX_RESPONSE+1)
        if len(raw)>MAX_RESPONSE:
            raise ValueError('Oversized platform response')
        obj = json.loads(raw)
        if not isinstance(obj,dict):
            raise ValueError('Invalid platform response')
        return obj
    finally:
        conn.close()


def bluesky_items(did, *, get=get_json):
    if not DID.fullmatch(did):
        raise ValueError('Verified stable did:plc identity required')
    path = '/xrpc/app.bsky.feed.getAuthorFeed?'+urlencode({'actor':did,'filter':'posts_no_replies','limit':25})
    data = get('public.api.bsky.app', path)
    feed=data.get('feed')
    if not isinstance(feed,list) or len(feed)>25:
        raise ValueError('Invalid author feed')
    rows=[]
    for item in feed:
        if not isinstance(item,dict):
            raise ValueError('Invalid feed entry')
        # A reason can denote a repost or a pinned entry. Conservatively skip.
        if 'reason' in item or 'reply' in item:
            continue
        post=item['post']; record=post['record']
        if post['author']['did']!=did:
            continue
        if record.get('$type')!='app.bsky.feed.post' or 'reply' in record:
            continue
        embed=record.get('embed',{})
        if not isinstance(embed,dict) or embed.get('$type','').startswith('app.bsky.embed.record'):
            continue
        # Do not retain posts flagged by the provider as blocked or negated access.
        if any(x.get('val') in ('!hide','!no-unauthenticated') and not x.get('neg',False) for x in post.get('labels',[])):
            continue
        prefix='at://'+did+'/app.bsky.feed.post/'
        uri=post['uri']
        if not uri.startswith(prefix) or not RKEY.fullmatch(uri.removeprefix(prefix)):
            raise ValueError('Author record identity mismatch')
        rkey=uri.removeprefix(prefix)
        rows.append({'id':rkey,'url':'https://bsky.app/profile/'+did+'/post/'+rkey,
                     'published':record['createdAt'],'public':True})
    return rows


def x_items(account, *, get=get_json):
    if not X_ID.fullmatch(account):
        raise ValueError('Verified numeric X account ID required')
    # App-only token, provisioned by host operator, not received via REST.
    if os.environ.get('GOBSHITE_X_ALLOW_BILLED_DISCOVERY')!='1':
        raise PermissionError('X paid discovery not enabled by host')
    token=os.environ.get('GOBSHITE_X_BEARER_TOKEN','')
    if not token or not token.isascii() or any(c.isspace() for c in token):
        raise PermissionError('X app bearer token unavailable')
    def lookup():
        user=get('api.x.com','/2/users/'+account+'?user.fields=protected,withheld',token)
        if user.get('errors') or user.get('data',{}).get('id')!=account or user['data'].get('protected') is not False or user['data'].get('withheld'):
            raise PermissionError('Public account identity not confirmed')
    lookup()
    query=urlencode({'max_results':10,'exclude':'retweets,replies','post.fields':'created_at,withheld,community_id,scopes','expansions':'author_id,referenced_posts'})
    data=get('api.x.com','/2/users/'+account+'/tweets?'+query,token)
    if data.get('errors') or not isinstance(data.get('data',[]),list) or len(data.get('data',[]))>10:
        raise ValueError('Invalid X timeline')
    rows=[]
    for post in data.get('data',[]):
        if post.get('author_id')!=account or not X_ID.fullmatch(post.get('id','')):
            raise ValueError('X timeline identity mismatch')
        if post.get('referenced_tweets') or post.get('referenced_posts') or post.get('withheld') or post.get('community_id') or post.get('scopes'):
            continue
        rows.append({'id':post['id'],'url':'https://x.com/i/web/status/'+post['id'],
                     'published':post['created_at'],'public':True})
    # Fail closed if account privacy changed while we were reading the timeline.
    lookup()
    return rows
