"""Matched private annotation-efficiency study; descriptive, not causal.

A frozen plan binds two distinct reviewers, arm protocols, a hint manifest,
and an independently established reference manifest. Timing is reported by
the optional browser stopwatch, not independently verified human labour.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

from . import synthesis_saa_reference as saa
from . import synthesis_saa_annotator as ui
from . import synthesis_saa_navigation as nav
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

PLAN='gobshite.saa-effort-plan.v1'
RECEIPT='gobshite.saa-effort-receipt.v1'
REPORT='gobshite.saa-effort-comparison.v1'
CLOCK='explicit-foreground-stopwatch-v1'
MAX_MS=8*3600*1000
PINS=('prepared_sha256','assisted_protocol_sha256','unaided_protocol_sha256',
      'reference_protocol_sha256','navigation_hints_sha256','assisted_reviewer_sha256',
      'unaided_reviewer_sha256','reference_independence_sha256',
      'reference_annotations_sha256','design_evidence_sha256')


def validate_plan(prepared,plan,plan_pin):
    if (not isinstance(plan,dict) or set(plan)!={'schema','evidence_class',*PINS}
            or plan['schema']!=PLAN or plan['evidence_class'] not in ui.EVIDENCE_CLASSES
            or q.digest(plan)!=q.sha(plan_pin) or plan['prepared_sha256']!=q.digest(prepared)):
        raise ValueError('Study plan differs from frozen inventory or pin')
    for key in PINS:
        q.sha(plan[key])
    if len({plan[k] for k in ('assisted_protocol_sha256','unaided_protocol_sha256',
                             'reference_protocol_sha256')})!=3:
        raise ValueError('Require distinct predeclared arm and reference protocols')
    if plan['assisted_reviewer_sha256']==plan['unaided_reviewer_sha256']:
        raise ValueError('Require distinct reviewer bindings for matched batch')
    return plan


def receipt(prepared,doc,plan,arm,hints):
    if (not isinstance(doc,dict) or set(doc)!={'schema','review','clock','tasks'}
            or doc['schema']!=RECEIPT or doc['clock']!=CLOCK):
        raise ValueError('Require timed workbench receipt')
    review=doc['review']
    ui.finalise(prepared,review,plan[arm+'_protocol_sha256'],plan['evidence_class'])
    expected=plan['navigation_hints_sha256'] if arm=='assisted' else None
    if ui.assistance(review)!=expected:
        raise ValueError('Receipt navigation differs from assigned arm')
    _,indexed=saa.task_index(prepared)
    decisions={(r['id'],r['family']):r for r in review['decisions']}
    rows=doc['tasks']
    if not isinstance(rows,list) or len(rows)!=len(indexed):
        raise ValueError('Every scheduled task needs a timing outcome')
    times={}
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'id','family','elapsed_ms','starts','hint_uses'}:
            raise ValueError('Invalid timing row')
        key=(row['id'],row['family'])
        if key not in indexed or key in times:
            raise ValueError('Unknown or repeated timed task')
        ms,n,uses=row['elapsed_ms'],row['starts'],row['hint_uses']
        if (type(n) is not int or not 0<=n<=10000 or type(uses) is not int or not 0<=uses<=10000
                or (n==0 and ms is not None)
                or (n>0 and (type(ms) is not int or not 0<=ms<=MAX_MS))
                or (uses and (arm!='assisted' or hints[key]['status']!='available'))):
            raise ValueError('Invalid elapsed time or hint usage')
        times[key]=row
    return decisions,times


def boundaries(row,reference,rate):
    a,b=row['start'],row['end']
    x,y=reference['start'],reference['end']
    overlap=max(0,min(b,y)-max(a,x))
    union=(b-a)+(y-x)-overlap
    return (1000*abs(a-x)/rate,1000*abs(b-y)/rate,overlap/union)


def average(values):
    return mean(values) if values else None


def reviewer_agreement(keys, items, assisted, unaided):
    """Descriptive paired decision counts, independent of the reference labels.

    Structural native-rate exclusions can inflate all-task agreement.
    Preserve a separate supported-only denominator; no inferred chance
    correction or independent reviewer verification.
    """
    def summarize(subset):
        result={'scheduled_tasks':len(subset),'status_matches':0,
                'jointly_annotated_tasks':0,'label_matches_on_joint_annotations':0,
                'jointly_excluded_tasks':0,'reason_matches_on_joint_exclusions':0,
                'decision_category_matches':0}
        for key in subset:
            a,u=assisted[key],unaided[key]
            if a['status']!=u['status']:
                continue
            result['status_matches']+=1
            if a['status']=='annotated':
                result['jointly_annotated_tasks']+=1
                match=a['reference']==u['reference']
                result['label_matches_on_joint_annotations']+=int(match)
            else:
                result['jointly_excluded_tasks']+=1
                match=a['reason']==u['reason']
                result['reason_matches_on_joint_exclusions']+=int(match)
            result['decision_category_matches']+=int(match)
        return result
    return {'all_tasks':summarize(keys),
            'supported_only':summarize([k for k in keys
                                       if items[k]['status']=='annotation-required'])}


def compare(prepared,plan,*,plan_pin,hints,reference,assisted,unaided):
    validate_plan(prepared,plan,plan_pin)
    if q.digest(hints)!=plan['navigation_hints_sha256']:
        raise ValueError('Navigation hints differ from study plan')
    hint_index=nav.validate(prepared,hints,plan['assisted_protocol_sha256'],plan['evidence_class'])
    if (q.digest(reference)!=plan['reference_annotations_sha256']
            or reference.get('annotation_protocol_sha256')!=plan['reference_protocol_sha256']
            or reference.get('evidence_class')!=plan['evidence_class']):
        raise ValueError('Reference differs from frozen independent manifest')
    saa.annotations(prepared,reference)
    passage,items=saa.task_index(prepared)
    ref={(r['id'],r['family'] if passage else 'goat'):r for r in reference['items']}
    ad,at=receipt(prepared,assisted,plan,'assisted',hint_index)
    ud,ut=receipt(prepared,unaided,plan,'unaided',hint_index)
    metrics={}
    for family in [None,*dict.fromkeys(k[1] for k in items)]:
        keys=[k for k in items if family is None or k[1]==family]
        groups={q.sha(items[k]['source_group_sha256']) for k in keys}
        paired=[k for k in keys if at[k]['elapsed_ms'] is not None and ut[k]['elapsed_ms'] is not None]
        by_group=defaultdict(list)
        for k in paired:
            by_group[items[k]['source_group_sha256']].append(
                (ut[k]['elapsed_ms']-at[k]['elapsed_ms'])/1000)
        paired_ref=[k for k in keys if ref[k]['status']=='annotated'
                    and ad[k]['status']==ud[k]['status']=='annotated']
        result={'scheduled_tasks':len(keys),'source_groups':len(groups),
                'paired_timed_tasks':len(paired),'paired_timed_groups':len(by_group),
                'mean_group_weighted_unaided_minus_assisted_seconds':
                    average([mean(v) for v in by_group.values()]),
                'median_paired_unaided_minus_assisted_seconds':
                    median([(ut[k]['elapsed_ms']-at[k]['elapsed_ms'])/1000 for k in paired]) if paired else None,
                'reference_annotated_tasks':sum(ref[k]['status']=='annotated' for k in keys),
                'jointly_annotated_reference_tasks':len(paired_ref),
                'jointly_annotated_reference_groups':len({items[k]['source_group_sha256'] for k in paired_ref}),
                'available_hint_tasks':sum(hint_index[k]['status']=='available' for k in keys),
                'reviewer_agreement':reviewer_agreement(keys,items,ad,ud),
                'arms':{}}
        for name,decisions,times in (('assisted',ad,at),('unaided',ud,ut)):
            measured=[times[k]['elapsed_ms']/1000 for k in keys if times[k]['elapsed_ms'] is not None]
            bounds=[boundaries(decisions[k],ref[k],items[k]['rate']) for k in paired_ref]
            result['arms'][name]={
                'timed_tasks':len(measured),'missing_time_tasks':len(keys)-len(measured),
                'total_seconds_if_complete':sum(measured) if len(measured)==len(keys) else None,
                'mean_paired_seconds':average([times[k]['elapsed_ms']/1000 for k in paired]),
                'hint_used_tasks':sum(times[k]['hint_uses']>0 for k in keys),
                'annotated_tasks':sum(decisions[k]['status']=='annotated' for k in keys),
                'status_matches_reference':sum(decisions[k]['status']==ref[k]['status'] for k in keys),
                'label_matches_on_all_annotated_references':sum(
                    ref[k]['status']=='annotated' and decisions[k]['status']=='annotated'
                    and decisions[k]['reference']==ref[k]['reference'] for k in keys),
                'mean_absolute_start_ms_joint_subset':average([v[0] for v in bounds]),
                'mean_absolute_end_ms_joint_subset':average([v[1] for v in bounds]),
                'mean_interval_iou_joint_subset':average([v[2] for v in bounds])}
        metrics[family or 'overall']=result
    return {'schema':REPORT,'study_plan_sha256':plan_pin,
            'assisted_receipt_sha256':q.digest(assisted),'unaided_receipt_sha256':q.digest(unaided),
            'reference_annotations_sha256':q.digest(reference),'evidence_class':plan['evidence_class'],
            'metrics':metrics,'timing_verified':False,'independent_reference_verified':False,
            'causal_effect_established':False,'training_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('root','prepared','plan','hints','reference','assisted','unaided','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--plan-sha256',required=True)
    args=p.parse_args()
    root=saa.local(args.root,True)
    if args.output.resolve().is_relative_to(root):
        raise ValueError('Keep private report outside archive')
    prepared=qual.local_json(args.prepared)
    saa.task_index(prepared)
    for item in prepared['items']:
        saa.recheck(root,item)
    report=compare(prepared,qual.local_json(args.plan),plan_pin=args.plan_sha256,
                   hints=qual.local_json(args.hints),reference=qual.local_json(args.reference),
                   assisted=qual.local_json(args.assisted),unaided=qual.local_json(args.unaided))
    saa.write_new(args.output,report)
    print(json.dumps({'report_sha256':q.digest(report),'overall':report['metrics']['overall']},sort_keys=True))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
