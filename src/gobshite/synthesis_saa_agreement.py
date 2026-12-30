"""Private paired-review agreement and explicit disagreement resolution.

No model inference, new annotation labels, reviewer identity inference or
automatic tolerance-based boundary consensus. Review independence is attested,
not independently verified.
"""
from collections import Counter
from statistics import mean, median

from . import synthesis_saa_annotator as ui
from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q

SCHEMA='gobshite.saa-review-agreement.v1'
CONSENSUS='gobshite.saa-consensus-decision.v1'
LABELS=('a','b','other','ambiguous')
STATUSES=('annotated','excluded')


def header(prepared,review,protocol_pin,evidence_class):
    data=ui.metadata(prepared,protocol_pin,evidence_class)
    if (not isinstance(review,dict) or set(review)!=ui.review_fields(review)
            or review['schema']!=ui.REVIEW
            or any(review[k]!=data[k] for k in ('prepared_sha256',
                   'annotation_protocol_sha256','evidence_class'))
            or not isinstance(review['decisions'],list)):
        raise ValueError('Review differs from frozen inventory or protocol')


def index(review):
    result={}
    for row in review['decisions']:
        if not isinstance(row,dict):
            raise ValueError('Invalid decision')
        key=(row.get('id'),row.get('family'))
        if key in result:
            raise ValueError('Duplicate review task')
        result[key]=row
    return result


def matrix(labels):
    return {a:dict.fromkeys(labels,0) for a in labels}


def agreement(counts):
    n=sum(sum(row.values()) for row in counts.values())
    if not n:
        return {'n':0,'observed_agreement':None,'cohen_kappa':None,'counts':counts}
    correct=sum(counts[k][k] for k in counts)
    expected=sum(sum(counts[k].values())*sum(row[k] for row in counts.values())
                 for k in counts)
    # Integer form avoids floating-point zero when expected agreement is 1.
    return {'n':n,'observed_agreement':correct/n,
            'cohen_kappa':(correct*n-expected)/(n*n-expected) if expected!=n*n else None,
            'counts':counts}


def timing(values):
    if not values:
        return {'paired_annotations':0,'mean_absolute_start_ms':None,
                'mean_absolute_end_ms':None,'median_interval_iou':None,
                'exact_boundaries':0}
    return {'paired_annotations':len(values),
            'mean_absolute_start_ms':mean(v[0] for v in values),
            'mean_absolute_end_ms':mean(v[1] for v in values),
            'median_interval_iou':median(v[2] for v in values),
            'exact_boundaries':sum(v[0]==v[1]==0 for v in values)}


def compare(prepared,left,right,*,protocol_pin,evidence_class,
            left_reviewer,right_reviewer,independence_evidence):
    """Compare two complete independent workbench drafts, before adjudication."""
    for pin in (left_reviewer,right_reviewer,independence_evidence):
        q.sha(pin)
    if left_reviewer==right_reviewer:
        raise ValueError('Two distinct reviewer bindings required')
    # Identical drafts may genuinely agree exactly; never infer identity from
    # content equality. Reviewer and independence evidence remain declarations.
    ui.finalise(prepared,left,protocol_pin,evidence_class)
    ui.finalise(prepared,right,protocol_pin,evidence_class)
    if ui.assistance(left)!=ui.assistance(right):
        raise ValueError('Do not mix assisted and unaided reviews or different hint inventories')
    _,tasks=saa.task_index(prepared)
    a,b=index(left),index(right)
    family_names=list(dict.fromkeys(k[1] for k in tasks))
    metrics={}
    disputes=[]
    for family in [None,*family_names]:
        statuses=matrix(STATUSES)
        labels=matrix(LABELS)
        bounds=[]
        groups=set()
        paired_groups=set()
        reasons=Counter()
        exact=0
        excluded_same=0
        for key,item in tasks.items():
            if family is not None and key[1]!=family:
                continue
            x,y=a[key],b[key]
            groups.add(q.sha(item['source_group_sha256']))
            statuses[x['status']][y['status']]+=1
            differences=[]
            if x['status']!=y['status']:
                differences.append('status')
            elif x['status']=='excluded':
                if x['reason']!=y['reason']:
                    differences.append('exclusion-reason')
                else:
                    excluded_same+=1
            else:
                paired_groups.add(item['source_group_sha256'])
                labels[x['reference']][y['reference']]+=1
                if x['reference']!=y['reference']:
                    differences.append('reference')
                da,db=abs(x['start']-y['start']),abs(x['end']-y['end'])
                if da or db:
                    differences.append('boundaries')
                intersection=max(0,min(x['end'],y['end'])-max(x['start'],y['start']))
                union=max(x['end'],y['end'])-min(x['start'],y['start'])
                bounds.append((1000*da/item['rate'],1000*db/item['rate'],intersection/union))
            if differences:
                reasons.update(differences)
                if family is None:
                    disputes.append({'id':key[0],'family':key[1],'differences':differences,
                                     'left_decision_sha256':ui.decision_digest(left,x),
                                     'right_decision_sha256':ui.decision_digest(right,y)})
            else:
                exact+=1
        n=sum(sum(row.values()) for row in statuses.values())
        metrics[family or 'overall']={'scheduled_tasks':n,'source_groups':len(groups),
              'paired_annotation_source_groups':len(paired_groups),
              'exact_decisions':exact,'exact_decision_fraction':exact/n if n else None,
              'same_exclusions':excluded_same,'disagreement_counts':dict(reasons),
              'status_agreement':agreement(statuses),'reference_agreement':agreement(labels),
              'boundary_agreement':timing(bounds)}
    return {'schema':SCHEMA,'prepared_sha256':q.digest(prepared),
            'annotation_protocol_sha256':protocol_pin,'evidence_class':evidence_class,
            'left_review_sha256':q.digest(left),'right_review_sha256':q.digest(right),
            'left_reviewer_sha256':left_reviewer,'right_reviewer_sha256':right_reviewer,
            'independence_evidence_sha256':independence_evidence,
            'independence_verified':False,
            **({'navigation_hints_sha256':ui.assistance(left),'fully_model_blind_boundaries':False}
               if ui.assistance(left) else {}),'metrics':metrics,'private_disputes':disputes,
            'adjudication_required':bool(disputes),'training_authorized':False}


def resolve(prepared,left,right,report,*,report_pin,adjudication=None,
            adjudicator=None,adjudication_evidence=None):
    """Only exact agreement carries forward automatically.

    A third workbench draft must contain exactly the disputed tasks (not
    agreement tasks). It may supply any valid reference/exclusion, not
    necessarily either prior decision. Validate the combined result for
    overlapping intervals and retain all three source evidence bindings.
    """
    if not isinstance(report,dict) or q.digest(report)!=q.sha(report_pin):
        raise ValueError('Agreement report digest differs')
    expected=compare(prepared,left,right,protocol_pin=report['annotation_protocol_sha256'],
                     evidence_class=report['evidence_class'],
                     left_reviewer=report['left_reviewer_sha256'],
                     right_reviewer=report['right_reviewer_sha256'],
                     independence_evidence=report['independence_evidence_sha256'])
    if report!=expected:
        raise ValueError('Agreement report differs from original reviews')
    disputes={(r['id'],r['family']) for r in report['private_disputes']}
    if disputes:
        if adjudication is None:
            raise ValueError('Disputes require an explicit third review')
        q.sha(adjudicator)
        q.sha(adjudication_evidence)
        if adjudicator in (report['left_reviewer_sha256'],report['right_reviewer_sha256']):
            raise ValueError('Adjudicator must have a distinct reviewer binding')
        header(prepared,adjudication,report['annotation_protocol_sha256'],report['evidence_class'])
        if ui.assistance(adjudication)!=ui.assistance(left):
            raise ValueError('Adjudication navigation protocol differs from original reviews')
        chosen=index(adjudication)
        if set(chosen)!=disputes:
            raise ValueError('Adjudication must decide exactly the disputed tasks')
    else:
        if any(v is not None for v in (adjudication,adjudicator,adjudication_evidence)):
            raise ValueError('No disputed tasks to adjudicate')
        chosen={}
    a,b=index(left),index(right)
    passage,tasks=saa.task_index(prepared)
    combined={**left,'decisions':[chosen[k] if k in disputes else a[k] for k in tasks]}
    result=ui.finalise(prepared,combined,report['annotation_protocol_sha256'],report['evidence_class'])
    selected=index(combined)
    for key,row in zip(tasks,result['items']):
        evidence={'schema':CONSENSUS,'agreement_report_sha256':report_pin,
                  'left_decision_sha256':ui.decision_digest(left,a[key]),
                  'right_decision_sha256':ui.decision_digest(right,b[key]),
                  'resolution':'adjudicated' if key in disputes else 'exact-agreement',
                  'decision':selected[key]}
        if key in disputes:
            evidence.update(adjudicator_sha256=adjudicator,
                            adjudication_evidence_sha256=adjudication_evidence,
                            adjudication_review_sha256=q.digest(adjudication),
                            adjudication_decision_sha256=ui.decision_digest(adjudication,chosen[key]))
        row['annotation_sha256']=q.digest(evidence)
    saa.annotations(prepared,result)
    return result
