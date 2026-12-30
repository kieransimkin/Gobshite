"""Bounded private catalogue of official Speech Accent Archive storage metadata.

No download, demographic inference, speaker grouping or acquisition approval.
"""
import argparse
from collections import Counter, deque
import json
from pathlib import Path
import shutil
import sys
import time
from urllib.parse import urlsplit, parse_qsl

from . import synthesis_saa_osf as osf
from . import synthesis_saa_osf_metadata as metadata
from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q

SCHEMA = 'gobshite.saa-osf-catalogue.v1'
MAX_PAGES = 64
MAX_DEPTH = 3
MAX_ROWS = 2048
PROJECTS = ('e2j5y', 'yh23d')
HOST = 'https://api.osf.io'


def listing(project, folder=None):
    if project not in PROJECTS or (folder is not None and
            (not isinstance(folder, str) or not osf.FILE_ID.fullmatch(folder))):
        raise ValueError('Require official project and storage folder ID')
    return HOST + '/v2/nodes/' + project + '/files/osfstorage/' + (
        folder + '/' if folder else '')


def next_page(base, link, current):
    if link is None:
        return None
    if not isinstance(link, str) or len(link) > 512:
        raise osf.Rejected('invalid-pagination')
    try:
        parsed, expected = urlsplit(link), urlsplit(base)
        if (parsed.scheme, parsed.netloc, parsed.path, parsed.fragment) != (
                expected.scheme, expected.netloc, expected.path, ''):
            raise ValueError
        pairs = parse_qsl(parsed.query, strict_parsing=True)
        if len(pairs) != 1 or pairs[0][0] != 'page':
            raise ValueError
        page = current + 1
        if pairs[0][1] != str(page):
            raise ValueError
    except ValueError as exc:
        raise osf.Rejected('invalid-pagination') from exc
    # Construct rather than follow arbitrary returned URLs.
    return base + '?page=' + str(page)


def entry(project, obj):
    try:
        ident = obj['id']
        attrs = obj['attributes']
        kind = attrs['kind']
        if (obj['type'] != 'files' or not isinstance(ident, str)
                or not osf.FILE_ID.fullmatch(ident) or attrs['provider'] != 'osfstorage'
                or kind not in ('file', 'folder')):
            raise ValueError
        if kind == 'folder':
            if attrs['path'] != '/' + ident + '/':
                raise ValueError
            return 'folder', ident
        if attrs['path'] != '/' + ident:
            raise ValueError
        name = attrs['name']
        if not isinstance(name, str):
            raise ValueError
        fmt = Path(name).suffix.lower().lstrip('.')
        if osf.PROJECTS.get(fmt) != project:
            return 'other', None
        spec = {'format': fmt, 'file_id': ident, 'name': name}
        metadata.target(spec, (fmt,))
        expected = ('https://files.osf.io/v1/resources/' + project
                    + '/providers/osfstorage/' + ident)
        if obj['links']['download'] != expected:
            raise ValueError
        # Missing version/hash in a listing need not prevent discovery.
        # The separate detail resolver must establish all acquisition pins.
        return 'candidate', {'project': project, **spec}
    except (KeyError, TypeError, ValueError) as exc:
        raise osf.Rejected('invalid-listing-entry') from exc


def catalogue(project, *, pages=16, depth=2, lookup=metadata._fetch_json):
    if type(pages) is not int or not 1 <= pages <= MAX_PAGES:
        raise ValueError('Invalid page budget')
    if type(depth) is not int or not 0 <= depth <= MAX_DEPTH:
        raise ValueError('Invalid folder depth')
    root = listing(project)
    pending = deque([(root, 0, 1, root)])
    folders = set()
    seen_files = set()
    rows, page_records = [], []
    counts = Counter()
    deadline = time.monotonic() + metadata.DEADLINE
    stopped = None
    while pending:
        if len(page_records) >= pages:
            stopped = 'page-budget'
            break
        if time.monotonic() >= deadline:
            stopped = 'deadline'
            break
        base, level, page, url = pending.popleft()
        print(f'OSF catalogue page {len(page_records)+1}/{pages}; candidates {len(rows)}',
              file=sys.stderr, flush=True)
        try:
            doc = lookup(url, deadline=deadline)
            if not isinstance(doc, dict) or not isinstance(doc.get('data'), list):
                raise osf.Rejected('invalid-listing-response')
            link = doc['links']['next']
            following = next_page(base, link, page)
        except (osf.Rejected, KeyError, TypeError) as exc:
            stopped = str(exc) if isinstance(exc, osf.Rejected) else 'invalid-listing-response'
            break
        page_records.append({'endpoint': url, 'response_sha256': q.digest(doc),
                             'entries': len(doc['data'])})
        for obj in doc['data']:
            try:
                kind, value = entry(project, obj)
            except osf.Rejected:
                counts['invalid-entry'] += 1
                continue
            if kind == 'folder':
                if value in folders:
                    counts['repeated-folder'] += 1
                    continue
                folders.add(value)
                if level >= depth:
                    counts['folder-depth-limit'] += 1
                else:
                    child = listing(project, value)
                    pending.append((child, level+1, 1, child))
                continue
            if kind == 'other':
                counts['other-format'] += 1
                continue
            if value['file_id'] in seen_files:
                counts['repeated-file'] += 1
                continue
            seen_files.add(value['file_id'])
            rows.append(value)
            if len(rows) >= MAX_ROWS:
                stopped = 'candidate-budget'
                break
        if stopped:
            break
        if following is not None:
            pending.appendleft((base, level, page+1, following))
    complete = stopped is None and not any(counts[k] for k in
                  ('invalid-entry', 'repeated-file', 'repeated-folder', 'folder-depth-limit'))
    return {'schema': SCHEMA, 'project': project, 'page_budget': pages, 'depth_budget': depth,
            'pages': page_records, 'candidate_count': len(rows),
            'candidates': rows, 'excluded_counts': dict(counts),
            'stop_reason': stopped, 'traversal_complete': complete,
            'snapshot_verified': False, 'speaker_independence_verified': False,
            'rights_verified': False, 'training_authorized': False}


def build(project, output, *, pages=16, depth=2, lookup=metadata._fetch_json):
    output = Path(output)
    if (not output.is_absolute() or output.resolve() != output or output.exists()
            or output.is_symlink() or not output.parent.is_dir()):
        raise ValueError('Require new private catalogue directory')
    report = catalogue(project, pages=pages, depth=depth, lookup=lookup)
    output.mkdir(mode=0o700)
    try:
        saa.write_new(output / 'catalogue.json', report)
    except BaseException:
        shutil.rmtree(output)
        raise
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project', choices=PROJECTS, required=True)
    p.add_argument('--pages', type=int, default=16)
    p.add_argument('--depth', type=int, default=2)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    report = build(args.project, args.output, pages=args.pages, depth=args.depth)
    print(json.dumps({'catalogue_sha256': q.digest(report),
                      'candidate_count': report['candidate_count'],
                      'pages_read': len(report['pages']),
                      'traversal_complete': report['traversal_complete'],
                      'stop_reason': report['stop_reason'],
                      'excluded_counts': report['excluded_counts']}, sort_keys=True))
    return 0 if report['traversal_complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
