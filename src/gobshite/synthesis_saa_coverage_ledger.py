"""Replay pinned collection rounds and propose a deduplicated next acquisition.

Private, offline, append-by-replay snapshots. The ledger checks artifact
consistency and declared identities, not consent or actual speaker identity.
"""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import shutil

from . import synthesis_saa_coverage_plan as planner
from . import synthesis_saa_coverage_reconcile as reconcile
from . import synthesis_saa_osf as osf
from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

GENESIS = 'gobshite.saa-coverage-ledger-genesis.v1'
LEDGER = 'gobshite.saa-coverage-ledger.v1'
NEXT = 'gobshite.saa-coverage-next-round.v1'
PREFLIGHT = 'gobshite.saa-coverage-ledger-preflight.v1'
AMENDMENT = 'gobshite.saa-coverage-recovery-amendment.v1'
MAX_ROUNDS = 64
MAX_PRIOR = 4096
DIMENSIONS = ('regional_targets','pronunciation_targets')
IDENTITIES = ('source_group_sha256','audio_id','source_audio_sha256','pcm_sha256')
COVERAGE = ('regional_coverage','pronunciation_coverage')


def validate_identity(key, value):
    if key == 'audio_id':
        if not isinstance(value,str) or not osf.FILE_ID.fullmatch(value):
            raise ValueError('Invalid storage identity')
        return value
    return q.sha(value)


def genesis_state(genesis, pin):
    if (not isinstance(genesis,dict) or set(genesis) != {'schema','evidence_class',
            'baseline_evidence_sha256','prior_identities',*DIMENSIONS}
            or genesis['schema'] != GENESIS or q.digest(genesis) != q.sha(pin)
            or genesis['evidence_class'] not in ('synthetic','independently-annotated-reported')):
        raise ValueError('Require pinned ledger genesis')
    q.sha(genesis['baseline_evidence_sha256'])
    planner.targets(genesis['regional_targets'])
    planner.targets(genesis['pronunciation_targets'], allowed=qual.PASSAGE_FAMILIES)
    prior = genesis['prior_identities']
    if not isinstance(prior,dict) or set(prior) != set(IDENTITIES):
        raise ValueError('Require explicit baseline identity inventory')
    seen = {}
    for key, values in prior.items():
        if not isinstance(values,list) or len(values)>MAX_PRIOR:
            raise ValueError('Invalid baseline identity inventory')
        seen[key] = {validate_identity(key,v) for v in values}
        if len(seen[key]) != len(values):
            raise ValueError('Repeated baseline identity')
    return copy.deepcopy({k:genesis[k] for k in DIMENSIONS}), seen


def apply(report, pin, baseline, seen, evidence_class):
    if (not isinstance(report,dict) or report.get('schema') != reconcile.SCHEMA
            or q.digest(report) != q.sha(pin)
            or report.get('evidence_class') != evidence_class
            or report.get('training_authorized') is not False
            or any(report.get(k) is not False for k in
                   ('rights_verified','regional_labels_verified','speaker_independence_verified'))):
        raise ValueError('Require pinned reconciliation in ledger evidence class')
    for key in ('plan_sha256','resolved_selection_sha256','acquisition_report_sha256'):
        q.sha(report[key])
    prepared = planner.bounded(report['prepared_count'],0,saa.MAX_ITEMS)
    acquired = planner.bounded(report['acquired_count'],prepared,saa.MAX_ITEMS)
    planner.bounded(report['planned_count'],acquired,saa.MAX_ITEMS)
    if report['reference_complete_count'] != prepared:
        raise ValueError('Finish all retained reference reviews before closing a round')
    if report['reference_inventory_complete'] is not bool(prepared):
        raise ValueError('Reference completeness flag differs')
    identities = report.get('acquired_identities')
    if not isinstance(identities,list) or len(identities) != acquired:
        raise ValueError('Regenerate reconciliation with per-group identities')
    added = {k:set() for k in IDENTITIES}
    region_counts, family_counts = Counter(),Counter()
    retained, credited = set(),set()
    for row in identities:
        if (not isinstance(row,dict) or set(row) != {*IDENTITIES,'retained',
                'credited_region','credited_families','usable_contrast'}
                or type(row['retained']) is not bool or type(row['usable_contrast']) is not bool
                or row['retained'] != (row['pcm_sha256'] is not None)
                or (row['usable_contrast'] and not row['retained'])):
            raise ValueError('Invalid acquired identity evidence')
        for key in IDENTITIES:
            if key == 'pcm_sha256' and row[key] is None:
                continue
            value = validate_identity(key,row[key])
            if value in seen[key] or value in added[key]:
                raise ValueError('Previously acquired or repeated identity: '+key)
            added[key].add(value)
        group = row['source_group_sha256']
        if row['retained']:
            retained.add(group)
        if row['usable_contrast']:
            credited.add(group)
        region, families = row['credited_region'],row['credited_families']
        if (not isinstance(families,list) or any(not isinstance(f,str) or
                 f not in baseline['pronunciation_targets'] for f in families)
                or len(set(families)) != len(families)
                or (region is not None and (not isinstance(region,str)
                    or region not in baseline['regional_targets']))
                or (not row['usable_contrast'] and (region is not None or families))):
            raise ValueError('Invalid per-group coverage credit')
        if region is not None:
            region_counts[region] += 1
        family_counts.update(families)
    if (len(retained) != prepared or len(credited) != report['usable_contrast_group_count']
            or sorted(retained) != report['retained_source_group_sha256s']
            or sorted(credited) != report['credited_source_group_sha256s']):
        raise ValueError('Group totals differ from acquired identity evidence')
    for dimension, coverage, counts in zip(DIMENSIONS,COVERAGE,(region_counts,family_counts)):
        observations = report[coverage]
        if set(observations) != set(baseline[dimension]):
            raise ValueError('Round coverage labels differ from ledger')
        for label, target in baseline[dimension].items():
            value = observations[label]
            if (value['declared_initial'] != target['have'] or value['target'] != target['target']
                    or value['realised_additions'] != counts[label]
                    or value['remaining_deficit'] != max(0,target['target']-target['have']-counts[label])):
                raise ValueError('Round baseline or credit differs from ledger')
            target['have'] += counts[label]
    if report['proposed_next_baselines'] != baseline:
        raise ValueError('Next baseline differs from recomputed credit')
    for key in IDENTITIES:
        seen[key].update(added[key])


def apply_amendment(report, pin, baseline, seen, originals, promoted, evidence_class):
    if (q.digest(report) != q.sha(pin) or report.get('schema') != AMENDMENT
            or report.get('evidence_class') != evidence_class
            or report.get('training_authorized') is not False):
        raise ValueError('Require pinned recovery amendment in ledger evidence class')
    origin = originals.get(report['original_report_sha256'])
    if origin is None:
        raise ValueError('Recovery amendment requires an earlier original round')
    for key in ('recovery_sha256','annotations_sha256','prepared_sha256'):
        q.sha(report[key])
    old = {r['source_group_sha256']:r for r in origin['acquired_identities']}
    rows = report['recovered_identities']
    if not isinstance(rows,list) or not 1 <= len(rows) <= saa.MAX_ITEMS:
        raise ValueError('Require nonempty bounded recovery identities')
    counts = (Counter(),Counter())
    for row in rows:
        if not isinstance(row,dict) or set(row) != {*IDENTITIES,'credited_region',
                'credited_families','usable_contrast'}:
            raise ValueError('Invalid recovery identity')
        group = q.sha(row['source_group_sha256'])
        original = old.get(group)
        if (original is None or original['retained'] or group in promoted
                or any(row[k] != original[k] for k in IDENTITIES if k!='pcm_sha256')):
            raise ValueError('Recovery identity not an unprepared original or already promoted')
        pcm = q.sha(row['pcm_sha256'])
        if pcm in seen['pcm_sha256']:
            raise ValueError('Previously acquired or repeated identity: pcm_sha256')
        region,families = row['credited_region'],row['credited_families']
        if (type(row['usable_contrast']) is not bool
                or (region is not None and (not isinstance(region,str) or region not in baseline[DIMENSIONS[0]]))
                or not isinstance(families,list)
                or any(not isinstance(f,str) or f not in baseline[DIMENSIONS[1]] for f in families)
                or len(set(families)) != len(families)
                or (not row['usable_contrast'] and (region is not None or families))):
            raise ValueError('Invalid recovery coverage credit')
        if region is not None:
            counts[0][region] += 1
        counts[1].update(families)
        seen['pcm_sha256'].add(pcm)
        promoted.add(group)
    for dimension,count in zip(DIMENSIONS,counts):
        for label,value in baseline[dimension].items():
            value['have'] += count[label]
    if report['proposed_next_baselines'] != baseline:
        raise ValueError('Recovery baseline differs from recomputed credit')


def replay(genesis, reports, *, genesis_pin):
    baseline, seen = genesis_state(genesis,genesis_pin)
    if not isinstance(reports,list) or len(reports)>MAX_ROUNDS:
        raise ValueError('Require bounded ordered reconciliation history')
    pins, plans, acquisitions = set(),set(),set()
    originals, promoted = {},set()
    recovery_evidence = {k:set() for k in ('recovery_sha256','annotations_sha256','prepared_sha256')}
    rounds = []
    for report,pin in reports:
        if pin in pins:
            raise ValueError('Repeated collection round')
        if report.get('schema') == AMENDMENT:
            apply_amendment(report,pin,baseline,seen,originals,promoted,genesis['evidence_class'])
            for key, values in recovery_evidence.items():
                value = report[key]
                if value in values:
                    raise ValueError('Repeated recovery evidence: '+key)
                values.add(value)
        else:
            if report['plan_sha256'] in plans or report['acquisition_report_sha256'] in acquisitions:
                raise ValueError('Repeated collection round')
            apply(report,pin,baseline,seen,genesis['evidence_class'])
            plans.add(report['plan_sha256'])
            acquisitions.add(report['acquisition_report_sha256'])
            originals[pin] = report
        pins.add(pin)
        rounds.append({'report_sha256':pin,'report':copy.deepcopy(report)})
    return {'schema':LEDGER,'genesis_sha256':genesis_pin,'genesis':copy.deepcopy(genesis),
            'rounds':rounds,'round_count':len(rounds),'evidence_class':genesis['evidence_class'],
            'baselines':baseline,'seen_identities':{k:sorted(v) for k,v in seen.items()},
            'training_authorized':False}


def validate_ledger(ledger, pin):
    if (not isinstance(ledger,dict) or ledger.get('schema') != LEDGER
            or q.digest(ledger) != q.sha(pin)):
        raise ValueError('Require pinned ledger')
    reconstructed = replay(ledger['genesis'],
                           [(r['report'],r['report_sha256']) for r in ledger['rounds']],
                           genesis_pin=ledger['genesis_sha256'])
    if reconstructed != ledger:
        raise ValueError('Ledger differs from replayed history')
    return ledger


def next_round(ledger, catalogues, reviewed, template, *, ledger_pin, template_pin):
    validate_ledger(ledger,ledger_pin)
    # Template supplies policy and pins the input inventory; baseline counts
    # are inherited automatically, while campaign labels and targets stay fixed.
    planner.validate(catalogues,reviewed,template,template_pin)
    if any({name:v['target'] for name,v in template[k].items()} !=
           {name:v['target'] for name,v in ledger['baselines'][k].items()} for k in DIMENSIONS):
        raise ValueError('Next template must use ledger labels and targets')
    groups = set(ledger['seen_identities']['source_group_sha256'])
    audio_ids = set(ledger['seen_identities']['audio_id'])
    kept, blocked = [], []
    for row in reviewed['items']:
        reason = ('previously-acquired-group' if row['source_group_sha256'] in groups
                  else 'previously-acquired-storage-id' if row['audio_id'] in audio_ids else None)
        if reason:
            blocked.append({'id':row['id'],'status':reason})
        else:
            kept.append(copy.deepcopy(row))
    filtered = {**reviewed,'items':kept}
    plan = {**template, **copy.deepcopy(ledger['baselines']),
            'review_sha256':q.digest(filtered)}
    report, choice = (planner.plan_selection(catalogues,filtered,plan,plan_pin=q.digest(plan))
                      if kept else (None,None))
    result = {'schema':NEXT,'ledger_sha256':ledger_pin,'template_sha256':template_pin,
              'input_review_sha256':q.digest(reviewed),'filtered_review_sha256':q.digest(filtered),
              'next_plan_sha256':q.digest(plan) if kept else None,
              'proposal_report_sha256':q.digest(report) if report else None,
              'blocked_count':len(blocked),'eligible_count':len(kept),
              'selected_count':report['selected_count'] if report else 0,
              'private_blocked_outcomes':blocked,
              'training_authorized':False}
    return result,filtered,plan if kept else None,report,choice


def preflight(ledger,catalogues,reviewed,plan,resolved,*,ledger_pin,plan_pin,resolved_pin):
    validate_ledger(ledger,ledger_pin)
    if any(plan[k] != ledger['baselines'][k] for k in DIMENSIONS):
        raise ValueError('Next plan baseline differs from ledger')
    check = planner.verify_resolved(catalogues,reviewed,plan,resolved,
                                    plan_pin=plan_pin,resolved_pin=resolved_pin)
    seen = {k:set(v) for k,v in ledger['seen_identities'].items()}
    duplicates = []
    new_hashes = set()
    for row in resolved['items']:
        spec = row['audio']
        for key,value in (('source_group_sha256',row['source_group_sha256']),
                          ('audio_id',spec['file_id']),('source_audio_sha256',spec['sha256'])):
            if value in seen[key] or (key=='source_audio_sha256' and value in new_hashes):
                duplicates.append({'id':row['id'],'identity':key})
        new_hashes.add(spec['sha256'])
    return {'schema':PREFLIGHT,'ledger_sha256':ledger_pin,'plan_sha256':plan_pin,
            'resolved_selection_sha256':resolved_pin,'byte_check_sha256':q.digest(check),
            'within_budget':check['within_budget'],'duplicate_count':len(duplicates),
            'private_duplicates':duplicates,'ready':check['within_budget'] and not duplicates,
            'decoded_pcm_checked':False,'training_authorized':False}


def build_next(ledger,catalogues,reviewed,template,output,*,ledger_pin,template_pin):
    output = Path(output)
    if (not output.is_absolute() or output.resolve()!=output or output.exists()
            or output.is_symlink() or not output.parent.is_dir()):
        raise ValueError('Require new private next-round directory')
    result,filtered,plan,report,choice = next_round(
        ledger,catalogues,reviewed,template,ledger_pin=ledger_pin,template_pin=template_pin)
    output.mkdir(mode=0o700)
    try:
        saa.write_new(output/'next-round.json',result)
        saa.write_new(output/'reviewed.json',filtered)
        if plan is not None:
            saa.write_new(output/'plan.json',plan)
            saa.write_new(output/'report.json',report)
        if choice is not None:
            saa.write_new(output/'proposed-choice.json',choice)
    except BaseException:
        shutil.rmtree(output)
        raise
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command',required=True)
    ledger = sub.add_parser('replay')
    ledger.add_argument('--genesis',type=Path,required=True)
    ledger.add_argument('--genesis-sha256',required=True)
    ledger.add_argument('--round',action='append',nargs=2,default=[],metavar=('REPORT','SHA256'))
    ledger.add_argument('--output',type=Path,required=True)
    for command in ('next','preflight'):
        s = sub.add_parser(command)
        for name in ('ledger','reviewed','plan','output'):
            s.add_argument('--'+name,type=Path,required=True)
        s.add_argument('--catalogues',nargs='+',type=Path,required=True)
        for name in ('ledger','plan'):
            s.add_argument('--'+name+'-sha256',required=True)
        if command=='preflight':
            s.add_argument('--resolved',type=Path,required=True)
            s.add_argument('--resolved-sha256',required=True)
    args = p.parse_args()
    if args.command=='replay':
        result = replay(qual.local_json(args.genesis),
                        [(qual.local_json(Path(f)),pin) for f,pin in args.round],
                        genesis_pin=args.genesis_sha256)
        saa.write_new(args.output,result)
        print(json.dumps({'ledger_sha256':q.digest(result),'round_count':result['round_count']},
                         sort_keys=True))
        return 0
    data = qual.local_json(args.ledger)
    catalogues = [qual.local_json(f) for f in args.catalogues]
    reviewed,plan = qual.local_json(args.reviewed),qual.local_json(args.plan)
    if args.command=='next':
        result = build_next(data,catalogues,reviewed,plan,args.output,
                            ledger_pin=args.ledger_sha256,template_pin=args.plan_sha256)
        print(json.dumps({k:v for k,v in result.items() if k!='private_blocked_outcomes'},
                         sort_keys=True))
        return 0 if result['selected_count'] else 2
    result = preflight(data,catalogues,reviewed,plan,qual.local_json(args.resolved),
                       ledger_pin=args.ledger_sha256,plan_pin=args.plan_sha256,
                       resolved_pin=args.resolved_sha256)
    saa.write_new(args.output,result)
    print(json.dumps({k:v for k,v in result.items() if k!='private_duplicates'},sort_keys=True))
    return 0 if result['ready'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
