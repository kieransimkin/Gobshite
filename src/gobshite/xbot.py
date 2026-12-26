"""User-invoked X answer bot. All inference goes through the local Gobshite REST daemon.

No credentials, live posts, or network access at import time. The operator owns
an account-specific journal and uses managed OAuth or a user-context token file.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone, timedelta
import hashlib
import http.client
import json
import os
from pathlib import Path
import random
import re
import sqlite3
import sys
import time
from urllib.parse import urlencode

from .client import APIError, DaemonClient
from .daemon import Lease
from .style import DIALECTS, ERAS, Style
from .validate import validate

ID = re.compile(r'[1-9][0-9]{0,18}')
HANDLE = re.compile(r'[A-Za-z0-9_]{1,15}')
MENTION = re.compile(r'(?<![\w@＠])[@＠]([A-Za-z0-9_]{1,15})(?![A-Za-z0-9_])')
# We do not republish active links or allow generated mentions. This is a
# deliberately conservative public-post policy, not a general X text parser.
LINK = re.compile(r'(?i)(?:https?://|www\.|\b(?:[a-z0-9-]+\.)+(?:com|org|net|io|uk|co|gov|edu|me|xyz|app|dev|info)\b)')
PROFILES = {
    'pub-banter': dict(register='street-pub', stupidity=80, vulgarity=65, absurdity=70, metaphor=85, rhyme=25, alliteration=55, invented_words=50, simplification=75),
    'absurdist': dict(register='general', stupidity=85, vulgarity=45, absurdity=95, metaphor=95, rhyme=30, alliteration=50, invented_words=80, simplification=65),
    'rhyming-rascal': dict(register='theatrical', stupidity=65, vulgarity=45, absurdity=70, metaphor=75, rhyme=90, alliteration=85, invented_words=60, simplification=55),
    'deadpan': dict(register='deadpan', stupidity=45, vulgarity=25, absurdity=75, metaphor=65, rhyme=10, alliteration=30, invented_words=25, simplification=55),
    'filthy-figurative': dict(register='street-pub', stupidity=85, vulgarity=90, absurdity=85, metaphor=95, rhyme=40, alliteration=70, invented_words=70, simplification=75),
    'polite-pillock': dict(register='aristocratic', stupidity=65, vulgarity=5, absurdity=85, metaphor=90, rhyme=25, alliteration=70, invented_words=60, simplification=45),
}
STOP_WORDS = {'stop', 'unsubscribe', 'opt out', 'opt-out'}
START_WORDS = {'start', 'subscribe', 'opt in', 'opt-in'}


def utc_now():
    return datetime.now(timezone.utc)


def utc_stamp(value):
    return value.isoformat(timespec='seconds').replace('+00:00', 'Z')


def numeric_id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError('Invalid X numeric ID')
    return value


def username(value):
    if not isinstance(value, str) or not HANDLE.fullmatch(value):
        raise ValueError('Invalid X username')
    return value


def random_style(rng=None, *, dialects=DIALECTS, eras=None, profiles=None):
    """Independent random regional target, era and named technique profile.

    Default favours contemporary speech; historical combinations are explicitly
    period-inspired creative fusions, not claims of historical attestation.
    """
    rng = rng or random.SystemRandom()
    eras = tuple(eras or ERAS)
    names = tuple(profiles or PROFILES)
    if not dialects or any(d not in DIALECTS for d in dialects) or any(e not in ERAS for e in eras) or any(p not in PROFILES for p in names):
        raise ValueError('Unknown or empty style pool')
    name = rng.choice(names)
    era = rng.choices(eras, weights=[len(eras) if e == 'contemporary' else 1 for e in eras], k=1)[0]
    style = Style(dialect=rng.choice(tuple(dialects)), era=era, authenticity='period-inspired',
                  dialect_strength=rng.randint(65, 95), phonetic_spelling=rng.randint(0, 15),
                  **PROFILES[name])
    return name, style


class XError(RuntimeError):
    def __init__(self, status, retry_after=0):
        self.status, self.retry_after = status, retry_after
        super().__init__(f'X API HTTP {status}')


class XAPI:
    """Fixed official API origin, no proxies, redirects or implicit retries."""
    def __init__(self, token_source, *, account_id, live=False, schema='post'):
        self.token_source = token_source
        self.account_id = numeric_id(account_id)
        self.live = live
        if schema not in ('post', 'tweet'):
            raise ValueError('Unknown X field schema')
        self.schema = schema

    def _request(self, method, path, data=None, *, idem=None, token=None):
        if method != 'GET' and (not self.live or method != 'POST' or path != '/2/tweets'):
            raise PermissionError('X writes are disabled')
        token = self.token_source() if token is None else token
        if not isinstance(token, str) or not token or any(c.isspace() for c in token):
            raise ValueError('Missing or invalid user-context access token')
        headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json', 'User-Agent': 'Gobshite-XBot/0.1'}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        if idem:
            headers['Idempotency-Key'] = idem
        conn = http.client.HTTPSConnection('api.x.com', timeout=20)
        try:
            conn.request(method, path, body=None if data is None else json.dumps(data, ensure_ascii=False).encode(), headers=headers)
            response = conn.getresponse()
            if response.status != (200 if method == 'GET' else 201):
                wait = 0
                for header, offset in (('Retry-After', 0), ('x-rate-limit-reset', time.time())):
                    value = response.getheader(header, '')
                    if value.isdecimal():
                        wait = max(wait, float(value) - offset)
                raise XError(response.status, max(0, wait))
            raw = response.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError('Oversized X response')
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError('Invalid X response')
            return value
        finally:
            conn.close()

    def me(self, *, token=None):
        data = self._request('GET', '/2/users/me?user.fields=protected', token=token)['data']
        if data.get('id') != self.account_id or data.get('protected') is not False:
            raise PermissionError('Token does not identify the configured public bot account')
        return username(data['username'])

    def mentions(self, *, since, start, page=None):
        query = {'max_results': 100}
        query.update({'since_id': since} if since else {'start_time': start})
        if page:
            query['pagination_token'] = page
        # Request text/entities for STOP/START preflight before any answer.
        query[self.schema + '.fields'] = 'entities,' + ('note_post' if self.schema == 'post' else 'note_tweet')
        return self._request('GET', f'/2/users/{self.account_id}/mentions?' + urlencode(query))

    def lookup(self, post_id):
        numeric_id(post_id)
        reference_field = 'referenced_posts' if self.schema == 'post' else 'referenced_tweets'
        note_field = 'note_post' if self.schema == 'post' else 'note_tweet'
        fields = ['entities', 'created_at', note_field, 'possibly_sensitive', 'withheld', 'scopes', 'community_id']
        # Current post schema documents author/reference/parent fields as
        # expansions. Legacy tweet schema also accepts them in tweet.fields.
        expansions = ['author_id', 'in_reply_to_user_id', reference_field, 'entities.mentions.username']
        if self.schema == 'tweet':
            fields.extend(('author_id', 'in_reply_to_user_id', reference_field))
        query = {self.schema + '.fields': ','.join(fields), 'expansions': ','.join(expansions),
                 'user.fields': 'protected,username,withheld'}
        try:
            obj = self._request('GET', f'/2/tweets/{post_id}?' + urlencode(query))
        except XError as exc:
            if exc.status == 404:
                return None
            raise
        post = obj.get('data')
        if not isinstance(post, dict) or post.get('id') != post_id:
            if post is None:
                return None
            raise ValueError('X post lookup identity mismatch')
        author = next((u for u in obj.get('includes', {}).get('users', []) if u.get('id') == post.get('author_id')), None)
        return post, author

    def reply(self, post_id, author_id, text, exclude):
        numeric_id(post_id); numeric_id(author_id)
        if not self.live:
            raise PermissionError('X writes are disabled')
        # Token files can rotate; recheck the identity immediately before write.
        token = self.token_source()
        self.me(token=token)
        reply = {'in_reply_to_tweet_id': post_id}
        others = sorted({numeric_id(i) for i in exclude} - {author_id, self.account_id})
        if others:
            reply['exclude_reply_user_ids'] = others
        value = self._request('POST', '/2/tweets', {'text': text, 'reply': reply}, idem=f'gobshite-{self.account_id}-{post_id}', token=token)
        return numeric_id(value['data']['id'])


def post_text(post):
    note = post.get('note_post') or post.get('note_tweet') or {}
    text = note.get('text', post.get('text'))
    if not isinstance(text, str):
        raise ValueError('X post has no text')
    # note_post is preferred to the truncated standard text; note entities
    # override only when present, not a guessed reconstruction of text.
    entities = note.get('entities', post.get('entities', {})) or {}
    return text, entities.get('mentions', [])


def references(post):
    return post.get('referenced_posts', post.get('referenced_tweets', [])) or []


def public_post(item):
    if item is None:
        return False
    post, author = item
    return (isinstance(author, dict) and author.get('id') == post.get('author_id')
            and author.get('protected') is False and not author.get('withheld')
            and not post.get('withheld') and not post.get('possibly_sensitive')
            and not post.get('community_id') and not post.get('scopes')
            and not any(r.get('type') in ('retweeted', 'reposted') for r in references(post)))


def strip_invocation(text, mentions, bot_id, bot_handle):
    """Require an actual mention entity plus the visible handle; no substring triggers."""
    matches = [m for m in mentions if str(m.get('username', '')).casefold() == bot_handle.casefold()
               and m.get('id') in (None, bot_id)]
    if not matches or not any(m.group(1).casefold() == bot_handle.casefold() for m in MENTION.finditer(text)):
        return None
    return MENTION.sub(lambda m: '' if m.group(1).casefold() == bot_handle.casefold() else m.group(0), text).strip()


def neutralise_mentions(text):
    # Prevent replies from pinging uninvolved people even when the model copies
    # the input verbatim. Retain handle names as ordinary text.
    return MENTION.sub(lambda m: m.group(1), text).strip()


def has_message(text):
    return bool(re.search(r'\w', MENTION.sub('', text), re.UNICODE))


def conservative_length(text):
    # X uses weighted Unicode lengths. For no-link output, 1 for ASCII and 2
    # for other codepoints is a safe upper bound (may reject otherwise valid posts).
    return sum(1 if ord(c) < 128 else 2 for c in text)


def valid_reply(source, candidates, style, author_handle):
    for candidate in candidates:
        text = candidate.get('output', '')
        if not isinstance(text, str):
            continue
        text = text.strip()
        if not candidate.get('validation', {}).get('passed') or not validate(source, text, style).passed:
            continue
        if not text or text.casefold() == source.strip().casefold() or '@' in text or '＠' in text or LINK.search(text):
            continue
        if any(ord(c) < 32 and c not in '\n\t' for c in text) or any(0x202a <= ord(c) <= 0x202e or 0x2066 <= ord(c) <= 0x2069 for c in text):
            continue
        result = '@' + username(author_handle) + ' ' + text
        if conservative_length(result) <= 280:
            return result
    return None


class Journal:
    """Single operator-owned state. A committed sending marker is never retried."""
    def __init__(self, path, account_id, *, live=False, recover=True):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.account_id = numeric_id(account_id)
        with closing(self.connect()) as db, db:
            db.executescript('''CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY, state TEXT NOT NULL DEFAULT 'pending',
                  author_id TEXT, parent_id TEXT, source_hash TEXT, profile TEXT, style TEXT, job_id TEXT,
                  reason TEXT, send_at TEXT, reply_id TEXT);
                CREATE TABLE IF NOT EXISTS optouts(author_id TEXT PRIMARY KEY);''')
            for key, value in [('account_id', account_id), ('mode', 'live' if live else 'preview')]:
                db.execute('INSERT OR IGNORE INTO meta VALUES (?,?)', (key, value))
                if db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()[0] != value:
                    raise ValueError('Journal account/mode mismatch; use separate state files')
            db.execute('INSERT OR IGNORE INTO meta VALUES (?,?)', ('start', utc_stamp(utc_now())))
            if recover:
                db.execute("UPDATE requests SET state='uncertain',reason='interrupted-send' WHERE state='sending'")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def meta(self, key):
        with closing(self.connect()) as db:
            row = db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
            return row[0] if row else None

    def record(self, ids, commands=()):
        ids = sorted({numeric_id(i) for i in ids}, key=int)
        with closing(self.connect()) as db, db:
            db.executemany('INSERT OR IGNORE INTO requests(id) VALUES (?)', [(i,) for i in ids])
            for command_id, author_id, stop in commands:
                if db.execute('SELECT state FROM requests WHERE id=?', (command_id,)).fetchone()[0] != 'pending':
                    continue
                if stop:
                    db.execute('INSERT OR IGNORE INTO optouts VALUES (?)', (author_id,))
                else:
                    db.execute('DELETE FROM optouts WHERE author_id=?', (author_id,))
                db.execute("UPDATE requests SET state='skipped',reason=?,author_id=? WHERE id=?",
                           ('opt-out' if stop else 'opt-in', author_id, command_id))
            if ids:
                old = db.execute("SELECT value FROM meta WHERE key='cursor'").fetchone()
                maximum = max([ids[-1], old[0]] if old else [ids[-1]], key=int)
                db.execute("INSERT OR REPLACE INTO meta VALUES ('cursor',?)", (maximum,))

    def pending(self, limit):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute("SELECT * FROM requests WHERE state='pending' ORDER BY length(id),id LIMIT ?", (limit,))]

    def update(self, post_id, **kwargs):
        allowed = {'state', 'author_id', 'parent_id', 'source_hash', 'profile', 'style', 'job_id', 'reason', 'send_at', 'reply_id'}
        if not kwargs or set(kwargs) - allowed:
            raise ValueError('Unknown journal field')
        with closing(self.connect()) as db, db:
            db.execute('UPDATE requests SET ' + ','.join(k + '=?' for k in kwargs) + ' WHERE id=?', (*kwargs.values(), post_id))

    def optout(self, user_id, enabled=True):
        numeric_id(user_id)
        with closing(self.connect()) as db, db:
            if enabled:
                db.execute('INSERT OR IGNORE INTO optouts VALUES (?)', (user_id,))
            else:
                db.execute('DELETE FROM optouts WHERE author_id=?', (user_id,))

    def opted_out(self, user_id):
        with closing(self.connect()) as db:
            return db.execute('SELECT 1 FROM optouts WHERE author_id=?', (user_id,)).fetchone() is not None

    def budget_available(self, author, daily_limit, cooldown):
        now = utc_now()
        with closing(self.connect()) as db:
            sent = db.execute('SELECT count(*) FROM requests WHERE send_at>=?', (utc_stamp(now.replace(hour=0, minute=0, second=0, microsecond=0)),)).fetchone()[0]
            recent = db.execute('SELECT 1 FROM requests WHERE author_id=? AND send_at>=?', (author, utc_stamp(now - timedelta(seconds=cooldown)))).fetchone()
        return sent < daily_limit and recent is None

    def status(self):
        with closing(self.connect()) as db:
            return {'mode': self.meta('mode'), 'cursor': self.meta('cursor'),
                    'counts': dict(db.execute('SELECT state,count(*) FROM requests GROUP BY state').fetchall()),
                    'optouts': db.execute('SELECT count(*) FROM optouts').fetchone()[0],
                    'uncertain': [r[0] for r in db.execute("SELECT id FROM requests WHERE state='uncertain' ORDER BY id LIMIT 100")]}


class Bot:
    def __init__(self, x, daemon, journal, *, live=False, max_pages=5, max_requests=5, daily_limit=25,
                 cooldown=60, max_age_hours=24, style_picker=random_style):
        self.x, self.daemon, self.journal, self.live = x, daemon, journal, live
        self.max_pages, self.max_requests, self.daily_limit = max_pages, max_requests, daily_limit
        self.cooldown, self.max_age_hours, self.style_picker = cooldown, max_age_hours, style_picker

    def discover(self, handle):
        ids, page, seen, commands = [], None, set(), []
        for _ in range(self.max_pages):
            obj = self.x.mentions(since=self.journal.meta('cursor'), start=self.journal.meta('start'), page=page)
            if obj.get('errors'):
                raise RuntimeError('Incomplete mentions page; cursor retained')
            rows = obj.get('data', [])
            if not isinstance(rows, list) or len(rows) > 100:
                raise ValueError('Invalid mentions page')
            ids.extend(numeric_id(r['id']) for r in rows)
            for r in rows:
                if 'text' not in r and not r.get('note_post') and not r.get('note_tweet'):
                    continue
                text, mentions = post_text(r)
                content = strip_invocation(text, mentions, self.journal.account_id, handle)
                if content is not None and ' '.join(content.casefold().strip(' .!?').split()) in STOP_WORDS | START_WORDS:
                    commands.append(r['id'])
            page = obj.get('meta', {}).get('next_token')
            if not page:
                # Honor new opt-out commands before older generation jobs.
                # Resolve commands from fresh authoritative lookup, before
                # moving the cursor; a failed lookup is retried next poll.
                resolved_commands = []
                for command_id in sorted(set(commands), key=int):
                    item = self.x.lookup(command_id)
                    if public_post(item) and item[0].get('author_id') != self.journal.account_id:
                        text, mentions = post_text(item[0])
                        content = strip_invocation(text, mentions, self.journal.account_id, handle)
                        command = ' '.join(content.casefold().strip(' .!?').split()) if content is not None else ''
                        if command in STOP_WORDS | START_WORDS:
                            resolved_commands.append((command_id, numeric_id(item[1]['id']), command in STOP_WORDS))
                self.journal.record(ids, resolved_commands)
                return len(set(ids))
            if not isinstance(page, str) or page in seen or len(page) > 4096:
                raise ValueError('Invalid mentions pagination token')
            seen.add(page)
        # Advancing to the newest ID on an incomplete scan would lose older
        # mentions. Fail closed; operator may raise the bounded page cap.
        raise RuntimeError('Mentions page cap reached; cursor retained')

    def skip(self, post_id, reason):
        self.journal.update(post_id, state='skipped', reason=reason)
        return {'id': post_id, 'status': 'skipped', 'reason': reason}

    def resolve(self, post_id, bot_handle):
        item = self.x.lookup(post_id)
        if not public_post(item):
            return None, 'unavailable-or-nonpublic'
        post, author = item
        author_id = numeric_id(author['id'])
        if author_id == self.journal.account_id:
            return None, 'self-post'
        text, mentions = post_text(post)
        content = strip_invocation(text, mentions, self.journal.account_id, bot_handle)
        if content is None:
            return None, 'not-an-explicit-mention'
        command = ' '.join(content.casefold().strip(' .!?').split())
        if command in STOP_WORDS | START_WORDS:
            self.journal.optout(author_id, command in STOP_WORDS)
            return None, 'opt-out' if command in STOP_WORDS else 'opt-in'
        if self.journal.opted_out(author_id):
            return None, 'opted-out'
        try:
            created = datetime.fromisoformat(post['created_at'].replace('Z', '+00:00'))
            if created < utc_now() - timedelta(hours=self.max_age_hours) or created < datetime.fromisoformat(self.journal.meta('start').replace('Z', '+00:00')):
                return None, 'stale-mention'
        except (ValueError, KeyError, TypeError):
            return None, 'missing-creation-time'
        parent_id = None
        exclude = {m.get('id') for m in mentions if isinstance(m.get('id'), str) and ID.fullmatch(m['id'])}
        if isinstance(post.get('in_reply_to_user_id'), str) and ID.fullmatch(post['in_reply_to_user_id']):
            exclude.add(post['in_reply_to_user_id'])
        if has_message(content):
            source = neutralise_mentions(content)
        else:
            parents = [r.get('id') for r in references(post) if r.get('type') == 'replied_to']
            if len(parents) != 1:
                return None, 'no-parent-post'
            parent_id = numeric_id(parents[0])
            parent = self.x.lookup(parent_id)
            if not public_post(parent):
                return None, 'parent-unavailable-or-nonpublic'
            if parent[0].get('author_id') == self.journal.account_id:
                return None, 'parent-is-bot-post'
            exclude.add(numeric_id(parent[1]['id']))
            source = neutralise_mentions(post_text(parent[0])[0])
        if not source or len(source) > 4000 or LINK.search(source) or '@' in source or '＠' in source:
            return None, 'unsupported-input'
        return {'source': source, 'author_id': author_id, 'author_handle': username(author['username']),
                'parent_id': parent_id, 'exclude': exclude}, None

    def process(self, row, bot_handle):
        post_id = row['id']
        resolved, reason = self.resolve(post_id, bot_handle)
        if resolved is None:
            return self.skip(post_id, reason)
        source, author = resolved['source'], resolved['author_id']
        fingerprint = hashlib.sha256(json.dumps([author, resolved['parent_id'], source], ensure_ascii=False).encode()).hexdigest()
        if row['source_hash'] and row['source_hash'] != fingerprint:
            return self.skip(post_id, 'source-edited')
        if self.live and not self.journal.budget_available(author, self.daily_limit, self.cooldown):
            # A rate/budget decision is final for this interaction, not a later unsolicited reply.
            return self.skip(post_id, 'local-budget-or-cooldown')
        if row['style']:
            profile, style = row['profile'], Style.from_dict(json.loads(row['style']))
        else:
            profile, style = self.style_picker()
            self.journal.update(post_id, author_id=author, parent_id=resolved['parent_id'], source_hash=fingerprint,
                                profile=profile, style=json.dumps(style.to_dict(), sort_keys=True))
        job_id = row['job_id']
        if not job_id:
            job = self.daemon.submit('rewrite', {'source': source, 'style': style.to_dict(), 'candidates': 3},
                                     idempotency_key=f'xbot:{self.journal.account_id}:{post_id}:{self.journal.meta("mode")}')
            job_id = job['id']
            self.journal.update(post_id, job_id=job_id)
        job = self.daemon.job(job_id)
        if job['status'] in ('queued', 'running'):
            return {'id': post_id, 'status': 'generating', 'profile': profile, 'dialect': style.dialect, 'era': style.era}
        if job['status'] != 'succeeded':
            return self.skip(post_id, 'generation-failed')
        result = self.daemon.result(job_id)['value']
        if result.get('source') != source or Style.from_dict(result.get('style', {})) != style:
            return self.skip(post_id, 'generation-mismatch')
        # Recheck the original post, parent and requester immediately before a
        # write; a deleted/edited/protected post cannot be reused from cache.
        current, reason = self.resolve(post_id, bot_handle)
        if current is None:
            return self.skip(post_id, reason)
        if any(current[k] != resolved[k] for k in ('source', 'author_id', 'parent_id')):
            return self.skip(post_id, 'source-edited')
        reply = valid_reply(source, result['candidates'], style, current['author_handle'])
        if reply is None:
            return self.skip(post_id, 'no-fitting-validated-rewrite')
        summary = {'id': post_id, 'profile': profile, 'dialect': style.dialect, 'era': style.era, 'source_post_id': current['parent_id'] or post_id}
        if not self.live:
            self.journal.update(post_id, state='preview')
            return {**summary, 'status': 'preview', 'reply': reply}
        if self.journal.opted_out(author):
            return self.skip(post_id, 'opted-out')
        # Store before crossing the external side-effect boundary. Unknown
        # response (including process death) cannot be retried automatically.
        self.journal.update(post_id, state='sending', send_at=utc_stamp(utc_now()))
        try:
            reply_id = self.x.reply(post_id, author, reply, current['exclude'])
        except Exception as exc:
            self.journal.update(post_id, state='uncertain', reason=type(exc).__name__)
            from .xoauth import OAuthRetry, ReauthenticationRequired
            if (isinstance(exc, XError) and exc.status in (401, 403, 429)) or isinstance(exc, (OAuthRetry, ReauthenticationRequired)):
                raise
            return {**summary, 'status': 'uncertain'}
        self.journal.update(post_id, state='sent', reply_id=reply_id)
        return {**summary, 'status': 'sent', 'reply_id': reply_id}

    def cycle(self):
        handle = self.x.me()
        discovered = self.discover(handle)
        results = []
        # Also preflight older pending items before ordinary replies, e.g.
        # an edited post or a command missing entities on the timeline.
        pending = self.journal.pending(self.max_requests)
        for row in pending:
            item = self.x.lookup(row['id'])
            if public_post(item) and item[0].get('author_id') != self.journal.account_id:
                text, mentions = post_text(item[0])
                content = strip_invocation(text, mentions, self.journal.account_id, handle)
                if content is not None and ' '.join(content.casefold().strip(' .!?').split()) in STOP_WORDS | START_WORDS:
                    _, reason = self.resolve(row['id'], handle)
                    results.append(self.skip(row['id'], reason))
                    continue
            results.append({'id': row['id'], 'status': 'pending'})
        to_process = {r['id'] for r in results if r['status'] == 'pending'}
        return {'discovered': discovered, 'results': [r for r in results if r['status'] != 'pending'] +
                [self.process(r, handle) for r in pending if r['id'] in to_process]}


def bounded_int(low, high):
    def parse(value):
        v = int(value)
        if not low <= v <= high:
            raise argparse.ArgumentTypeError(f'Expected {low}–{high}')
        return v
    return parse


def parser():
    p = argparse.ArgumentParser(prog='gobshite-xbot', description='User-invoked X answer bot using the Gobshite REST daemon')
    p.add_argument('--account-id', help='Numeric ID of the public bot account (required for run/status/opt-out)')
    p.add_argument('--state', type=Path, help='Private persistent journal; required for run/status/opt-out')
    p.add_argument('--oauth-file', type=Path, help='Managed OAuth file; default is the XDG Gobshite configuration directory')
    p.add_argument('--live', action='store_true', help='Enable external replies only after X approval')
    sub = p.add_subparsers(dest='command', required=True)
    run = sub.add_parser('run', help='Poll and process mentions; preview by default')
    run.add_argument('--once', action='store_true')
    run.add_argument('--allow-api-reads', action='store_true', help='Explicitly authorise potentially billable X reads')
    run.add_argument('--port', type=bounded_int(1, 65535), default=8765)
    run.add_argument('--interval', type=bounded_int(30, 3600), default=60)
    run.add_argument('--max-pages', type=bounded_int(1, 20), default=5)
    run.add_argument('--max-requests', type=bounded_int(1, 50), default=5)
    run.add_argument('--daily-limit', type=bounded_int(1, 100), default=25)
    run.add_argument('--cooldown', type=bounded_int(30, 86400), default=60)
    run.add_argument('--max-age-hours', type=bounded_int(1, 48), default=24)
    run.add_argument('--api-schema', choices=('post', 'tweet'), default='post')
    run.add_argument('--dialect', action='append', choices=DIALECTS)
    run.add_argument('--era', action='append', choices=tuple(ERAS))
    run.add_argument('--profile', action='append', choices=tuple(PROFILES))
    login = sub.add_parser('login', help='Authorize the dedicated X account using OAuth 2.0 PKCE')
    login.add_argument('--username', required=True, help='Expected bot username without @')
    login.add_argument('--redirect-uri', default='http://localhost:8080/callback', help='Exact loopback callback registered in the X developer console')
    login.add_argument('--public-client', action='store_true', help='Native/public app without a client secret')
    login.add_argument('--headless', action='store_true', help='Paste the returned callback URL into a hidden terminal prompt')
    login.add_argument('--configure-service', action='store_true', help='Update installed xbot.json with the verified account ID and read authorization')
    login.add_argument('--allow-api-reads', action='store_true', help='Authorize the potentially billable account identity check')
    sub.add_parser('auth-status', help='Show managed credential status without contacting X or displaying secrets')
    sub.add_parser('status')
    stop = sub.add_parser('opt-out', help='Honor an opt-out received through any channel')
    stop.add_argument('user_id')
    return p


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def main(argv=None):
    from . import xoauth
    from getpass import getpass
    args = parser().parse_args(argv)
    try:
        oauth_path = args.oauth_file or (Path(os.environ['GOBSHITE_XBOT_OAUTH_FILE']) if os.environ.get('GOBSHITE_XBOT_OAUTH_FILE') else xoauth.default_path())
        oauth_path = oauth_path.expanduser().absolute()
        if args.command == 'login':
            if not args.allow_api_reads:
                raise xoauth.OAuthError('Login checks account identity; explicitly authorize API reads with --allow-api-reads')
            if args.live:
                raise xoauth.OAuthError('Login does not enable live posting')
            xoauth.require_posix()
            if not sys.stdin.isatty():
                raise xoauth.OAuthError('Use an interactive terminal for hidden credential prompts')
            client_id = getpass('OAuth 2.0 Client ID (hidden): ').strip()
            client_secret = None if args.public_client else getpass('OAuth 2.0 Client Secret (hidden): ').strip()
            emit(xoauth.login(oauth_path, expected_username=args.username, account_id=args.account_id,
                              client_id=client_id, client_secret=client_secret, redirect_uri=args.redirect_uri,
                              headless=args.headless, configure_service=args.configure_service))
            return 0
        if args.command == 'auth-status':
            emit(xoauth.status(oauth_path, args.account_id))
            return 0
        numeric_id(args.account_id)
        if args.state is None:
            raise ValueError('A private journal is required')
        if args.command == 'run':
            if not args.allow_api_reads:
                raise PermissionError('X reads require --allow-api-reads')
            if args.live and not os.environ.get('GOBSHITE_XBOT_APPROVAL_REFERENCE', '').strip():
                raise PermissionError('Live AI replies require prior written X approval; set the documented approval reference')
        if args.command != 'run':
            # Read status or honor an operator opt-out without taking the
            # worker's lease or recovering a live in-flight send.
            if not args.state.is_file():
                raise FileNotFoundError('Start the journal first')
            journal = Journal(args.state, args.account_id, live=args.live, recover=False)
            if args.command == 'status':
                emit(journal.status()); return 0
            journal.optout(args.user_id); emit({'status': 'opted-out'}); return 0
        args.state.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with Lease(args.state.with_suffix(args.state.suffix + '.lock')):
            journal = Journal(args.state, args.account_id, live=args.live)
            token_path = os.environ.get('GOBSHITE_XBOT_ACCESS_TOKEN_FILE')
            explicit_oauth = args.oauth_file is not None or bool(os.environ.get('GOBSHITE_XBOT_OAUTH_FILE'))
            legacy = bool(token_path or os.environ.get('GOBSHITE_XBOT_ACCESS_TOKEN'))
            if explicit_oauth and legacy:
                raise xoauth.OAuthError('Choose either managed OAuth or legacy access token, not both')
            if explicit_oauth or (not legacy and (oauth_path.exists() or oauth_path.is_symlink())):
                token = xoauth.ManagedToken(oauth_path, args.account_id)
            else:
                def token():
                    return Path(token_path).read_text(encoding='utf-8').strip() if token_path else os.environ.get('GOBSHITE_XBOT_ACCESS_TOKEN', '')
            x = XAPI(token, account_id=args.account_id, live=args.live, schema=args.api_schema)
            daemon = DaemonClient(port=args.port)
            pick = lambda: random_style(dialects=args.dialect or DIALECTS, eras=args.era, profiles=args.profile)
            bot = Bot(x, daemon, journal, live=args.live, max_pages=args.max_pages, max_requests=args.max_requests,
                      daily_limit=args.daily_limit, cooldown=args.cooldown, max_age_hours=args.max_age_hours, style_picker=pick)
            while True:
                delay = args.interval
                try:
                    emit(bot.cycle())
                except XError as exc:
                    emit({'status': 'x-api-error', 'http_status': exc.status})
                    if exc.status in (401, 403) or args.once:
                        return 1
                    delay = max(delay, exc.retry_after + 1)
                except xoauth.ReauthenticationRequired:
                    emit({'status': 'reauthentication-required', 'action': 'gobshite-xbot login'})
                    return 1
                except xoauth.OAuthRetry as exc:
                    emit({'status': 'oauth-rate-limited'})
                    if args.once:
                        return 1
                    delay = max(delay, exc.delay)
                except (OSError, APIError, RuntimeError, ValueError) as exc:
                    emit({'status': 'poll-failed', 'error': type(exc).__name__})
                    if args.once:
                        return 1
                if args.once:
                    return 0
                time.sleep(delay)
    except KeyboardInterrupt:
        return 0
    except xoauth.OAuthError as exc:
        print(f'gobshite-xbot: {exc}', file=sys.stderr)  # OAuth errors contain only fixed diagnostic messages.
        return 1
    except (OSError, RuntimeError, ValueError, PermissionError) as exc:
        # Never print the token, HTTP response or model input on errors.
        print(f'gobshite-xbot: {type(exc).__name__}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
