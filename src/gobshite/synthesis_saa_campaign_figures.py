"""Deterministic private campaign figures from a pinned, replayed SAA ledger.

Counts are recording-group events, not population estimates or training yield.
No private identities are emitted in the aggregate tables.
"""
import argparse
from collections import Counter
import csv
import hashlib
from html import escape
import math
from textwrap import wrap
import json
from pathlib import Path
import shutil

from . import synthesis_saa_coverage_ledger as ledger
from . import synthesis_saa_coverage_reconcile as reconcile
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual
from . import synthesis_saa_reference as saa

SCHEMA = 'gobshite.saa-campaign-figures.v1'
MIN_GROUPS = 3


def metrics(data, pin):
    ledger.validate_ledger(data,pin)
    totals = Counter()
    history = []
    planned = {k:Counter() for k in ledger.DIMENSIONS}
    for i, event in enumerate(data['rounds'],1):
        report = event['report']
        if report['schema'] == reconcile.SCHEMA:
            totals['planned'] += report['planned_count']
            totals['acquired'] += report['acquired_count']
            totals['initially_prepared'] += report['prepared_count']
            totals['usable'] += report['usable_contrast_group_count']
            for dimension,coverage in zip(ledger.DIMENSIONS,ledger.COVERAGE):
                for label, row in report[coverage].items():
                    # The ledger validates realised arithmetic, not projected counts.
                    value = row['planned_additions']
                    if type(value) is not int or not 0 <= value <= report['planned_count']:
                        raise ValueError('Invalid projected coverage count')
                    planned[dimension][label] += value
            kind = 'collection'
        elif report['schema'] == ledger.AMENDMENT:
            recovered = report['recovered_identities']
            totals['recovered'] += len(recovered)
            totals['usable'] += sum(r['usable_contrast'] for r in recovered)
            kind = 'recovery'
        else:
            raise ValueError('Unknown ledger event')
        prepared = totals['initially_prepared'] + totals['recovered']
        if not 0 <= totals['usable'] <= prepared <= totals['acquired'] <= totals['planned']:
            raise ValueError('Invalid cumulative recording counts')
        history.append({'event':i,'kind':kind,'planned':totals['planned'],
                        'acquired':totals['acquired'],'initially_prepared':totals['initially_prepared'],
                        'recovered':totals['recovered'],'prepared':prepared,'usable':totals['usable']})
    # Private staging gate only: complementary cells may reveal small counts.
    # Release review must check differencing across all assets and snapshots.
    enough = totals['acquired'] >= MIN_GROUPS
    def row(label, numerator, denominator):
        if not enough or (denominator and denominator < MIN_GROUPS):
            return {'label':label,'numerator':None,'denominator':None,
                    'percent':None,'status':'withheld-small-denominator'}
        return {'label':label,'numerator':numerator,'denominator':denominator,
                'percent':100*numerator/denominator if denominator else None,
                'status':'available' if denominator else 'unavailable'}
    efficiency = [
        row('Acquired / planned',totals['acquired'],totals['planned']),
        row('Initially prepared / acquired',totals['initially_prepared'],totals['acquired']),
        row('Recovered / initially unprepared',totals['recovered'],
            totals['acquired']-totals['initially_prepared']),
        row('Prepared after recovery / acquired',
            totals['initially_prepared']+totals['recovered'],totals['acquired']),
        row('Usable contrast groups / acquired',totals['usable'],totals['acquired'])]
    coverage = []
    for dimension in ledger.DIMENSIONS:
        for label, current in sorted(data['baselines'][dimension].items()):
            initial = data['genesis'][dimension][label]['have']
            realised = current['have']-initial
            if realised < 0:
                raise ValueError('Coverage declined below genesis')
            target = current['target']
            # The genesis counts may not correspond to retained group identities.
            # Withhold any label with fewer than MIN_GROUPS credited additions.
            visible = enough and realised >= MIN_GROUPS
            coverage.append({'dimension':dimension,'label':label,
                             'declared_initial':initial if visible else None,
                             'planned_additions':planned[dimension][label] if visible else None,
                             'realised_additions':realised if visible else None,
                             'target':target if visible else None,
                             'remaining_deficit':max(0,target-current['have']) if visible else None,
                             'status':'available' if visible else 'withheld-small-denominator'})
    # Intermediate history is suppressed until the acquisition threshold is met.
    for event in history:
        if event['acquired'] < MIN_GROUPS:
            for key in ('planned','acquired','initially_prepared','recovered','prepared','usable'):
                event[key] = None
            event['status']='withheld-small-denominator'
        else:
            event['status']='available'
    return efficiency, coverage, history


def graphic(title, subtitle, evidence, rows, series, *, percent=False):
    """Zero-based grouped horizontal bars. Missing values have no geometry."""
    width,left,right = 1400,580,1130
    labels = [wrap(r['label'], width=36, break_on_hyphens=False) or [''] for r in rows]
    heights = [max(24*len(series),18*len(lines))+18 for lines in labels]
    height = 145+(sum(heights) if heights else 24*len(series)+18)
    for r in rows:
        for key,_,_ in series:
            value = r[key]
            if value is None:
                continue
            if (type(value) not in (int,float) or not math.isfinite(value)
                    or value<0 or (percent and value>100)
                    or (not percent and type(value) is not int)):
                raise ValueError('Invalid figure value')
    max_value = max((r[k] for r in rows for k,_,_ in series
                     if r[k] is not None),default=0)
    ceiling = 100 if percent else max(1,max_value)
    e = lambda s:escape(str(s),quote=True)
    chunks = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
              f'<title id="title">{e(title)}</title>',
              f'<desc id="desc">{e(subtitle)}. Private descriptive graphic; not a population estimate.</desc>',
              f'<rect width="{width}" height="{height}" fill="white"/>',
              '<g font-family="Arial, sans-serif" font-size="14" fill="#172b3a">',
              f'<text x="20" y="28" font-size="22" font-weight="bold">{e(title)}</text>',
              f'<text x="20" y="50">{e(evidence.upper())} | PRIVATE STAGING | {e(subtitle)}</text>']
    for j in range(5):
        x = left+(right-left)*j/4
        chunks.extend([f'<path d="M{x:g} 85V{height-35}" stroke="#d6dee6"/>',
                       f'<text x="{x:g}" y="78" text-anchor="middle">{ceiling*j/4:.4g}</text>'])
    y=90
    for r,lines,row_height in zip(rows,labels,heights):
        top = y
        for i,line in enumerate(lines):
            chunks.append(f'<text x="{left-12}" y="{y+15+i*18}" text-anchor="end">{e(line)}</text>')
        for k,name,color in series:
            value=r[k]
            if value is None:
                missing = 'WITHHELD' if r.get('status')=='withheld-small-denominator' else 'N/A'
                chunks.append(f'<text x="{left+4}" y="{y+15}">{e(name)}: {missing}</text>')
            else:
                bar=(right-left)*value/ceiling
                chunks.append(f'<rect x="{left}" y="{y}" width="{bar:.4f}" height="17" fill="{color}"/>')
                formatted = f'{value:.5g}' if percent else str(value)
                chunks.append(f'<text x="{right+12}" y="{y+15}">{e(name)}: {formatted}</text>')
            y+=24
        y=top+row_height
    if not rows:
        chunks.append('<text x="20" y="110">No collection events recorded.</text>')
    chunks.extend([f'<text x="20" y="{height-12}">Descriptive only; no uncertainty estimate. Release review required.</text>',
                   '</g></svg>'])
    return ('\n'.join(chunks)+'\n').encode()


def build(path,output,*,ledger_pin):
    path=saa.local(path)
    raw=saa.read(path,qual.MAX_BYTES)
    data=json.loads(raw)
    efficiency,coverage,history=metrics(data,ledger_pin)
    output=Path(output)
    if (not output.is_absolute() or output.resolve()!=output or output.exists()
            or output.is_symlink() or not output.parent.is_dir()):
        raise ValueError('Require new canonical private output directory')
    coverage_rows=[{**r,'label':r['dimension'].replace('_targets','')+' / '+r['label']}
                   for r in coverage]
    history_rows=[{**r,'label':f'{r["event"]}: {r["kind"]}'} for r in history]
    assets=[
        ('acquisition-efficiency',efficiency,efficiency,
         ['label','numerator','denominator','percent','status'],
         'Acquisition and recovery efficiency','Percent; exact denominators in CSV',
         [('percent','%', '#31799a')]),
        ('reference-coverage',coverage,coverage_rows,
         ['dimension','label','declared_initial','planned_additions','realised_additions',
          'target','remaining_deficit','status'],
         'Planned versus realised reference coverage','Group additions and target deficits',
         [('planned_additions','planned','#65758b'),('realised_additions','realised','#087f8c'),
          ('remaining_deficit','deficit','#b87527')]),
        ('campaign-history',history,history_rows,
         ['event','kind','planned','acquired','initially_prepared','recovered','prepared','usable','status'],
         'Cumulative campaign counts','Ordered events, not elapsed time',
         [('planned','planned','#65758b'),('acquired','acquired','#31799a'),
          ('prepared','prepared','#087f8c'),('usable','usable','#6b528c')])]
    manifest={'schema':SCHEMA,'ledger_sha256':ledger_pin,
              'ledger_file_sha256':hashlib.sha256(raw).hexdigest(),
              'generator_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'ledger_validator_sha256':hashlib.sha256(Path(ledger.__file__).read_bytes()).hexdigest(),
              'evidence_class':data['evidence_class'],'minimum_groups':MIN_GROUPS,
              'release_review_required':True,'training_authorized':False,'assets':{}}
    output.mkdir(mode=0o700)
    try:
        for name,table,plot,fields,title,subtitle,series in assets:
            csv_path=output/(name+'.csv')
            with csv_path.open('x',encoding='utf-8',newline='') as out:
                writer=csv.DictWriter(out,fieldnames=fields,lineterminator='\n')
                writer.writeheader()
                writer.writerows(table)
            svg_path=output/(name+'.svg')
            svg_path.write_bytes(graphic(title,subtitle,data['evidence_class'],plot,series,
                                         percent=name=='acquisition-efficiency'))
            for asset in (csv_path,svg_path):
                manifest['assets'][asset.name]=hashlib.sha256(asset.read_bytes()).hexdigest()
        saa.write_new(output/'manifest.json',manifest)
    except BaseException:
        shutil.rmtree(output)
        raise
    return manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ledger',type=Path,required=True)
    p.add_argument('--ledger-sha256',required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    result=build(args.ledger,args.output,ledger_pin=args.ledger_sha256)
    print(json.dumps({'assets':len(result['assets']),'manifest_sha256':q.digest(result),
                      'release_review_required':True},sort_keys=True))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
