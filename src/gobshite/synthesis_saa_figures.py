"""Private, deterministic annotation-efficiency figures from pinned reports."""
import argparse
import csv
import hashlib
from html import escape
import json
import math
from pathlib import Path
import shutil
from statistics import mean

from . import synthesis_research_figures as figures

SCHEMA = 'gobshite.saa-counterbalance-report.v1'
BATCH = 'gobshite.saa-effort-comparison.v1'
OUTPUT = 'gobshite.saa-figure-bundle.v1'
FAMILIES = ('overall', 'saa-brother', 'saa-ask', 'saa-snake', 'goat', 'saa-store')
CLASSES = ('synthetic', 'independently-annotated-reported')
MIN_GROUPS = 3
MAX_TASKS = 160


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def count(value, maximum=MAX_TASKS):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError('Invalid study count')
    return value


def signed(value):
    if value is not None and (type(value) not in (int, float)
            or not math.isfinite(value) or abs(value) > 28800):
        raise ValueError('Invalid timing contrast')
    return value


def rows(report, pin):
    if (report.get('schema') != SCHEMA or digest(report) != pin
            or report.get('evidence_class') not in CLASSES
            or report.get('declared_reviewer_counterbalance') is not True
            or any(report.get(k) is not False for k in
                   ('training_authorized', 'causal_effect_established',
                    'timing_verified', 'independence_verified'))):
        raise ValueError('Require pinned descriptive counterbalanced report')
    batches = report['batch_reports']
    if (len(batches) != 2 or report['batch_report_sha256s'] != [digest(b) for b in batches]
            or any(b.get('schema') != BATCH or b.get('evidence_class') != report['evidence_class']
                   or b.get('training_authorized') is not False
                   or b.get('causal_effect_established') is not False for b in batches)):
        raise ValueError('Invalid nested matched reports')
    keys = set(report['metrics'])
    if keys not in ({'overall', 'goat'}, set(FAMILIES)) or any(
            set(b['metrics']) != keys for b in batches):
        raise ValueError('Unexpected study families')
    data = {'timing-contrast': [], 'paired-coverage': [], 'reference-label-match': []}
    for family in FAMILIES:
        if family not in keys:
            continue
        metrics = report['metrics'][family]
        checked = []
        for b in batches:
            r = b['metrics'][family]
            n = count(r['scheduled_tasks'])
            paired = count(r['paired_timed_tasks'], n)
            groups = count(r['source_groups'], n)
            pg = count(r['paired_timed_groups'], min(groups, paired))
            ref = count(r['reference_annotated_tasks'], n)
            effect = signed(r['mean_group_weighted_unaided_minus_assisted_seconds'])
            if not n or not groups or bool(pg) != bool(paired) or (effect is None) != (pg == 0):
                raise ValueError('Timing denominators differ')
            matches = []
            timed_total = 0
            if set(r['arms']) != {'assisted', 'unaided'}:
                raise ValueError('Unexpected study arms')
            for arm in ('assisted', 'unaided'):
                a = r['arms'][arm]
                timed = count(a['timed_tasks'], n)
                timed_total += timed
                if timed < paired or count(a['missing_time_tasks'], n) + timed != n:
                    raise ValueError('Missingness differs from matched counts')
                matches.append(count(a['label_matches_on_all_annotated_references'], ref))
            # The union of the two timed task sets cannot exceed n.
            if timed_total - paired > n:
                raise ValueError('Impossible paired timing intersection')
            # Every group without a paired task needs at least one unpaired task.
            if groups - pg > n - paired:
                raise ValueError('Impossible paired group coverage')
            checked.append((n, paired, groups, pg, ref, effect, matches))
        n, paired, groups, pg = (sum(r[i] for r in checked) for i in range(4))
        effects = [r[5] for r in checked]
        complete = paired == n
        balanced = mean(effects) if complete else None
        if (metrics['scheduled_tasks'] != n or metrics['paired_timed_tasks'] != paired
                or metrics['source_groups'] != groups or metrics['paired_timed_groups'] != pg
                or metrics['batch_effects_seconds'] != effects
                or metrics['complete_paired_timing'] is not complete
                or metrics['equal_batch_weighted_complete_contrast_seconds'] != balanced):
            raise ValueError('Counterbalanced summary differs from batches')
        # Both batches must meet the threshold. No subgroup complements are
        # emitted as a public release; these are private staging outputs.
        hide_coverage = any(r[2] < MIN_GROUPS for r in checked)
        hide = hide_coverage or any(r[3] < MIN_GROUPS for r in checked)
        for i, r in enumerate(checked, 1):
            total, matched, g, matched_groups, ref, effect, matches = r
            label = f'{family} / batch {i}'
            data['timing-contrast'].append(figures.datum(
                label, effect, withheld=hide, denominator=matched_groups, sample_count=matched))
            data['paired-coverage'].append(figures.datum(
                label, 100 * matched / total, withheld=hide_coverage,
                numerator=matched, denominator=total, sample_count=g))
            # Reference group coverage is not in the report for this
            # denominator. Conservatively withhold unless every task has
            # a reference annotation (then every declared group is present).
            for arm, hits in zip(('assisted', 'unaided'), matches):
                data['reference-label-match'].append(figures.datum(
                    f'{label} / {arm}', 100 * hits / ref if ref else None,
                    withheld=hide_coverage or ref != total, numerator=hits,
                    denominator=ref, sample_count=g))
        data['timing-contrast'].append(figures.datum(
            f'{family} / balanced', balanced, withheld=hide,
            denominator=pg, sample_count=paired))
    return data


def svg(metric, data, evidence_class):
    """Signed linear bars with a shared zero; missing rows have no bar."""
    percent = metric != 'timing-contrast'
    width, left, right = 1200, 400, 1010
    height = 150 + 30 * len(data)
    bound = 100 if percent else max(
        (abs(r['value']) for r in data if r['value'] is not None), default=0) or 1
    lower = 0 if percent else -bound
    def x(v):
        return left + (v - lower) / (bound - lower) * (right - left)
    zero = x(0)
    title = {'timing-contrast': 'Unaided minus assisted elapsed seconds',
             'paired-coverage': 'Paired timing coverage (%)',
             'reference-label-match': 'Reference label matches (%)'}[metric]
    note = ('Positive favours assisted; n = groups. Balanced requires complete timing.'
            if not percent else 'n = scheduled tasks for coverage; annotated references for label matches.')
    e = lambda v: escape(str(v), quote=True)
    bits = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
            f'<title id="title">{e(title)}</title>',
            f'<desc id="desc">{e(note)} Private descriptive staging; no confidence intervals.</desc>',
            f'<rect width="{width}" height="{height}" fill="white"/>',
            '<g font-family="Arial, sans-serif" fill="#172B3A" font-size="15">',
            f'<text x="20" y="28" font-size="22" font-weight="bold">{e(title)}</text>',
            f'<text x="20" y="50">{e(evidence_class.upper())} | PRIVATE STAGING | {e(note)}</text>']
    for j in range(5):
        v = lower + (bound - lower) * j / 4
        xpos = x(v)
        bits += [f'<path d="M{xpos:g} 82V{height-60}" stroke="#D6DEE6"/>',
                 f'<text x="{xpos:g}" y="76" text-anchor="middle">{v:.3g}</text>']
    bits.append(f'<path d="M{zero:g} 82V{height-60}" stroke="#172B3A" stroke-width="2"/>')
    for i, r in enumerate(data):
        y = 95 + i * 30
        bits.append(f'<text x="{left-12}" y="{y+15}" text-anchor="end">{e(r["label"])}</text>')
        v = r['value']
        if v is None:
            msg = 'WITHHELD' if r['status'] == 'withheld-small-group' else 'N/A'
        else:
            xpos = x(v)
            bits.append(f'<rect x="{min(zero,xpos):.4f}" y="{y}" width="{abs(xpos-zero):.4f}" height="19" fill="#31799A"/>')
            msg = f'{v:.4g} (n={r["denominator"]})'
        bits.append(f'<text x="{right+10}" y="{y+15}">{e(msg)}</text>')
    bits += [f'<text x="20" y="{height-22}">N/A = unavailable; WITHHELD = conservative coverage gate. No uncertainty estimates supplied.</text>', '</g></svg>']
    return ('\n'.join(bits)+'\n').encode()


def build(report_path, destination, *, report_pin):
    report, raw_pin = figures.read_report(report_path)
    data = rows(report, report_pin)
    destination = Path(destination)
    if (not destination.is_absolute() or destination.resolve() != destination
            or destination.exists() or destination.is_symlink() or not destination.parent.is_dir()):
        raise ValueError('Require new canonical private output directory')
    manifest = {'schema': OUTPUT, 'report_sha256': report_pin, 'report_file_sha256': raw_pin,
                'generator_sha256': figures.sha(Path(__file__).read_bytes()),
                'helper_sha256': figures.sha(Path(figures.__file__).read_bytes()),
                'evidence_class': report['evidence_class'], 'minimum_groups_per_batch': MIN_GROUPS,
                'reference_label_gate': 'all-scheduled-tasks-reference-annotated',
                'release_review_required': True, 'training_authorized': False, 'assets': {}}
    destination.mkdir(mode=0o700)
    try:
        for metric, values in data.items():
            path = destination / (metric + '.csv')
            with path.open('w', encoding='utf-8', newline='') as out:
                writer = csv.DictWriter(out, fieldnames=['label', 'value', 'status',
                    'numerator', 'denominator', 'sample_count'], lineterminator='\n')
                writer.writeheader()
                writer.writerows(values)
            graphic = destination / (metric + '.svg')
            graphic.write_bytes(svg(metric, values, report['evidence_class']))
            for asset in (path, graphic):
                manifest['assets'][asset.name] = figures.sha(asset.read_bytes())
        (destination / 'manifest.json').write_text(
            json.dumps(manifest, sort_keys=True, indent=2)+'\n', encoding='utf-8')
    except BaseException:
        shutil.rmtree(destination)
        raise
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--report-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = build(args.report, args.output, report_pin=args.report_sha256)
    print(json.dumps({'assets': len(result['assets']), 'release_review_required': True}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
