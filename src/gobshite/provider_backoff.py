"""Persistent, redacted provider cooldown shared by approved discovery routes."""
from datetime import timezone
from email.utils import parsedate_to_datetime
import re

CODES = {'http-429', 'http-503', 'youtube-api-quota-exhausted', 'youtube-api-local-budget', 'youtube-api-authentication'}


def retry_after(value, stamp):
    """Parse only standard HTTP delta-seconds or HTTP-date, never store raw header."""
    if not isinstance(value, str) or len(value) > 128:
        return None
    value = value.strip()
    if re.fullmatch(r'[0-9]{1,10}', value):
        return int(value)
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            return None
        return max(0, int(date.astimezone(timezone.utc).timestamp() - stamp + .999))
    except (ValueError, TypeError, OverflowError):
        return None


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS regional_provider_backoff (
        host TEXT PRIMARY KEY, failures INTEGER NOT NULL, last_error TEXT,
        last_failure REAL, retry_after_seconds INTEGER, next_due REAL NOT NULL,
        last_success REAL)''')


def blocked_until(db, host, stamp):
    row = db.execute('SELECT next_due FROM regional_provider_backoff WHERE host=?', (host,)).fetchone()
    return row[0] if row and row[0] > stamp else None


def fail(db, host, code, retry_seconds, stamp):
    if code not in CODES:
        return None
    row = db.execute('SELECT failures,next_due FROM regional_provider_backoff WHERE host=?', (host,)).fetchone()
    failures = min((row[0] if row else 0) + 1, 8)
    # One provider failure defers every watch on the same exact host. Never
    # shorten an existing cooldown or a valid server Retry-After deadline.
    delay = max(min(86400, 900 * 2 ** failures), retry_seconds or 0,
                21600 if code=='youtube-api-authentication' else 0)
    due = max(stamp + delay, row[1] if row else 0)
    db.execute('''INSERT INTO regional_provider_backoff VALUES(?,?,?,?,?,?,NULL)
        ON CONFLICT(host) DO UPDATE SET failures=excluded.failures,last_error=excluded.last_error,
        last_failure=excluded.last_failure,retry_after_seconds=excluded.retry_after_seconds,next_due=excluded.next_due''',
        (host, failures, code, stamp, retry_seconds, due))
    return due


def succeed(db, host, stamp):
    db.execute('UPDATE regional_provider_backoff SET failures=0,next_due=0,last_success=? WHERE host=?',
               (stamp, host))


def status(db):
    return [dict(r) for r in db.execute('SELECT * FROM regional_provider_backoff ORDER BY host')]
