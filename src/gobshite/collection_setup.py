"""Explicit operator setup for public publisher discovery; no media or training."""
from __future__ import annotations

import json
import re
from pathlib import Path
from .regional_sources import catalogue
from .regional_pipeline import public_url
from .linux_service import private_text, write_atomic
from .client import APIError

SCHEMA = 'gobshite.regional-feeds.v1'
CHANNEL_URL = re.compile(r'https://www\.youtube\.com/channel/(UC[A-Za-z0-9_-]{22})/?')


def feed_candidates():
    result = {}
    for source in catalogue()['sources']:
        if source['status'] != 'research-lead' or source['evidence'] != 'publisher':
            continue
        for ref in source['references']:
            match = CHANNEL_URL.fullmatch(ref)
            if match:
                channel = match[1]
                result[source['id'] + '-' + channel.lower()] = {
                    'source_id': source['id'],
                    'url': 'https://www.youtube.com/feeds/videos.xml?channel_id=' + channel,
                    'profile_reference': ref,
                }
    return result


def inventory(path):
    try:
        raw = private_text(path)
    except FileNotFoundError:
        return {'schema': SCHEMA, 'feeds': {}}
    obj = json.loads(raw)
    if not isinstance(obj, dict) or obj.get('schema') != SCHEMA or not isinstance(obj.get('feeds'), dict):
        raise ValueError('Invalid approved feed inventory')
    return obj


def watch_rows(value):
    if isinstance(value, dict):
        value = value.get('watches', value.get('rows'))
    if not isinstance(value, list):
        raise ValueError('Unexpected watch response')
    return value


def setup_collection(client, config, *, apply=False, approve_candidates=False, enable_existing=False):
    path = config / 'regional-feeds.json'
    approved = inventory(path)
    candidates = feed_candidates()
    feeds = dict(approved['feeds'])
    actions = []
    if approve_candidates:
        for key, row in candidates.items():
            feeds.setdefault(key, {
                'source_id': row['source_id'], 'url': row['url'],
                'access_evidence': 'Operator approved public publication metadata discovery; catalogue reference: ' + row['profile_reference'],
            })
        if feeds != approved['feeds']:
            if not apply:
                raise ValueError('Candidate approval requires apply')
            write_atomic(path, json.dumps({'schema': SCHEMA, 'feeds': feeds}, indent=2) + '\n')
            actions.append({'status': 'inventory-updated', 'count': len(feeds)})
    prefix = '/intake/regional'
    existing = watch_rows(client.geezer_request('GET', prefix + '/watches'))
    existing_keys = {(w['source_id'], w.get('feed_key')): w for w in existing if not w.get('manifest_path')}
    sources = {s['id'] for s in catalogue()['sources']}
    for key, row in sorted(feeds.items()):
        if not isinstance(row, dict) or not {'source_id', 'url', 'access_evidence'} <= set(row) <= {'source_id', 'url', 'access_evidence', 'archive_metadata', 'metadata_provider'} or row['source_id'] not in sources or type(row.get('archive_metadata',False)) is not bool or row.get('metadata_provider','rss') not in ('rss','youtube-data-api') or row.get('metadata_provider')=='youtube-data-api' and row.get('archive_metadata',False):
            actions.append({'feed_key': key, 'status': 'invalid-inventory-entry'})
            continue
        if row.get('metadata_provider')=='youtube-data-api' and (not isinstance(row['url'],str) or not re.fullmatch(r'https://www\.youtube\.com/feeds/videos\.xml\?channel_id=UC[A-Za-z0-9_-]{22}',row['url'])):
            actions.append({'feed_key':key,'status':'invalid-inventory-entry'})
            continue
        prior = existing_keys.get((row['source_id'], key))
        if prior and prior['enabled']:
            status = 'already-enabled'
        elif prior and not enable_existing:
            status = 'previously-disabled'
        elif not apply:
            status = 'would-enable' if prior else 'would-register'
        else:
            try:
                watch = prior or client.geezer_request('POST', prefix + '/watches', data={
                    'source_id': row['source_id'], 'feed_key': key,
                    'access_evidence': row['access_evidence'],
                    'interval_seconds': 900, 'auto_ingest': False,
                })
                client.geezer_request('POST', prefix + '/watches/' + watch['id'] + '/enable', data={'enabled': True})
                status = 'enabled'
            except (APIError, OSError, ValueError) as exc:
                status = 'error:' + type(exc).__name__
        actions.append({'feed_key': key, 'source_id': row['source_id'], 'status': status})
    return {'inventory': str(path), 'approved_feeds': len(feeds),
            'unapproved_candidates': {k: v for k, v in candidates.items() if k not in feeds},
            'actions': actions, 'applied': apply}
