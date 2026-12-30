"""Offline coverage-driven selection from explicitly reviewed catalogue candidates.

Declared evidence and estimated bytes are planning inputs, never verified
speaker identity, measured pronunciation coverage or training authorization.
"""
import argparse
from collections import Counter
from fractions import Fraction
import json
from pathlib import Path
import re
import shutil

from . import synthesis_saa_osf as osf
from . import synthesis_saa_osf_catalogue as cat
from . import synthesis_saa_osf_metadata as meta
from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

PLAN = 'gobshite.saa-coverage-selection-plan.v1'
REVIEW = 'gobshite.saa-coverage-reviewed-candidates.v1'
REPORT = 'gobshite.saa-coverage-selection-report.v1'
BYTE_CHECK = 'gobshite.saa-coverage-byte-check.v1'
POLICY = 'normalized-deficit-greedy-v1'
MAX_CANDIDATES = 128
LABEL = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')
ROW_FIELDS = {'id','source_group_sha256','audio_id','transcription_id',
              'group_evidence_sha256','region','region_evidence_sha256',
              'families','pronunciation_evidence_sha256','quality_score',
              'quality_evidence_sha256','estimated_bytes','size_evidence_sha256',
              'rights_status','rights_evidence_sha256'}


def bounded(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('Invalid bounded integer')
    return value


def targets(data, *, allowed=None):
    if not isinstance(data, dict) or not 1 <= len(data) <= 32:
        raise ValueError('Require bounded coverage targets')
    for name, item in data.items():
        if (not isinstance(name, str) or not LABEL.fullmatch(name)
                or (allowed is not None and name not in allowed)
                or not isinstance(item, dict) or set(item) != {'have','target'}):
            raise ValueError('Invalid coverage target')
        bounded(item['have'], 0, 1000000)
        bounded(item['target'], 1, 1000000)
    return {k: v['have'] for k,v in data.items()}


def evidence(value, pin):
    if value is None:
        if pin is not None:
            raise ValueError('Unexpected evidence for unknown observation')
    else:
        q.sha(pin)


def validate(catalogues, reviewed, plan, pin):
    if (not isinstance(plan, dict) or set(plan) != {'schema','review_sha256',
            'catalogue_sha256s','accept_partial_catalogues','rights_acknowledgement',
            'max_recordings','max_estimated_bytes','minimum_quality_score',
            'seed_sha256','regional_targets','pronunciation_targets'}
            or plan['schema'] != PLAN or q.digest(plan) != q.sha(pin)
            or plan['review_sha256'] != q.digest(reviewed)
            or plan['catalogue_sha256s'] != [q.digest(c) for c in catalogues]):
        raise ValueError('Require frozen reviewed coverage plan')
    q.sha(plan['seed_sha256'])
    q.attested(plan['rights_acknowledgement'])
    bounded(plan['max_recordings'], 1, meta.MAX_RECORDINGS)
    bounded(plan['max_estimated_bytes'], 1, osf.MAX_BYTES)
    if plan['minimum_quality_score'] is not None:
        bounded(plan['minimum_quality_score'], 0, 100)
    regions = targets(plan['regional_targets'])
    families = targets(plan['pronunciation_targets'], allowed=qual.PASSAGE_FAMILIES)
    index = cat.candidate_index(catalogues, accept_partial=plan['accept_partial_catalogues'])
    if (not isinstance(reviewed, dict) or set(reviewed) != {'schema','catalogue_sha256s','items'}
            or reviewed['schema'] != REVIEW or reviewed['catalogue_sha256s'] != plan['catalogue_sha256s']
            or not isinstance(reviewed['items'], list)
            or not 1 <= len(reviewed['items']) <= MAX_CANDIDATES):
        raise ValueError('Require pinned reviewed candidate inventory')
    ids, audio_ids = set(), set()
    group_regions = {}
    for row in reviewed['items']:
        if (not isinstance(row, dict) or set(row) != ROW_FIELDS
                or not isinstance(row['id'], str) or not saa.IDENT.fullmatch(row['id'])
                or row['id'] in ids):
            raise ValueError('Invalid or duplicate reviewed candidate')
        ids.add(row['id'])
        group = q.sha(row['source_group_sha256'])
        q.sha(row['group_evidence_sha256'])
        try:
            audio = index[row['audio_id']]
            transcript = None if row['transcription_id'] is None else index[row['transcription_id']]
        except (KeyError, TypeError) as exc:
            raise ValueError('Reviewed file absent from catalogue') from exc
        if audio['format'] not in ('flac','mp3') or (transcript and transcript['format'] != 'txt'):
            raise ValueError('Invalid recording or transcription format')
        if row['audio_id'] in audio_ids:
            raise ValueError('Repeated reviewed recording ID')
        audio_ids.add(row['audio_id'])
        region = row['region']
        if region is not None and (not isinstance(region, str) or region not in regions):
            raise ValueError('Region must be a declared target or null')
        evidence(region, row['region_evidence_sha256'])
        if region is not None:
            if group in group_regions and group_regions[group] != region:
                raise ValueError('Conflicting declared regions in source group')
            group_regions[group] = region
        fs = row['families']
        if (not isinstance(fs, list) or any(not isinstance(f, str) or f not in families for f in fs)
                or len(set(fs)) != len(fs)):
            raise ValueError('Invalid declared pronunciation coverage')
        evidence(fs or None, row['pronunciation_evidence_sha256'])
        quality = row['quality_score']
        if quality is not None:
            bounded(quality, 0, 100)
        evidence(quality, row['quality_evidence_sha256'])
        size = row['estimated_bytes']
        cap = saa.MAX_AUDIO + (saa.MAX_TRANSCRIPT if transcript else 0)
        if size is not None:
            bounded(size, 1, cap)
        evidence(size, row['size_evidence_sha256'])
        if row['rights_status'] not in ('research-reviewed','withheld','unknown'):
            raise ValueError('Invalid declared research rights status')
        if row['rights_status'] == 'research-reviewed':
            q.sha(row['rights_evidence_sha256'])
        elif row['rights_evidence_sha256'] is not None:
            q.sha(row['rights_evidence_sha256'])
    return regions, families


def plan_selection(catalogues, reviewed, plan, *, plan_pin):
    regions, families = validate(catalogues, reviewed, plan, plan_pin)
    start_regions, start_families = dict(regions), dict(families)
    chosen, used_groups, used_transcripts = [], set(), set()
    statuses = {}
    costs = {r['id']: (r['estimated_bytes'] if r['estimated_bytes'] is not None else
                       saa.MAX_AUDIO + (saa.MAX_TRANSCRIPT if r['transcription_id'] else 0))
             for r in reviewed['items']}
    total = 0
    remaining = list(reviewed['items'])
    minimum = plan['minimum_quality_score']
    def gain(row):
        region = row['region']
        # Each dimension contributes the mean fractional reduction in its
        # declared target counts. No gain for already satisfied targets.
        regional = Fraction(0)
        if region is not None and regions[region] < plan['regional_targets'][region]['target']:
            regional = Fraction(1, plan['regional_targets'][region]['target'] * len(regions))
        phones = sum((Fraction(1, plan['pronunciation_targets'][f]['target'] * len(families))
                      for f in row['families']
                      if families[f] < plan['pronunciation_targets'][f]['target']), Fraction(0))
        return regional + phones
    def excluded(row):
        if row['rights_status'] != 'research-reviewed':
            return 'research-rights-not-reviewed'
        if minimum is not None and (row['quality_score'] is None or row['quality_score'] < minimum):
            return 'quality-gate'
        if row['source_group_sha256'] in used_groups:
            return 'group-already-selected'
        if row['transcription_id'] is not None and row['transcription_id'] in used_transcripts:
            return 'transcription-already-selected'
        if total + costs[row['id']] > plan['max_estimated_bytes']:
            return 'estimated-byte-budget'
        return None
    while remaining and len(chosen) < plan['max_recordings']:
        eligible = []
        for row in remaining:
            reason = excluded(row)
            if reason:
                statuses[row['id']] = reason
            else:
                eligible.append(row)
        if not eligible:
            break
        row = min(eligible, key=lambda r: (-gain(r),
            -(r['quality_score'] if r['quality_score'] is not None else -1),
            costs[r['id']], q.digest([POLICY,plan['seed_sha256'],r['audio_id']]),r['id']))
        chosen.append(row)
        statuses[row['id']] = 'selected'
        total += costs[row['id']]
        used_groups.add(row['source_group_sha256'])
        if row['transcription_id'] is not None:
            used_transcripts.add(row['transcription_id'])
        if row['region'] is not None:
            regions[row['region']] += 1
        for family in row['families']:
            families[family] += 1
        remaining = [r for r in eligible if r['id'] != row['id']]
    for row in remaining:
        statuses[row['id']] = excluded(row) or 'recording-budget'
    def coverage(before, after, target):
        return {k: {'declared_initial': before[k], 'planned_additions': after[k]-before[k],
                    'target': target[k]['target'],
                    'remaining_deficit': max(0,target[k]['target']-after[k])}
                for k in sorted(before)}
    choice = None
    if chosen:
        choice = {'schema': cat.CHOICE, 'catalogue_sha256s': plan['catalogue_sha256s'],
                  'accept_partial_catalogues': plan['accept_partial_catalogues'],
                  'rights_acknowledgement': plan['rights_acknowledgement'],
                  'items': [{k:r[k] for k in ('id','source_group_sha256','audio_id','transcription_id')}
                            for r in chosen]}
        cat.selection(catalogues, choice, choice_pin=q.digest(choice))
    report = {'schema': REPORT, 'policy': POLICY, 'plan_sha256': plan_pin,
              'candidate_count': len(reviewed['items']), 'selected_count': len(chosen),
              'estimated_selected_bytes': total, 'estimated_byte_budget': plan['max_estimated_bytes'],
              'unknown_size_selected_count': sum(r['estimated_bytes'] is None for r in chosen),
              'unknown_quality_selected_count': sum(r['quality_score'] is None for r in chosen),
              'regional_coverage': coverage(start_regions,regions,plan['regional_targets']),
              'pronunciation_coverage': coverage(start_families,families,plan['pronunciation_targets']),
              'status_counts': dict(Counter(statuses.values())),
              'private_outcomes': [{'id':k,'status':v} for k,v in sorted(statuses.items())],
              'selected_ids': [r['id'] for r in chosen],
              'choice_sha256': q.digest(choice) if choice else None,
              'actual_byte_budget_verified': False, 'coverage_verified': False,
              'rights_verified': False, 'speaker_independence_verified': False,
              'training_authorized': False}
    return report, choice


def build(catalogues, reviewed, plan, output, *, plan_pin):
    output = Path(output)
    if (not output.is_absolute() or output.resolve() != output or output.exists()
            or output.is_symlink() or not output.parent.is_dir()):
        raise ValueError('Require new private planning directory')
    report, choice = plan_selection(catalogues, reviewed, plan, plan_pin=plan_pin)
    output.mkdir(mode=0o700)
    try:
        saa.write_new(output/'report.json', report)
        if choice is not None:
            saa.write_new(output/'proposed-choice.json', choice)
    except BaseException:
        shutil.rmtree(output)
        raise
    return report


def verify_resolved(catalogues, reviewed, plan, resolved, *, plan_pin, resolved_pin):
    """Check resolved acquisition sizes against the original planning cap."""
    report, choice = plan_selection(catalogues, reviewed, plan, plan_pin=plan_pin)
    if choice is None or q.digest(resolved) != q.sha(resolved_pin):
        raise ValueError('Require pinned resolved selection for a nonempty plan')
    request = cat.selection(catalogues, choice, choice_pin=q.digest(choice))
    actual = osf.validate(resolved)
    if (resolved['rights_acknowledgement'] != request['rights_acknowledgement']
            or len(actual) != len(request['items'])):
        raise ValueError('Resolved selection differs from proposed choice')
    total = 0
    for row, expected in zip(actual, request['items']):
        if any(row[k] != expected[k] for k in ('id','source_group_sha256')):
            raise ValueError('Resolved selection differs from proposed choice')
        for field in ('audio','transcription'):
            spec, want = row[field], expected[field]
            if (spec is None) != (want is None):
                raise ValueError('Resolved selection differs from proposed choice')
            if spec is not None:
                if (spec['file_id'] != want['file_id'] or spec['format'] != want['format']
                        or spec['project'] != osf.PROJECTS[want['format']]):
                    raise ValueError('Resolved selection differs from proposed choice')
                total += spec['size']
    return {'schema': BYTE_CHECK, 'plan_sha256': plan_pin,
            'choice_sha256': q.digest(choice), 'resolved_selection_sha256': resolved_pin,
            'estimated_selected_bytes': report['estimated_selected_bytes'],
            'resolved_declared_bytes': total, 'byte_budget': plan['max_estimated_bytes'],
            'within_budget': total <= plan['max_estimated_bytes'],
            'downloaded_bytes_verified': False, 'training_authorized': False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--catalogues', nargs='+', type=Path, required=True)
    for name in ('reviewed','plan','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--plan-sha256',required=True)
    p.add_argument('--resolved-selection', type=Path)
    p.add_argument('--resolved-selection-sha256')
    args = p.parse_args()
    if not 1 <= len(args.catalogues) <= 2:
        raise ValueError('Require one or two catalogues')
    catalogues = [qual.local_json(x) for x in args.catalogues]
    reviewed, plan = qual.local_json(args.reviewed), qual.local_json(args.plan)
    if (args.resolved_selection is None) != (args.resolved_selection_sha256 is None):
        raise ValueError('Supply both resolved selection and its pin')
    if args.resolved_selection is not None:
        result = verify_resolved(catalogues, reviewed, plan, qual.local_json(args.resolved_selection),
                                 plan_pin=args.plan_sha256, resolved_pin=args.resolved_selection_sha256)
        saa.write_new(args.output, result)
        print(json.dumps(result, sort_keys=True))
        return 0 if result['within_budget'] else 2
    report = build(catalogues, reviewed, plan, args.output, plan_pin=args.plan_sha256)
    print(json.dumps({k:v for k,v in report.items() if k not in
                      ('private_outcomes','selected_ids','regional_coverage','pronunciation_coverage')},
                     sort_keys=True))
    return 0 if report['selected_count'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
