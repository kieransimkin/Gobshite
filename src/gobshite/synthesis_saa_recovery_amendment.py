"""Validate local recovery artifacts and append independently reviewed credit.

A recovery amendment is an event after the original acquisition, never
a replacement for its historical baseline. No acquisition or training.
"""
import argparse
import copy
import json
from pathlib import Path

from . import synthesis_saa_batch as batch
from . import synthesis_saa_coverage_ledger as ledger
from . import synthesis_saa_coverage_reconcile as reconcile
from . import synthesis_saa_recovery as recovery
from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual


def build(history, original_pin, directory, resolved, reviewed, plan, recovered,
          annotations, *, history_pin, recovery_pin, annotations_pin):
    ledger.validate_ledger(history, history_pin)
    q.sha(original_pin)
    origin = next((r['report'] for r in history['rounds']
                   if r['report_sha256']==original_pin), None)
    if origin is None or origin.get('schema')!=reconcile.SCHEMA:
        raise ValueError('Require original acquisition reconciliation in history')
    if (q.digest(plan)!=origin['plan_sha256'] or q.digest(reviewed)!=plan['review_sha256']
            or q.digest(resolved)!=origin['resolved_selection_sha256']):
        raise ValueError('Original planning evidence differs')
    directory, recovered = saa.local(directory,True), saa.local(recovered,True)
    if directory.is_relative_to(recovered) or recovered.is_relative_to(directory):
        raise ValueError('Keep recovery separate from original acquisition')
    diagnostics, local, _, previous = recovery.diagnose(
        directory,resolved,acquisition_pin=origin['acquisition_report_sha256'],
        resolved_pin=origin['resolved_selection_sha256'])
    receipt = qual.local_json(recovered/'recovery.json')
    if (q.digest(receipt)!=q.sha(recovery_pin) or receipt.get('schema')!=recovery.RECOVERY
            or receipt['acquisition_report_sha256']!=origin['acquisition_report_sha256']
            or receipt['resolved_selection_sha256']!=origin['resolved_selection_sha256']
            or receipt['diagnostics_sha256']!=q.digest(diagnostics)
            or qual.local_json(recovered/'diagnostics.json')!=diagnostics
            or receipt.get('training_authorized') is not False or local is None):
        raise ValueError('Recovery receipt differs from original acquisition')
    bundle = saa.local(recovered/'reference-bundle',True)
    root = saa.local(bundle/'archive',True)
    prep = qual.local_json(bundle/'report.json')
    selection = qual.local_json(bundle/'selection.json')
    prepared = qual.local_json(bundle/'prepared.json')
    conversions = qual.local_json(bundle/'conversions.json')
    if (prep.get('schema')!=batch.REPORT or prep.get('training_authorized') is not False
            or q.digest(prep)!=receipt['preparation_report_sha256']
            or q.digest(local)!=prep['input_sha256']
            or qual.local_json(bundle/'candidates.json')!=local
            or q.digest(selection)!=prep['selection_sha256']
            or q.digest(prepared)!=prep['prepared_sha256']
            or q.digest(conversions)!=prep['conversion_records_sha256']
            or selection['rights_acknowledgement']!=resolved['rights_acknowledgement']
            or saa.prepare(root,selection)!=prepared
            or len(conversions)!=len(prepared['items'])):
        raise ValueError('Recovery preparation differs from receipt')
    outcomes = reconcile.outcomes(prep,[r['id'] for r in local['items']])
    selected = {k for k,v in outcomes.items() if v=='selected'}
    if (selected!={r['id'] for r in prepared['items']}
            or prep['selected_count']!=len(selected) or receipt['prepared_count']!=len(selected)):
        raise ValueError('Recovery selected inventory differs')
    specs = {r['id']:r for r in resolved['items']}
    reviews = {r['id']:r for r in reviewed['items']}
    prior = {k:{r[k] for r in previous['items']} if previous else set()
             for k in ('source_group_sha256','source_audio_sha256','pcm_sha256')}
    eligible, overlaps = [], []
    for item, conversion in zip(prepared['items'],conversions):
        spec = specs[item['id']]
        if (q.digest(conversion)!=item['conversion_evidence_sha256']
                or item['source_group_sha256']!=spec['source_group_sha256']
                or item['source_audio_sha256']!=spec['audio']['sha256']
                or item['transcription_sha256']!=(spec['transcription']['sha256']
                                                 if spec['transcription'] else None)):
            raise ValueError('Recovered source differs from publisher pins')
        matches = [k for k in prior if item[k] in prior[k]]
        if matches:
            overlaps.append({'id':item['id'],'identities':matches})
        else:
            eligible.append(item['id'])
        for key in prior:
            prior[key].add(item[key])
    if (eligible!=receipt['private_nonoverlapping_ids']
            or overlaps!=receipt['private_overlaps']
            or len(eligible)!=receipt['nonoverlapping_candidate_count']):
        raise ValueError('Recovered overlap inventory differs')
    inventory = recovery.annotation_inventory(root,selection,prepared,eligible)
    if (receipt.get('annotation_prepared_sha256')!=q.digest(inventory)
            or qual.local_json(recovered/'annotation-prepared.json')!=inventory):
        raise ValueError('Eligible annotation inventory differs; regenerate recovery bundle')
    if q.digest(annotations)!=q.sha(annotations_pin) or annotations.get('evidence_class')!=history['evidence_class']:
        raise ValueError('Require pinned annotations in ledger evidence class')
    ready,_ = saa.annotations(inventory,annotations)
    labels = {}
    for item,row in ready:
        if row['reference'] in ('a','b'):
            labels.setdefault(item['id'],set()).add(row['family'])
    rows = []
    baseline = copy.deepcopy(history['baselines'])
    for item in prepared['items']:
        if item['id'] not in eligible:
            continue
        spec, review = specs[item['id']],reviews[item['id']]
        if (review['source_group_sha256']!=item['source_group_sha256']
                or review['audio_id']!=spec['audio']['file_id']):
            raise ValueError('Recovered identity differs from frozen review')
        usable = labels.get(item['id'],set())
        region = review['region'] if usable else None
        families = sorted(usable & set(baseline['pronunciation_targets']))
        if region is not None:
            baseline['regional_targets'][region]['have'] += 1
        for family in families:
            baseline['pronunciation_targets'][family]['have'] += 1
        rows.append({'source_group_sha256':item['source_group_sha256'],
                     'audio_id':spec['audio']['file_id'],
                     'source_audio_sha256':item['source_audio_sha256'],
                     'pcm_sha256':item['pcm_sha256'],'credited_region':region,
                     'credited_families':families,'usable_contrast':bool(usable)})
    result = {'schema':ledger.AMENDMENT,'original_report_sha256':original_pin,
              'recovery_sha256':recovery_pin,'prepared_sha256':q.digest(inventory),
              'annotations_sha256':annotations_pin,'evidence_class':history['evidence_class'],
              'recovered_identities':rows,'proposed_next_baselines':baseline,
              'training_authorized':False}
    # Reject repeats and cross-round PCM overlaps before emitting a receipt.
    updated = ledger.replay(history['genesis'],
                            [(r['report'],r['report_sha256']) for r in history['rounds']]
                            + [(result,q.digest(result))],genesis_pin=history['genesis_sha256'])
    return result,updated


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('ledger','acquisition','resolved','reviewed','plan','recovery','annotations','output'):
        p.add_argument('--'+name,type=Path,required=True)
    for name in ('ledger','original','recovery','annotations'):
        p.add_argument('--'+name+'-sha256',required=True)
    args=p.parse_args()
    for source in (args.acquisition,args.recovery):
        if args.output.resolve().is_relative_to(source.resolve()):
            raise ValueError('Keep amendment outside original artifacts')
    result,updated=build(qual.local_json(args.ledger),args.original_sha256,args.acquisition,
                         qual.local_json(args.resolved),qual.local_json(args.reviewed),
                         qual.local_json(args.plan),args.recovery,qual.local_json(args.annotations),
                         history_pin=args.ledger_sha256,recovery_pin=args.recovery_sha256,
                         annotations_pin=args.annotations_sha256)
    saa.write_new(args.output,result)
    print(json.dumps({'amendment_sha256':q.digest(result),'next_ledger_sha256':q.digest(updated),
                      'recovered_count':len(result['recovered_identities']),
                      'training_authorized':False},sort_keys=True))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
