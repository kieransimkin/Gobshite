"""Offline, deterministic manuscript chart staging from private reports.

Aggregate outputs remain private until independently reviewed for release.
No live collection, corpus access, training or publication occurs here.
"""
import argparse
import csv
import hashlib
from html import escape
import io
import json
import math
from pathlib import Path
import re
import shutil

SCHEMA='gobshite.manuscript-figure-bundle.v1'
COVERAGE='gobshite.synthesis-collection-coverage.v1'
EFFICIENCY='gobshite.synthesis-collection-efficiency.v1'
FOLLOWUP='gobshite.collection-review-followup.v1'
MAX_INPUT=32*1024**2
MAX_REGIONS=32
MIN_SOURCES=3
MIN_CLIPS=10
MIN_ALIASES=5
MIN_DECISIONS=10
CLASSES=('synthetic','repository-reported')
REGION=re.compile(r'[a-z0-9][a-z0-9-]{0,63}')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def count(value):
    if type(value) is not int or not 0<=value<=10**9:
        raise ValueError('Invalid aggregate count')
    return value


def number(value,maximum=10**12):
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=maximum:
        raise ValueError('Invalid aggregate quantity')
    return value


def flag(value):
    if type(value) is not bool:
        raise ValueError('Invalid report completeness flag')
    return value


def ratio(n,d,scale=1):
    return n/d*scale if d else None


def matching_rate(value,expected):
    if expected is None:
        if value is not None:
            raise ValueError('Unexpected rate without complete denominator')
    elif not math.isclose(number(value),expected,rel_tol=1e-8,abs_tol=1e-8):
        raise ValueError('Aggregate rate differs from source counts')
    return expected


def regions(value):
    if not isinstance(value,dict) or not 1<=len(value)<=MAX_REGIONS:
        raise ValueError('Expected bounded regional aggregates')
    for key in value:
        if not isinstance(key,str) or not REGION.fullmatch(key):
            raise ValueError('Invalid target region label')
    return sorted(value)


def datum(label,value,*,withheld=False,numerator=None,denominator=None,sample_count=None):
    if withheld:
        return {'label':label,'value':None,'status':'withheld-small-group',
                'numerator':None,'denominator':None,'sample_count':None}
    return {'label':label,'value':value,'status':'observed' if value is not None else 'unavailable',
            'numerator':numerator if value is not None else None,
            'denominator':denominator if value is not None else None,
            'sample_count':sample_count if value is not None else None}


def panel(ident,metric,title,unit,rows,note,sample_basis):
    return {'figure_id':ident,'metric':metric,'title':title,'unit':unit,'rows':rows,'note':note,'sample_basis':sample_basis}


def rolling(report):
    if report.get('schema')!=COVERAGE:
        raise ValueError('Expected collection coverage report')
    obj=report.get('efficiency')
    if not isinstance(obj,dict) or obj.get('schema')!=EFFICIENCY or obj.get('training_authorized') is not False:
        raise ValueError('Missing or invalid rolling efficiency report')
    if obj.get('status')=='unavailable':
        return []
    if obj.get('scope')!='active-sources-retained-successful-run-history' or obj.get('lifetime_totals') is not False:
        raise ValueError('Unexpected rolling history scope')
    complete=flag(obj['approval_feedback_complete'])
    data={k:[] for k in ('exposure','speech','retained','approved')}
    for region in regions(obj['regions']):
        row=obj['regions'][region]
        live=count(row['live_sources'])
        exposed=count(row['sources_with_exposure'])
        if exposed+count(row['sources_without_exposure'])+count(row['invalid_history_sources'])!=live:
            raise ValueError('Regional exposure inventory differs')
        t=number(row['screened_seconds'])
        s=number(row['speech_event_seconds'],t)
        n=count(row['retained_clips'])
        if 3*n>t+1e-6:
            raise ValueError('Retained clip count exceeds exposure')
        a=row['observed_matched_approved_seconds']
        if complete and t:
            a=number(a,t)
        elif a is not None:
            raise ValueError('Approval duration without complete feedback or exposure')
        rates=(matching_rate(row['speech_event_fraction'],ratio(s,t)),
               matching_rate(row['retained_clips_per_screened_hour'],ratio(n,t,3600)),
               matching_rate(row['observed_matched_approved_seconds_per_screened_hour'],
                             ratio(a,t,3600) if a is not None else None))
        runs=count(row['successful_screening_runs'])
        if runs<exposed:
            raise ValueError('Exposure run count differs from sources')
        hide=exposed<MIN_SOURCES
        data['exposure'].append(datum(region,t/3600,withheld=hide,numerator=t,denominator=3600,sample_count=runs))
        for k,v,num in zip(('speech','retained','approved'),rates,(s,n,a)):
            data[k].append(datum(region,v*100 if k=='speech' and v is not None else v,
                                 withheld=hide,numerator=num,denominator=t,sample_count=runs))
    note='Rolling successful-run history; current live sources only. Not lifetime exposure.'
    return [
        panel('F-06','screening-exposure','Regional screening exposure','screened hours',data['exposure'],note,'successful screening runs'),
        panel('F-06','speech-fraction','Speech-event screening fraction','percent',data['speech'],note,'successful screening runs'),
        panel('F-06','retained-yield','Discovery candidate yield','clips per screened hour',data['retained'],note,'successful screening runs'),
        panel('F-06','approved-yield','Observed matched approved yield','seconds per screened hour',data['approved'],
              'Current matched approvals only; incomplete feedback is unavailable, not zero.','successful screening runs')]


def diversity(report):
    obj=report.get('research_corpus')
    if not isinstance(obj,dict) or obj.get('status')!='ready':
        return []
    if obj.get('training_authorized') is not False or not flag(obj['feedback_applied']):
        raise ValueError('Invalid current corpus coverage scope')
    inventory=obj['diversity']
    data={k:[] for k in ('duration','aliases','sources')}
    for region in regions(inventory):
        row=inventory[region]
        n=count(row['approved_clips'])
        seconds=number(row['approved_seconds'],60*n)
        if (n==0)!=(seconds==0):
            raise ValueError('Invalid approved duration and count')
        a,b=(row[k] for k in ('reviewed_speaker_aliases','source_ids'))
        na,nb=count(a['distinct']),count(b['distinct'])
        if na>n or nb>n or (n>0 and min(na,nb)==0):
            raise ValueError('Invalid distinct count')
        vals=[]
        for group,distinct in ((a,na),(b,nb)):
            v=group['effective_count']
            if distinct:
                v=number(v,distinct+1e-8)
                if v<1-1e-8:
                    raise ValueError('Invalid effective count')
            elif v is not None:
                raise ValueError('Effective count without contributors')
            vals.append(v)
        hide=n<MIN_CLIPS or na<MIN_ALIASES or nb<MIN_ALIASES
        for k,v in zip(data,(seconds/60,*vals)):
            data[k].append(datum(region,v,withheld=hide,sample_count=n))
    note='Current indexed approved corpus; reviewed aliases are not verified unique global speakers.'
    return [
        panel('F-07','approved-duration','Approved regional corpus duration','minutes',data['duration'],note,'approved corpus clips'),
        panel('F-07','effective-aliases','Effective reviewed speaker-alias count','inverse concentration',data['aliases'],note,'approved corpus clips'),
        panel('F-07','effective-sources','Effective source count','inverse concentration',data['sources'],note,'approved corpus clips')]


def followup(report):
    if report.get('schema')!=FOLLOWUP or report.get('training_authorized') is not False:
        raise ValueError('Expected private review follow-up report')
    if report.get('status')=='screening-incomplete':
        return []
    if report.get('status') not in ('observed','incomplete-followup'):
        raise ValueError('Invalid follow-up status')
    if report.get('rights_checked_at_report_time') is not True or report.get('causal_effect_established') is not False:
        raise ValueError('Require current-rights report without causal claims')
    if report.get('corpus_admission_completeness_established') is not False:
        raise ValueError('Unexpected admission completeness claim')
    horizon=count(report['followup_seconds'])
    if not 60<=horizon<=365*86400:
        raise ValueError('Invalid follow-up horizon')
    prospective=flag(report['followup_predeclared'])
    arms=report['arms']
    if set(arms)!={'adaptive','rotation'}:
        raise ValueError('Require both comparison arms')
    checks={}
    for arm,row in arms.items():
        t=number(row['screened_seconds'])
        a=number(row['observed_approved_seconds'],t)
        approved=count(row['approved_decisions'])
        rejected=count(row['rejected_decisions'])
        n=approved+rejected
        if count(row['currently_qualified_approved_clips'])+count(row['no_longer_eligible_approved_clips'])!=approved:
            raise ValueError('Approved decision counts differ')
        if n+count(row['unresolved_at_cutoff'])!=count(row['matched_corpus_clips']):
            raise ValueError('Matched corpus clip counts differ')
        missing=count(row['completed_reviews_missing_effort'])
        if missing+count(row['completed_reviews_with_effort'])!=n:
            raise ValueError('Review effort counts differ')
        active=number(row['reported_active_review_seconds'],86400*n)
        latency=number(row['review_latency_sum_seconds'])
        ready=flag(row['followup_mature']) and flag(row['permission_bindings_complete'])
        complete=flag(row['completed_review_effort_complete'])
        if complete!=bool(n and not missing):
            raise ValueError('Review effort completeness differs')
        checks[arm]=(t,a,n,active,latency,ready,complete,
                     matching_rate(row['approved_seconds_per_screened_hour'],ratio(a,t,3600) if ready else None),
                     matching_rate(row['approved_seconds_per_reported_completed_review_hour'],
                                   ratio(a,active,3600) if ready and complete else None),
                     matching_rate(row['mean_capture_to_review_seconds'],ratio(latency,n)))
    if not math.isclose(checks['adaptive'][0],checks['rotation'][0],rel_tol=0,abs_tol=1e-6):
        raise ValueError('Unequal screening budgets')
    ready=all(v[5] for v in checks.values())
    if ready!=(report['status']=='observed'):
        raise ValueError('Follow-up status differs from arm readiness')
    hide=any(v[2]<MIN_DECISIONS for v in checks.values())
    data={k:[] for k in ('screened','labour','latency')}
    for arm in ('adaptive','rotation'):
        t,a,n,active,latency,_,_,yield_rate,effort_rate,delay=checks[arm]
        for k,v,num,den in (('screened',yield_rate,a,t),('labour',effort_rate,a,active),
                            ('latency',delay,latency,n)):
            # Suppress both arms when either arm is small, and comparisons
            # when either arm is immature. Do not output a difference.
            data[k].append(datum(arm,v if ready else None,withheld=hide,numerator=num,denominator=den,sample_count=n))
    note=('Predeclared' if prospective else 'Retrospective')+' follow-up: '+str(horizon)+' s. Descriptive only; admission and total labour incomplete.'
    return [
        panel('F-08','screened-yield','Matched-budget approved yield','seconds per screened hour',data['screened'],note,'completed matched decisions'),
        panel('F-08','review-yield','Reported completed-review efficiency','seconds per reported review hour',data['labour'],note,'completed matched decisions'),
        panel('F-08','review-latency','Mean capture-to-decision latency','seconds',data['latency'],note,'completed matched decisions')]


def svg(chart,evidence_class):
    rows=chart['rows']
    width=1100
    left=325
    right=890
    start=105
    step=38
    height=start+step*len(rows)+100
    maximum=max((row['value'] for row in rows if row['value'] is not None),default=0)
    scale=maximum or 1
    e=lambda value:escape(str(value),quote=True)
    bits=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
          f'<title id="title">{e(chart["title"])}</title>',
          f'<desc id="desc">{e(chart["unit"])}. {e(chart["note"])}. Missing and withheld values are not zero.</desc>',
          f'<rect width="{width}" height="{height}" fill="white"/>',
          '<g font-family="Arial, Helvetica, sans-serif" fill="#172B3A">',
          f'<text x="22" y="30" font-size="23" font-weight="600">{e(chart["title"])}</text>',
          f'<text x="22" y="56" font-size="17">{e(chart["unit"])} | {e(evidence_class.upper())} | PRIVATE STAGING</text>']
    for i in range(5):
        x=left+(right-left)*i/4
        bits.append(f'<path d="M{x:g} 80V{start+step*len(rows)}" stroke="#D6DEE6"/>')
        bits.append(f'<text x="{x:g}" y="75" text-anchor="middle" font-size="15">{scale*i/4:.3g}</text>')
    for i,row in enumerate(rows):
        y=start+step*i
        label=row['label']
        # Long configured region labels remain readable without leaking
        # hidden metadata; the full label is also present in the CSV.
        label=label if len(label)<=30 else label[:27]+'...'
        bits.append(f'<text x="{left-10}" y="{y+16}" text-anchor="end" font-size="17">{e(label)}</text>')
        v=row['value']
        if v is None:
            msg='WITHHELD' if row['status']=='withheld-small-group' else 'N/A'
            bits.append(f'<text x="{left+8}" y="{y+16}" font-size="16" fill="#475569">{msg}</text>')
        else:
            w=(right-left)*v/scale
            bits.append(f'<rect x="{left}" y="{y}" width="{w:.6f}" height="22" fill="#31799A" stroke="#172B3A" stroke-width="0.8"/>')
            bits.append(f'<text x="{left+w+10:.6f}" y="{y+16}" font-size="16">{v:.4g}</text>')
    bottom=start+step*len(rows)+25
    bits.extend([f'<text x="22" y="{bottom}" font-size="16">{e(chart["note"])}</text>',
                 f'<text x="22" y="{bottom+26}" font-size="15">N/A = unavailable; WITHHELD = small group. No uncertainty estimates supplied.</text>',
                 '</g></svg>'])
    return '\n'.join(bits)+'\n'


def read_report(path):
    path=Path(path)
    if not path.is_absolute() or path.resolve()!=path or not path.is_file():
        raise ValueError('Require existing canonical private report path')
    with path.open('rb') as stream:
        raw=stream.read(MAX_INPUT+1)
    if len(raw)>MAX_INPUT:
        raise ValueError('Report exceeds input bound')
    def unique(pairs):
        obj={}
        for k,v in pairs:
            if k in obj:
                raise ValueError('Duplicate report field')
            obj[k]=v
        return obj
    obj=json.loads(raw,object_pairs_hook=unique)
    if not isinstance(obj,dict):
        raise ValueError('Expected report object')
    return obj,sha(raw)


def build(destination,*,coverage=None,review=None,evidence_class):
    if evidence_class not in CLASSES or (coverage is None and review is None):
        raise ValueError('Supply reports and explicit evidence class')
    destination=Path(destination)
    if (not destination.is_absolute() or destination.resolve()!=destination or destination.exists()
            or destination.is_symlink() or not destination.parent.is_dir()):
        raise ValueError('Require new canonical private output directory')
    charts=[]
    inputs={}
    context={}
    skipped=[]
    if coverage is not None:
        obj,digest=read_report(coverage)
        inputs['coverage_sha256']=digest
        context['coverage_as_of_epoch']=number(obj['as_of_epoch'],10**11)
        for name,fn in (('F-06',rolling),('F-07',diversity)):
            subset=fn(obj)
            charts.extend(subset)
            if not subset:
                skipped.append(name)
    if review is not None:
        obj,digest=read_report(review)
        inputs['review_sha256']=digest
        if obj.get('status')!='screening-incomplete':
            context['review_as_of_epoch']=number(obj['as_of_epoch'],10**11)
            context['review_followup_seconds']=count(obj['followup_seconds'])
            context['review_followup_predeclared']=flag(obj['followup_predeclared'])
        subset=followup(obj)
        charts.extend(subset)
        if not subset:
            skipped.append('F-08')
    if not charts:
        raise ValueError('No available figure inputs')
    manifest={'schema':SCHEMA,'evidence_class':evidence_class,'inputs':inputs,'report_context':context,
              'generator_sha256':sha(Path(__file__).read_bytes()),
              'release_review_required':True,'training_authorized':False,
              'small_group_rules':{'rolling_exposed_sources':MIN_SOURCES,'diversity_clips':MIN_CLIPS,
                 'diversity_distinct_aliases_and_sources':MIN_ALIASES,'each_arm_completed_decisions':MIN_DECISIONS},
              'skipped_figure_ids':skipped,'assets':[]}
    destination.mkdir(mode=0o700)
    try:
        for chart in charts:
            stem=chart['figure_id'].lower()+'-'+chart['metric']
            buffer=io.StringIO(newline='')
            writer=csv.DictWriter(buffer,fieldnames=['label','value','status','numerator','denominator','sample_count'],lineterminator='\n')
            writer.writeheader()
            writer.writerows(chart['rows'])
            files={stem+'.svg':svg(chart,evidence_class).encode(),stem+'.csv':buffer.getvalue().encode()}
            for name,raw in files.items():
                (destination/name).write_bytes(raw)
            manifest['assets'].append({'figure_id':chart['figure_id'],'metric':chart['metric'],
                'title':chart['title'],'unit':chart['unit'],'note':chart['note'],'sample_basis':chart['sample_basis'],
                'files':{name:sha(raw) for name,raw in files.items()}})
        (destination/'manifest.json').write_text(json.dumps(manifest,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    except BaseException:
        shutil.rmtree(destination)
        raise
    return manifest


def main():
    parser=argparse.ArgumentParser(description='Stage private evidence-linked manuscript charts')
    parser.add_argument('--coverage',type=Path)
    parser.add_argument('--review',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--evidence-class',choices=CLASSES,required=True)
    args=parser.parse_args()
    result=build(args.output,coverage=args.coverage,review=args.review,evidence_class=args.evidence_class)
    print(json.dumps({'charts':len(result['assets']),'skipped_figure_ids':result['skipped_figure_ids'],
                      'release_review_required':True},sort_keys=True))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
