"""Offline, coverage-driven publisher research plan; never enables a watch."""
from __future__ import annotations

import argparse
import json
from .regional_sources import catalogue, coverage


def research_plan(watches=()):
    sources = catalogue()['sources']
    active = {w['source_id'] for w in watches if w.get('enabled') is True}
    targets = []
    for row in coverage()['dialects']:
        dialect = row['dialect']
        candidates = [s for s in sources if dialect in s['candidate_dialects']
                      and s['status'] != 'archive-only']
        direct = [s for s in candidates if s['evidence'] == 'publisher']
        archives = sorted(s['id'] for s in sources if dialect in s['candidate_dialects']
                          and s['status'] == 'archive-only' and s['evidence'] == 'publisher')
        monitored = [s['id'] for s in candidates if s['id'] in active]
        remaining = sorted((s for s in direct if s['id'] not in active),
                           key=lambda s: (len(s['candidate_dialects']), s['id']))
        label = row['label']
        targets.append({
            'dialect': dialect, 'label': label, 'region': row['region'],
            'publisher_leads': len(direct), 'active_source_ids': sorted(monitored),
            'unmonitored_publisher_ids': [s['id'] for s in remaining],
            'archive_source_ids': archives,
            'research_queries': [
                f'{label} local radio interviews community podcast',
                f'{label} local news interviews residents video',
                f'{label} town centre street interviews where are you from YouTube',
                f'{label} dialect oral history speech recordings archive',
                f'{label} regional slang linguistic corpus',
            ],
        })
    targets.sort(key=lambda t: (len(t['active_source_ids']), t['publisher_leads'], t['dialect']))
    return {'schema': 'gobshite.regional-research-plan.v1',
            'scope': 'candidate publisher coverage, not verified speaker or training coverage',
            'targets': targets}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=79)
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= 79:
        parser.error('limit must be 1–79')
    plan = research_plan()
    plan['targets'] = plan['targets'][:args.limit]
    print(json.dumps(plan, indent=2, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
