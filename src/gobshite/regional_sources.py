"""Read-only research catalogue: publisher locations are not speaker labels.

No fetching, watching, transcription, authorisation, or training side effects.
"""
from __future__ import annotations

from collections import Counter
from importlib.resources import files
import json
import re
from urllib.parse import urlsplit

from .regions import profiles
from .style import DIALECTS

KINDS = frozenset({'community-radio', 'local-radio', 'local-tv', 'local-news',
                   'creator-interviews', 'dialect-corpus', 'oral-history',
                   'pronunciation-corpus', 'dialect-writing', 'directory', 'reference'})
RADIO = frozenset({'community-radio', 'local-radio'})
EVIDENCE = frozenset({'publisher', 'secondary', 'directory'})
STATUSES = frozenset({'research-lead', 'archive-only'})


def catalogue():
    data = json.loads(files('gobshite.data').joinpath('regional-source-catalogue.json').read_text(encoding='utf-8'))
    if data.get('schema') != 'gobshite.regional-source-catalogue.v1':
        raise ValueError('Unknown regional source catalogue schema')
    seen = set()
    for row in data['sources']:
        dialects = row['candidate_dialects']
        if (not re.fullmatch(r'[a-z0-9-]+', row['id']) or row['id'] in seen
                or row['kind'] not in KINDS or row['evidence'] not in EVIDENCE
                or row['status'] not in STATUSES or row['enabled'] is not False
                or row['training_rights'] != 'unverified'
                or len(dialects) != len(set(dialects)) or set(dialects) - set(DIALECTS)
                or (not dialects and row['kind'] not in {'directory', 'reference'})):
            raise ValueError('Invalid research-only source entry')
        if row['url'] not in row['references'] or any(
                urlsplit(url).scheme != 'https' or not urlsplit(url).hostname
                or urlsplit(url).username is not None for url in row['references']):
            raise ValueError('Expected public HTTPS evidence references')
        seen.add(row['id'])
    return data


def source_list(*, dialect=None, kind=None, evidence=None):
    if dialect is not None and dialect not in DIALECTS:
        raise ValueError('Unknown dialect target')
    if kind is not None and kind != 'radio' and kind not in KINDS:
        raise ValueError('Unknown source kind')
    if evidence is not None and evidence not in EVIDENCE:
        raise ValueError('Unknown evidence class')
    data = catalogue()
    rows = [row for row in data['sources']
            if (dialect is None or dialect in row['candidate_dialects'])
            and (kind is None or row['kind'] == kind or kind == 'radio' and row['kind'] in RADIO)
            and (evidence is None or row['evidence'] == evidence)]
    # Show specific publisher evidence before directory-only leads, closed
    # stations and broad corpora; no claim that ordering measures dialect quality.
    rows.sort(key=lambda r: (r['status'] == 'archive-only', r['evidence'] == 'directory',
                            len(r['candidate_dialects']), r['id']))
    return {'schema': data['schema'], 'as_of': data['as_of'], 'count': len(rows), 'sources': rows}


def coverage():
    data = catalogue()
    rows = data['sources']
    ps = profiles()
    results = []
    for dialect in DIALECTS:
        matches = [r for r in rows if dialect in r['candidate_dialects']]
        radio = [r for r in matches if r['kind'] in RADIO and r['status'] != 'archive-only']
        direct = [r for r in radio if r['evidence'] == 'publisher']
        results.append({'dialect': dialect, 'label': ps[dialect]['label'],
                        'region': ps[dialect]['region'], 'source_leads': len(matches),
                        'radio_leads': len(radio), 'publisher_radio_leads': len(direct),
                        'radio_status': ('not-geographic' if dialect in ('rp', 'general-british') else
                                         'publisher-lead' if direct else 'directory-or-secondary-lead' if radio else 'unresolved'),
                        'source_ids': [r['id'] for r in matches],
                        'verified_speaker_count': None, 'training_ready_count': 0})
    return {'schema': 'gobshite.regional-source-coverage.v1', 'as_of': data['as_of'],
            'sources': len(rows), 'by_kind': dict(Counter(r['kind'] for r in rows)),
            'by_evidence': dict(Counter(r['evidence'] for r in rows)),
            'dialects_with_leads': sum(bool(r['source_leads']) for r in results),
            'geographic_targets_with_radio_leads': sum(bool(r['radio_leads']) and r['radio_status'] != 'not-geographic' for r in results),
            'geographic_targets_with_publisher_radio_leads': sum(bool(r['publisher_radio_leads']) and r['radio_status'] != 'not-geographic' for r in results),
            'training_ready_count': 0, 'dialects': results}
