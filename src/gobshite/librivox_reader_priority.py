"""Offline, replay-checked LibriVox page prioritisation.

Rank the actual candidate sets of existing single-page acquisition plans.
Catalogue reader IDs are attribution leads, not independently verified voices.
"""
from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
import json
from pathlib import Path

from . import librivox_reader_discovery as discovery
from . import librivox_reader_acquisition as acquisition
from . import licensed_speech_pending as cv
from . import publisher_speech_pending as publisher
from . import licensed_speech_priority as coverage
from .dataset import write_jsonl

SCHEMA = 'gobshite.librivox-reader-page-priority.v2'
COMBINED_SCHEMA = 'gobshite.librivox-reader-page-priority.v3'
REVISIT_SCHEMA = 'gobshite.librivox-reader-page-priority.v4'
RANKING_SCHEMAS = (SCHEMA, COMBINED_SCHEMA, REVISIT_SCHEMA)
MAX_MANIFEST = 2 * 1024**2
require = discovery.require
HISTORY_SCHEMA = 'gobshite.librivox-reader-history.v1'
MAX_HISTORY_SOURCES = 32
MAX_YIELD_SOURCES = MAX_HISTORY_SOURCES + 16 * 4
# Explicit, unambiguous or qualified single-region leads only. Mixed
# Yorkshire/RP, London/South-East, Scottish/Irish and broad Northern stay unknown.
REGIONAL_LEADS = {'2487': 'south-west', '6292': 'south-west',
                  '6896': 'yorkshire', '7315': 'wales'}


def source_id(scan_sha256,offset,schema):
    require(schema in RANKING_SCHEMAS,'Unknown ranking policy')
    prefix='reader-v6' if schema==REVISIT_SCHEMA else 'reader'
    return f"{prefix}-{scan_sha256[:16]}-{offset:07d}"


def covered_pages(plans,schema):
    """A previous narrower policy is not a combined-page coverage claim."""
    require(schema in RANKING_SCHEMAS,'Unknown ranking policy')
    return {plan['catalogue_sha256'] for plan in plans
            if schema!=REVISIT_SCHEMA or plan['schema']==acquisition.COMBINED_PLAN}


def history(path, pin):
    if path is None:
        require(pin is None, 'History path and digest must be paired')
        return Counter()
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path and not path.is_symlink(),
            'Require canonical private history manifest')
    raw = bounded_bytes(path.parent, path.name, MAX_MANIFEST)
    require(isinstance(pin, str) and cv.sha(raw) == pin, 'History manifest digest differs')
    doc = json.loads(raw, object_pairs_hook=discovery.unique)
    require(isinstance(doc, dict) and set(doc) == {'schema', 'sources', 'training_authorized'}
            and doc['schema'] == HISTORY_SCHEMA and doc['training_authorized'] is False
            and isinstance(doc['sources'], list) and len(doc['sources']) <= MAX_HISTORY_SOURCES,
            'Invalid narrator history manifest')
    return history_counts(doc['sources'])


def history_counts(sources):
    require(isinstance(sources, list) and len(sources) <= MAX_HISTORY_SOURCES,
            'Invalid narrator history source count')
    seen, chapters = set(), {}
    for entry in sources:
        require(isinstance(entry, dict) and set(entry) == {'directory', 'plan_sha256', 'receipt_sha256'}
                and all(isinstance(entry[k], str) and cv.HEX.fullmatch(entry[k])
                        for k in ('plan_sha256', 'receipt_sha256'))
                and isinstance(entry['directory'], str), 'Invalid history source')
        root = cv.canonical_dir(entry['directory'])
        require(root not in seen, 'Repeated history directory')
        seen.add(root)
        receipt_path = publisher.child(root, 'acquisition.json', acquisition.MAX_PLAN)
        require(cv.file_sha(receipt_path) == entry['receipt_sha256'], 'History receipt digest differs')
        receipt = acquisition.recorded_source(root, plan_sha256=entry['plan_sha256'])
        require(cv.file_sha(receipt_path) == entry['receipt_sha256'], 'History receipt changed')
        for row in receipt['rows']:
            ident, digest = row['reader_id'], row['actual_sha256']
            from . import librivox_demonstration_acquisition as demo
            require(demo.valid_source(row), 'Unknown historical reader lead')
            require(digest not in chapters or chapters[digest] == ident,
                    'Conflicting historical chapter attribution')
            chapters[digest] = ident
    return Counter(chapters.values())


def planning_yield(sources):
    """Count distinct checked catalogue leads, not unvisited reserve candidates.

    An accepted observation wins over repeated rejection of the same locator:
    duplicates and budget omissions can depend on the surrounding plan.
    """
    require(isinstance(sources,list) and len(sources)<=MAX_YIELD_SOURCES,
            'Invalid planning history source count')
    seen=set()
    observations={}
    for entry in sources:
        require(isinstance(entry,dict) and set(entry)=={'directory','plan_sha256'}
                and isinstance(entry['directory'],str) and isinstance(entry['plan_sha256'],str)
                and cv.HEX.fullmatch(entry['plan_sha256']),'Invalid planning history source')
        root=cv.canonical_dir(entry['directory'])
        require(root not in seen,'Repeated planning history directory')
        seen.add(root)
        path=publisher.child(root,'plan.json',acquisition.MAX_PLAN)
        require(cv.file_sha(path)==entry['plan_sha256'],'Planning history digest differs')
        plan=acquisition.read_plan(root)
        raw=bounded_bytes(root,'catalogue.json',discovery.MAX_BYTES)
        require(cv.sha(raw)==plan['catalogue_sha256'],'Planning history catalogue differs')
        if plan['schema']==acquisition.DEMONSTRATION_PLAN:
            from . import librivox_demonstration_acquisition as demo
            _,pool=demo.candidates(raw,plan['offset'],plan['limit'],plan['count'])
        elif plan['schema'] in (acquisition.BACKFILL_PLAN,acquisition.EXPANDED_PLAN,acquisition.COMBINED_PLAN):
            _,pool=acquisition.candidate_pool(raw,plan['offset'],plan['limit'],2*plan['count'],
                                             expanded=plan['schema']==acquisition.EXPANDED_PLAN,
                                             combined=plan['schema']==acquisition.COMBINED_PLAN)
        else:
            _,pool=acquisition.candidates(raw,plan['offset'],plan['limit'],plan['count'])
        checked=plan['checked_leads']
        require(type(checked) is int and 0<=checked<=len(pool),'Invalid checked candidate count')
        def key(row):
            return row['reader_id'],row['archive_item'],row['catalogue_filename']
        accepted={key(row) for row in plan['source_rows']}
        visited={key(row) for row in pool[:checked]}
        require(accepted<=visited and len(accepted)==len(plan['source_rows'])
                and len(visited)==checked,'Invalid planning history outcomes')
        for locator in visited:
            observations[locator]=observations.get(locator,False) or locator in accepted
        require(cv.file_sha(path)==entry['plan_sha256'],'Planning history changed')
    counts={}
    for (ident,_,_),accepted in observations.items():
        row=counts.setdefault(ident,{'checked':0,'accepted':0})
        row['checked']+=1
        row['accepted']+=int(accepted)
    return counts


def yield_rate(ident,counts):
    # Symmetric Beta(2,2) prior prevents a single result dominating ranking.
    row=counts.get(ident,{'checked':0,'accepted':0})
    return Fraction(row['accepted']+2,row['checked']+4)


def page_yield(page,counts):
    readers=page['reader_candidate_counts']
    return sum((n*yield_rate(ident,counts) for ident,n in readers.items()),Fraction())/sum(readers.values())


def bounded_bytes(root, name, limit):
    path = publisher.child(root, name, limit)
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    require(0 < len(raw) <= limit, 'Evidence exceeds byte budget')
    return raw


def replay(root, *, scan_sha256, count, combined=False):
    require(type(combined) is bool,'Invalid replay policy')
    root = cv.canonical_dir(root)
    require(type(count) is int and 1 <= count <= acquisition.MAX_LEADS,
            'Invalid acquisition candidate count')
    raw_manifest = bounded_bytes(root, 'scan.json', MAX_MANIFEST)
    require(isinstance(scan_sha256, str) and cv.sha(raw_manifest) == scan_sha256,
            'Scan manifest digest differs')
    manifest = json.loads(raw_manifest, object_pairs_hook=discovery.unique)
    require(isinstance(manifest, dict) and manifest.get('schema') == discovery.SCAN_SCHEMA,
            'Invalid scan manifest')
    offset, limit, budget = (manifest.get(k) for k in ('start_offset', 'limit', 'page_budget'))
    discovery.query(offset, limit)
    pages = manifest.get('pages')
    require(type(budget) is int and 1 <= budget <= discovery.MAX_SCAN_PAGES
            and isinstance(pages, list) and 1 <= len(pages) <= budget,
            'Invalid scan page budget')
    start = offset
    seen_projects, seen_sections, all_readers = set(), set(), set()
    summaries, eligible = [], []
    for _ in pages:
        require(offset is not None, 'Page after end of scan')
        name = f'catalogue-{offset:07d}.json'
        raw = bounded_bytes(root, name, discovery.MAX_BYTES)
        report, chosen = acquisition.candidates(raw, offset, limit, count)
        books = json.loads(raw, object_pairs_hook=discovery.unique)['books']
        projects = {discovery.numeric(book['id']) for book in books}
        sections = {row['section_id'] for row in report['source_rows']}
        require(not (seen_projects & projects or seen_sections & sections),
                'Overlapping catalogue pages')
        seen_projects.update(projects)
        seen_sections.update(sections)
        counts = Counter(row['reader_id'] for row in report['source_rows'])
        all_readers.update(counts)
        summary = {'offset': offset, 'limit': limit, 'snapshot': name,
                   'response_sha256': report['response_sha256'],
                   'projects_examined': report['projects_examined'],
                   'sections_examined': report['sections_examined'],
                   'leads': len(report['source_rows']), 'reader_lead_counts': dict(counts)}
        summaries.append(summary)
        if combined:
            _,chosen=acquisition.candidate_pool(raw,offset,limit,count,combined=True)
        if chosen:
            eligible.append({'offset': offset, 'limit': limit, 'snapshot': name,
                             'response_sha256': report['response_sha256'],
                             'candidate_count': len(chosen),
                             'reader_candidate_counts': dict(Counter(r['reader_id'] for r in chosen))})
        offset = report['next_offset']
    require(offset is None or len(pages) == budget, 'Incomplete scan manifest')
    expected = {'schema': discovery.SCAN_SCHEMA, 'start_offset': start, 'limit': limit,
                'page_budget': budget, 'pages': summaries, 'next_offset': offset,
                'stop_reason': 'page-budget' if offset is not None else 'no-continuation',
                'projects_examined': sum(p['projects_examined'] for p in summaries),
                'sections_examined': sum(p['sections_examined'] for p in summaries),
                'leads': sum(p['leads'] for p in summaries),
                'distinct_reader_leads': len(all_readers),
                'audio_downloaded': False, 'training_authorized': False}
    # JSON comparison is type-sensitive (unlike Python equality for bool/int).
    require(json.dumps(expected, sort_keys=True) == json.dumps(manifest, sort_keys=True),
            'Scan manifest or snapshot differs')
    return eligible, len(pages)


def rank(root, *, scan_sha256, count=acquisition.MAX_LEADS, workspace=None,
         history_path=None, history_sha256=None, managed_history=None, page_digests=None,
         yield_sources=None, acoustic_history_path=None, acoustic_history_sha256=None,
         review_history_path=None, review_history_sha256=None, combined=False):
    remaining, examined = replay(root, scan_sha256=scan_sha256, count=count, combined=combined)
    if page_digests is not None:
        require(isinstance(page_digests,list) and len(page_digests)<=discovery.MAX_SCAN_PAGES
                and all(isinstance(pin,str) and cv.HEX.fullmatch(pin) for pin in page_digests)
                and len(set(page_digests))==len(page_digests)
                and set(page_digests)<={p['response_sha256'] for p in remaining},
                'Invalid retained page selection')
        remaining=[p for p in remaining if p['response_sha256'] in page_digests]
    if managed_history is None:
        prior = history(history_path, history_sha256)
    else:
        require(history_path is None and history_sha256 is None,
                'Choose one narrator history source')
        prior = history_counts(managed_history)
    yields=planning_yield(yield_sources) if yield_sources is not None else {}
    from . import librivox_acoustic_history as acoustic
    acoustic_counts,fingerprint=acoustic.feedback(acoustic_history_path,acoustic_history_sha256)
    from . import librivox_review_feedback as human
    review_counts,review_fingerprint=human.feedback(review_history_path,review_history_sha256)
    # Distinct stages and model versions are not pooled. Prefer human usefulness
    # only within the compatible acoustic model population, if one is selected.
    review_compatible=fingerprint is None or review_fingerprint is None or fingerprint==review_fingerprint
    usable_reviews=review_counts if review_compatible else {}
    gaps, coverage_pin, coverage_status = coverage.coverage_feedback(workspace)
    regions=dict(REGIONAL_LEADS)
    if combined:
        from . import librivox_expanded_readers as extra
        regions.update(extra.REGIONS)
    regional_weights = coverage.weights(set(regions.values()), gaps)
    frequency = Counter(ident for page in remaining for ident in page['reader_candidate_counts'])
    accumulated = Counter(prior)
    selected = Counter()
    ranked = []
    while remaining:
        def score(page):
            counts = page['reader_candidate_counts']
            new = [ident for ident in counts if not accumulated[ident]]
            # Prefer previously unseen IDs, then approved-duration shortfall
            # of distinct unambiguous regional leads, not candidate durations.
            bonus = sum(regional_weights.get(regions.get(ident), 1)-1
                        for ident in counts)
            scarcity = sum((Fraction(1, frequency[ident]) for ident in new), Fraction())
            repeated_pairs = sum(accumulated[i]*n + n*(n-1)//2 for i, n in counts.items())
            return (len(new), bonus, scarcity, -repeated_pairs,
                    page_yield(page,usable_reviews),page_yield(page,acoustic_counts),
                    page_yield(page,yields), -page['offset'])
        page = max(remaining, key=score)
        remaining.remove(page)
        counts = page['reader_candidate_counts']
        new = sum(not accumulated[ident] for ident in counts)
        accumulated.update(counts)
        selected.update(counts)
        estimate=page_yield(page,yields)
        clean=page_yield(page,acoustic_counts)
        useful=page_yield(page,usable_reviews)
        ranked.append({**page, 'new_reader_leads': new,
                       'cumulative_distinct_reader_leads': len(selected),
                       'estimated_planning_acceptance':{'numerator':estimate.numerator,
                                                        'denominator':estimate.denominator},
                       'estimated_acoustic_pass':{'numerator':clean.numerator,'denominator':clean.denominator},
                       'estimated_review_usefulness':{'numerator':useful.numerator,'denominator':useful.denominator}})
    return {'schema': REVISIT_SCHEMA if combined else SCHEMA,
            'scan_sha256': scan_sha256, 'count_per_plan': count,
            'pages_examined': examined, 'ranked_pages': ranked,
            'history_sha256': history_sha256, 'historical_reader_counts': dict(prior),
            'coverage_status': coverage_status, 'coverage_sha256': coverage_pin,
            'regional_lead_weights': regional_weights,
            'acoustic_history_sha256':acoustic_history_sha256,
            'acoustic_model_fingerprint':fingerprint,'acoustic_pass_counts':acoustic_counts,
            'review_history_sha256':review_history_sha256,'review_model_fingerprint':review_fingerprint,
            'review_model_compatible':review_compatible,'review_usefulness_counts':review_counts,
            'planning_yield_counts':yields,
            'planning_yield_source_count':len(yield_sources or []),
            'planning_yield_sha256':cv.row_hash(yield_sources) if yield_sources is not None else None,
            'candidate_reader_counts': dict(selected),
            'distinct_reader_leads': len(selected),
            'training_authorized': False, 'audio_downloaded': False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scan_directory', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--scan-sha256', required=True)
    parser.add_argument('--count', type=int, default=acquisition.MAX_LEADS)
    parser.add_argument('--workspace', type=Path)
    parser.add_argument('--history', type=Path)
    parser.add_argument('--history-sha256')
    args = parser.parse_args(argv)
    output = args.output
    require(output.is_absolute() and output.resolve() == output and output.parent.is_dir()
            and not output.exists() and not output.is_symlink(), 'Choose a fresh canonical output')
    root = cv.canonical_dir(args.scan_directory)
    require(not output.is_relative_to(root), 'Keep scan evidence separate from ranking output')
    result = rank(root, scan_sha256=args.scan_sha256, count=args.count,
                  workspace=args.workspace, history_path=args.history,
                  history_sha256=args.history_sha256)
    write_jsonl(output, [result])
    print(json.dumps({'pages_examined': result['pages_examined'],
                      'eligible_pages': len(result['ranked_pages']),
                      'distinct_reader_leads': result['distinct_reader_leads'],
                      'training_authorized': False}, sort_keys=True))


if __name__ == '__main__':
    main()
