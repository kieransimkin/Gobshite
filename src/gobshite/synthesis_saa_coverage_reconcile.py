"""Reconcile frozen reference acquisition plans with actual private artifacts.

Only complete, validated reference annotations contribute realised coverage.
Declared regional labels and group independence remain unverified. No download,
model inference, automatic reacquisition or training occurs.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from . import synthesis_saa_batch as batch
from . import synthesis_saa_coverage_plan as planner
from . import synthesis_saa_osf as osf
from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

SCHEMA = 'gobshite.saa-realised-coverage.v1'


def outcomes(report, expected_ids):
    rows = report['private_outcomes']
    if not isinstance(rows, list) or any(
            not isinstance(r, dict) or not isinstance(r.get('id'), str)
            or not isinstance(r.get('status'), str) for r in rows):
        raise ValueError('Invalid outcome rows')
    result = {r['id']: r['status'] for r in rows}
    if (len(result) != len(rows) or set(result) != set(expected_ids)
            or report['status_counts'] != dict(Counter(result.values()))
            or report['candidate_count'] != len(rows)):
        raise ValueError('Outcome inventory or counts differ')
    return result


def acquisition_artifacts(directory, resolved, *, acquisition_pin):
    directory = saa.local(directory, True)
    if qual.local_json(directory/'acquisition.json') != resolved:
        raise ValueError('Acquisition selection differs from resolved choice')
    report = qual.local_json(directory/'report.json')
    if (q.digest(report) != q.sha(acquisition_pin) or report.get('schema') != osf.REPORT
            or report.get('selection_sha256') != q.digest(resolved)
            or report.get('training_authorized') is not False):
        raise ValueError('Acquisition report differs from frozen selection')
    specs = {r['id']: r for r in osf.validate(resolved)}
    acquired = outcomes(report, specs)
    ids = {k for k,v in acquired.items() if v == 'acquired'}
    if report['acquired_count'] != len(ids):
        raise ValueError('Acquired count differs')
    receipts = {r['id']: r for r in report['private_outcomes']}
    for ident in ids:
        expected = [specs[ident]['audio']]
        if specs[ident]['transcription'] is not None:
            expected.append(specs[ident]['transcription'])
        files = receipts[ident].get('files')
        if not isinstance(files, list) or len(files) != len(expected):
            raise ValueError('Acquisition file receipts differ from publisher pins')
        for spec, receipt in zip(expected, files):
            osf.validate_receipt(spec, receipt)
    # Check retained original download bytes, even if local preparation failed.
    for ident in ids:
        for field, stem in (('audio','original'),('transcription','transcription')):
            spec = specs[ident][field]
            if spec is None:
                continue
            path = directory/'downloads'/ident/(stem+'.'+spec['format'])
            raw = saa.read(saa.local(path), spec['size'])
            if len(raw) != spec['size'] or saa.digest(raw) != spec['sha256']:
                raise ValueError('Downloaded source differs from publisher pin')
    if not ids:
        if report['selected_count'] != 0 or report['preparation_report_sha256'] is not None:
            raise ValueError('Unexpected preparation without acquisition')
        return acquired, {}, None, None
    bundle = saa.local(directory/'reference-bundle', True)
    root = saa.local(bundle/'archive', True)
    prep = qual.local_json(bundle/'report.json')
    if (prep.get('schema') != batch.REPORT
            or q.digest(prep) != report['preparation_report_sha256']
            or prep.get('training_authorized') is not False):
        raise ValueError('Preparation report differs from acquisition receipt')
    candidates = qual.local_json(bundle/'candidates.json')
    conversions = qual.local_json(bundle/'conversions.json')
    if (q.digest(candidates) != prep['input_sha256']
            or q.digest(conversions) != prep['conversion_records_sha256']
            or not isinstance(conversions, list)):
        raise ValueError('Preparation inputs or conversion records differ')
    expected_candidates = {'schema': batch.SCHEMA,
                           'rights_acknowledgement': resolved['rights_acknowledgement'],
                           'items': [{'id': row['id'],
                                      'source_audio': row['id']+'/original.'+row['audio']['format'],
                                      'transcription': row['id']+'/transcription.txt' if row['transcription'] else None,
                                      'source_group_sha256': row['source_group_sha256']}
                                     for row in resolved['items'] if row['id'] in ids]}
    if candidates != expected_candidates:
        raise ValueError('Preparation candidates differ from downloaded inventory')
    prepared_status = outcomes(prep, ids)
    selected = {k for k,v in prepared_status.items() if v == 'selected'}
    if (prep['selected_count'] != len(selected) or report['selected_count'] != len(selected)
            or len(conversions) != len(selected)):
        raise ValueError('Prepared count differs')
    if not selected:
        if prep['prepared_sha256'] is not None or prep['selection_sha256'] is not None:
            raise ValueError('Unexpected empty preparation pins')
        return acquired, prepared_status, root, None
    selection = qual.local_json(bundle/'selection.json')
    prepared = qual.local_json(bundle/'prepared.json')
    if (q.digest(selection) != prep['selection_sha256']
            or q.digest(prepared) != prep['prepared_sha256']
            or selection['rights_acknowledgement'] != resolved['rights_acknowledgement']
            or saa.prepare(root, selection) != prepared
            or {r['id'] for r in prepared['items']} != selected):
        raise ValueError('Prepared inventory differs from frozen preparation')
    for item, conversion in zip(prepared['items'], conversions):
        if q.digest(conversion) != item['conversion_evidence_sha256']:
            raise ValueError('Prepared conversion evidence differs')
        spec = specs[item['id']]
        if (item['source_group_sha256'] != spec['source_group_sha256']
                or item['source_audio_sha256'] != spec['audio']['sha256']
                or item['transcription_sha256'] != (spec['transcription']['sha256']
                                                   if spec['transcription'] else None)):
            raise ValueError('Prepared item differs from resolved source')
    for key in ('source_group_sha256','source_audio_sha256','pcm_sha256'):
        if len({q.sha(row[key]) for row in prepared['items']}) != len(selected):
            raise ValueError('Repeated prepared identity')
    return acquired, prepared_status, root, prepared


def reconcile(catalogues, reviewed, plan, resolved, directory, annotations, *,
              plan_pin, resolved_pin, acquisition_pin, evidence_class):
    if evidence_class not in ('synthetic','independently-annotated-reported'):
        raise ValueError('Require explicit evidence class')
    check = planner.verify_resolved(catalogues, reviewed, plan, resolved,
                                    plan_pin=plan_pin, resolved_pin=resolved_pin)
    if not check['within_budget']:
        raise ValueError('Resolved acquisition exceeded original planning budget')
    projection, _ = planner.plan_selection(catalogues, reviewed, plan, plan_pin=plan_pin)
    acquired, prep_status, root, prepared = acquisition_artifacts(
        directory, resolved, acquisition_pin=acquisition_pin)
    original = {r['id']: r for r in prepared['items']} if prepared else {}
    if not isinstance(annotations, list) or len(annotations) > 2:
        raise ValueError('Supply zero, one or two reference manifests')
    covered_ids, labels, annotation_pins = set(), {}, []
    for subset, doc, pin in annotations:
        if (not prepared or q.digest(doc) != q.sha(pin)
                or subset['schema'] != prepared['schema']
                or doc.get('evidence_class') != evidence_class):
            raise ValueError('Reference differs from frozen evidence class or inventory')
        saa.task_index(subset)
        ids = {r['id'] for r in subset['items']}
        if covered_ids & ids or any(original.get(r['id']) != r for r in subset['items']):
            raise ValueError('Unknown, changed or overlapping reference subset')
        covered_ids |= ids
        ready, _ = saa.annotations(subset, doc)
        for item in subset['items']:
            saa.recheck(root, item)
        for item, row in ready:
            labels[(item['id'],row['family'])] = row['reference']
        annotation_pins.append({'prepared_sha256':q.digest(subset),'annotations_sha256':pin})
    rows = {r['id']: r for r in reviewed['items']}
    regional = Counter()
    pronunciation = Counter()
    dispositions = []
    identities = []
    resolved_by_id = {r['id']: r for r in resolved['items']}
    usable_groups, retained_groups = set(), set()
    for ident in projection['selected_ids']:
        row = rows[ident]
        group = row['source_group_sha256']
        status = acquired[ident]
        available = {f:label for (i,f),label in labels.items() if i == ident}
        usable = {f for f,label in available.items() if label in ('a','b')}
        if ident in original:
            retained_groups.add(group)
        if usable:
            usable_groups.add(group)
            if row['region'] is not None:
                regional[row['region']] += 1
            for f in usable:
                if f in plan['pronunciation_targets']:
                    pronunciation[f] += 1
        if status == 'acquired':
            spec = resolved_by_id[ident]
            item = original.get(ident)
            identities.append({'source_group_sha256':group,
                               'audio_id':spec['audio']['file_id'],
                               'source_audio_sha256':spec['audio']['sha256'],
                               'pcm_sha256':item['pcm_sha256'] if item else None,
                               'retained':item is not None,
                               'credited_region':row['region'] if usable else None,
                               'credited_families':sorted(usable & set(plan['pronunciation_targets'])),
                               'usable_contrast':bool(usable)})
        dispositions.append({'id':ident,'acquisition_status':status,
                             'preparation_status':prep_status.get(ident),
                             'reference_complete':ident in covered_ids,
                             'annotated_families':len(available),
                             'usable_contrast_families':len(usable)})
    def summarize(key, additions):
        result = {}
        for label, target in plan[key].items():
            proposed = projection['regional_coverage' if key == 'regional_targets'
                                  else 'pronunciation_coverage'][label]['planned_additions']
            actual = additions[label]
            result[label] = {'declared_initial':target['have'],'target':target['target'],
                             'planned_additions':proposed,'realised_additions':actual,
                             'remaining_deficit':max(0,target['target']-target['have']-actual)}
        return result
    regions = summarize('regional_targets', regional)
    phones = summarize('pronunciation_targets', pronunciation)
    return {'schema':SCHEMA,'plan_sha256':plan_pin,'resolved_selection_sha256':resolved_pin,
            'acquisition_report_sha256':acquisition_pin,'reference_pins':annotation_pins,
            'evidence_class':evidence_class,'planned_count':len(dispositions),
            'acquired_count':sum(v=='acquired' for v in acquired.values()),
            'prepared_count':len(original),'reference_complete_count':len(covered_ids),
            'reference_inventory_complete':len(covered_ids)==len(original) and bool(original),
            'usable_contrast_group_count':len(usable_groups),
            'regional_coverage':regions,'pronunciation_coverage':phones,
            'private_outcomes':dispositions,
            'acquired_identities':identities,
            'retained_source_group_sha256s':sorted(retained_groups),
            'credited_source_group_sha256s':sorted(usable_groups),
            'proposed_next_baselines':{
                'regional_targets':{k:{'have':v['declared_initial']+v['realised_additions'],
                                      'target':v['target']} for k,v in regions.items()},
                'pronunciation_targets':{k:{'have':v['declared_initial']+v['realised_additions'],
                                            'target':v['target']} for k,v in phones.items()}},
            'regional_labels_verified':False,'speaker_independence_verified':False,
            'rights_verified':False,'training_authorized':False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--catalogues', nargs='+', type=Path, required=True)
    for name in ('reviewed','plan','resolved','acquisition','output'):
        p.add_argument('--'+name,type=Path,required=True)
    for name in ('plan','resolved','acquisition'):
        p.add_argument('--'+name+'-sha256',required=True)
    p.add_argument('--evidence-class',choices=('synthetic','independently-annotated-reported'),required=True)
    p.add_argument('--reference', action='append', nargs=3, default=[],
                   metavar=('PREPARED','ANNOTATIONS','ANNOTATIONS_SHA256'))
    args = p.parse_args()
    directory = saa.local(args.acquisition, True)
    if args.output.resolve().is_relative_to(directory):
        raise ValueError('Keep reconciliation outside acquisition inputs')
    refs = [(qual.local_json(Path(a)),qual.local_json(Path(b)),c) for a,b,c in args.reference]
    result = reconcile([qual.local_json(x) for x in args.catalogues],qual.local_json(args.reviewed),
                       qual.local_json(args.plan),qual.local_json(args.resolved),directory,refs,
                       plan_pin=args.plan_sha256,resolved_pin=args.resolved_sha256,
                       acquisition_pin=args.acquisition_sha256,evidence_class=args.evidence_class)
    saa.write_new(args.output,result)
    print(json.dumps({k:result[k] for k in ('planned_count','acquired_count','prepared_count',
          'reference_complete_count','usable_contrast_group_count','training_authorized')} |
          {'report_sha256':q.digest(result)},sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
