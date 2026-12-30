"""Resolve explicitly chosen official OSF file IDs into acquisition pins.

Metadata only: no audio, transcripts, demographic records or credentials.
The resulting acquisition selection still requires explicit operator review.
"""
import argparse
from collections import Counter
from http.client import HTTPException
import json
from pathlib import Path
import shutil
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from . import synthesis_saa_osf as osf
from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

REQUEST = 'gobshite.saa-osf-metadata-request.v1'
REPORT = 'gobshite.saa-osf-metadata-report.v1'
MAX_RECORDINGS = 32
MAX_RESPONSE = 256 * 1024
DEADLINE = 120


def target(spec, formats):
    if (not isinstance(spec, dict) or set(spec) != {'format', 'file_id', 'name'}
            or spec['format'] not in formats
            or not isinstance(spec['file_id'], str) or not osf.FILE_ID.fullmatch(spec['file_id'])
            or not isinstance(spec['name'], str) or not 1 <= len(spec['name']) <= 200
            or any(c in spec['name'] for c in ('/', chr(92), chr(0)))
            or not spec['name'].lower().endswith('.'+spec['format'])):
        raise ValueError('Require explicit OSF storage ID and expected filename')
    return spec


def validate(doc, pin):
    if (not isinstance(doc, dict) or set(doc) != {'schema', 'rights_acknowledgement', 'items'}
            or doc['schema'] != REQUEST or q.digest(doc) != q.sha(pin)):
        raise ValueError('Require pinned metadata request')
    q.attested(doc['rights_acknowledgement'])
    rows = doc['items']
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_RECORDINGS:
        raise ValueError('Require 1–32 explicitly selected recordings')
    ids, files = set(), set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {'id', 'source_group_sha256', 'audio', 'transcription'}
                or not isinstance(row['id'], str) or not saa.IDENT.fullmatch(row['id'])
                or row['id'] in ids):
            raise ValueError('Invalid or repeated recording identifier')
        ids.add(row['id'])
        q.sha(row['source_group_sha256'])
        for key, formats in (('audio', ('flac', 'mp3')), ('transcription', ('txt',))):
            if key == 'transcription' and row[key] is None:
                continue
            spec = target(row[key], formats)
            if spec['file_id'] in files:
                raise ValueError('Repeated storage file ID')
            files.add(spec['file_id'])
    return rows


def metadata_url(spec):
    target(spec, tuple(osf.PROJECTS))
    return 'https://api.osf.io/v2/files/' + spec['file_id'] + '/'


def fetch(spec, *, opener=None, deadline=None):
    return _fetch_json(metadata_url(spec), opener=opener, deadline=deadline)


def _fetch_json(location, *, opener=None, deadline=None):
    # Internal transport shared by validated file-detail and listing URLs.
    opener = opener or build_opener(osf.NoRedirect())
    deadline = time.monotonic() + osf.TIMEOUT if deadline is None else deadline
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise osf.Rejected('metadata-deadline')
    req = Request(location, headers={'User-Agent': 'Gobshite-reference-research/1',
                                     'Accept': 'application/vnd.api+json',
                                     'Accept-Encoding': 'identity'}, method='GET')
    try:
        with opener.open(req, timeout=min(osf.TIMEOUT, remaining)) as response:
            if (response.status != 200 or response.geturl() != location
                    or response.headers.get('Content-Encoding', 'identity').lower() != 'identity'
                    or response.headers.get('Content-Type', '').split(';')[0].strip().lower()
                    not in ('application/json', 'application/vnd.api+json')):
                raise osf.Rejected('unexpected-metadata-response')
            raw = bytearray()
            while True:
                if time.monotonic() >= deadline:
                    raise osf.Rejected('metadata-deadline')
                chunk = response.read1(min(65536, MAX_RESPONSE + 1 - len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
                if len(raw) > MAX_RESPONSE:
                    raise osf.Rejected('metadata-byte-budget')
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError('Duplicate metadata key')
                result[key] = value
            return result
        return json.loads(raw, object_pairs_hook=unique)
    except HTTPError as exc:
        raise osf.Rejected('metadata-http-error') from exc
    except (URLError, TimeoutError, ConnectionError, HTTPException) as exc:
        raise osf.Rejected('metadata-network-error') from exc
    except (ValueError, UnicodeError) as exc:
        if isinstance(exc, osf.Rejected):
            raise
        raise osf.Rejected('invalid-metadata-json') from exc


def resolve(spec, doc):
    target(spec, tuple(osf.PROJECTS))
    project = osf.PROJECTS[spec['format']]
    ident = spec['file_id']
    expected_link = ('https://files.osf.io/v1/resources/' + project
                     + '/providers/osfstorage/' + ident)
    try:
        data = doc['data']
        attrs = data['attributes']
        if (data['type'] != 'files' or data['id'] != ident or attrs['kind'] != 'file'
                or attrs['provider'] != 'osfstorage' or attrs['path'] != '/' + ident
                or attrs['name'] != spec['name'] or data['links']['download'] != expected_link):
            raise ValueError('Unexpected file identity')
        result = {'format': spec['format'], 'project': project, 'file_id': ident,
                  'version': attrs['current_version'], 'size': attrs['size'],
                  'sha256': attrs['extra']['hashes']['sha256']}
        return osf.file_spec(result, (spec['format'],))
    except (KeyError, TypeError, ValueError) as exc:
        raise osf.Rejected('metadata-identity-or-pin-mismatch') from exc


def build(doc, destination, *, request_pin, lookup=fetch):
    rows = validate(doc, request_pin)
    destination = Path(destination)
    if (not destination.is_absolute() or destination.resolve() != destination
            or destination.exists() or destination.is_symlink() or not destination.parent.is_dir()):
        raise ValueError('Require new private metadata directory')
    selected, outcomes = [], []
    started = time.monotonic()
    deadline = started + DEADLINE
    for i, row in enumerate(rows, 1):
        outcome = {'id': row['id']}
        outcomes.append(outcome)
        print(f'OSF metadata candidate {i}/{len(rows)}; elapsed {time.monotonic()-started:.1f}s',
              file=sys.stderr, flush=True)
        if time.monotonic() >= deadline:
            outcome['status'] = 'not-examined-deadline'
            continue
        try:
            result = {k: row[k] for k in ('id', 'source_group_sha256')}
            evidence = {}
            for field in ('audio', 'transcription'):
                spec = row[field]
                if spec is None:
                    result[field] = None
                    continue
                response = lookup(spec, deadline=deadline)
                result[field] = resolve(spec, response)
                evidence[field] = {'endpoint': metadata_url(spec),
                                   'response_sha256': q.digest(response),
                                   'resolved': result[field]}
            selected.append(result)
            outcome.update(status='resolved', files=evidence)
        except osf.Rejected as exc:
            outcome['status'] = str(exc)
    selection = {'schema': osf.SCHEMA, 'rights_acknowledgement': doc['rights_acknowledgement'],
                 'items': selected}
    # No partial acquisition manifest: require review of all outcomes and
    # an explicit new request if any item failed.
    complete = len(selected) == len(rows)
    selection_status = 'ready' if complete else 'incomplete-metadata'
    if complete:
        try:
            osf.validate(selection)
        except ValueError:
            complete = False
            selection_status = 'acquisition-budget-or-contract-rejected'
    report = {'schema': REPORT, 'request_sha256': request_pin,
              'candidate_count': len(rows), 'resolved_count': len(selected),
              'status_counts': dict(Counter(r['status'] for r in outcomes)),
              'private_outcomes': outcomes, 'selection_ready': complete, 'selection_status': selection_status,
              'selection_sha256': q.digest(selection) if complete else None,
              'source_group_independence_verified': False,
              'rights_verified': False, 'training_authorized': False}
    destination.mkdir(mode=0o700)
    try:
        saa.write_new(destination / 'request.json', doc)
        saa.write_new(destination / 'report.json', report)
        if complete:
            saa.write_new(destination / 'selection.json', selection)
    except BaseException:
        shutil.rmtree(destination)
        raise
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--request', type=Path, required=True)
    p.add_argument('--request-sha256', required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    report = build(qual.local_json(args.request), args.output, request_pin=args.request_sha256)
    print(json.dumps({k: v for k, v in report.items() if k != 'private_outcomes'}, sort_keys=True))
    return 0 if report['selection_ready'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
