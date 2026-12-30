"""Synthetic ledger fixtures: no actual corpus measurements."""
import copy
import csv
import hashlib
import json
from xml.etree import ElementTree

import pytest

from gobshite import synthesis_saa_campaign_figures as figures
from gobshite import synthesis_saa_coverage_ledger as ledger
from gobshite import synthesis_saa_coverage_reconcile as reconcile
from gobshite import synthesis_qualification as q


def genesis():
    return {'schema':ledger.GENESIS,'evidence_class':'synthetic',
            'baseline_evidence_sha256':q.digest('baseline'),
            'prior_identities':{k:[] for k in ledger.IDENTITIES},
            'regional_targets':{'north':{'have':2,'target':10},
                                'south':{'have':0,'target':5}},
            'pronunciation_targets':{'goat':{'have':0,'target':6}}}


def original(g):
    rows=[]
    for i in range(6):
        usable=i<2
        rows.append({'source_group_sha256':q.digest(['group',i]),
                     'audio_id':format(i+1,'024x'),
                     'source_audio_sha256':q.digest(['original',i]),
                     'pcm_sha256':q.digest(['pcm',i]) if i<3 else None,
                     'retained':i<3,'credited_region':'north' if usable else None,
                     'credited_families':['goat'] if usable else [],
                     'usable_contrast':usable})
    report={'schema':reconcile.SCHEMA,'evidence_class':'synthetic',
            'training_authorized':False,'rights_verified':False,
            'regional_labels_verified':False,'speaker_independence_verified':False,
            'plan_sha256':q.digest('plan'),'resolved_selection_sha256':q.digest('resolved'),
            'acquisition_report_sha256':q.digest('acquisition'),
            'planned_count':7,'acquired_count':6,'prepared_count':3,
            'reference_complete_count':3,'reference_inventory_complete':True,
            'usable_contrast_group_count':2,'acquired_identities':rows,
            'retained_source_group_sha256s':sorted(r['source_group_sha256'] for r in rows[:3]),
            'credited_source_group_sha256s':sorted(r['source_group_sha256'] for r in rows[:2])}
    baseline={k:copy.deepcopy(g[k]) for k in ledger.DIMENSIONS}
    for dimension,coverage in zip(ledger.DIMENSIONS,ledger.COVERAGE):
        report[coverage]={}
        for label,value in baseline[dimension].items():
            initial,target=value['have'],value['target']
            realised=0 if label=='south' else 2
            proposed=1 if label=='south' else 5
            report[coverage][label]={'declared_initial':initial,'target':target,
                'planned_additions':proposed,'realised_additions':realised,
                'remaining_deficit':max(0,target-initial-realised)}
            value['have']+=realised
    report['proposed_next_baselines']=baseline
    return report


def amendment(report):
    rows=[]
    for i,old in enumerate(report['acquired_identities'][3:5],3):
        row={k:old[k] for k in ledger.IDENTITIES}
        row.update(pcm_sha256=q.digest(['pcm',i]),credited_region='north',
                   credited_families=['goat'],usable_contrast=True)
        rows.append(row)
    baseline=copy.deepcopy(report['proposed_next_baselines'])
    baseline['regional_targets']['north']['have']+=2
    baseline['pronunciation_targets']['goat']['have']+=2
    return {'schema':ledger.AMENDMENT,'original_report_sha256':q.digest(report),
            'recovery_sha256':q.digest('recovery'),'annotations_sha256':q.digest('annotation'),
            'prepared_sha256':q.digest('prepared'),'evidence_class':'synthetic',
            'recovered_identities':rows,'proposed_next_baselines':baseline,
            'training_authorized':False}


def campaign():
    g=genesis()
    report=original(g)
    update=amendment(report)
    return ledger.replay(g,[(r,q.digest(r)) for r in (report,update)],genesis_pin=q.digest(g))


def test_efficiency_and_coverage_after_recovery():
    data=campaign()
    efficiency,coverage,history=figures.metrics(data,q.digest(data))
    by_label={r['label']:r for r in efficiency}
    acquired=by_label['Acquired / planned']
    assert (acquired['numerator'],acquired['denominator'])==(6,7)
    recovered=by_label['Recovered / initially unprepared']
    assert (recovered['numerator'],recovered['denominator'])==(2,3)
    assert by_label['Prepared after recovery / acquired']['numerator']==5
    assert by_label['Usable contrast groups / acquired']['numerator']==4
    assert [r['acquired'] for r in history]==[6,6]
    assert [r['prepared'] for r in history]==[3,5]
    assert history[1]['kind']=='recovery'
    north=next(r for r in coverage if r['label']=='north')
    assert (north['declared_initial'],north['planned_additions'],
            north['realised_additions'],north['remaining_deficit'])==(2,5,4,4)
    south=next(r for r in coverage if r['label']=='south')
    assert south['status']=='withheld-small-denominator'
    assert south['realised_additions'] is None
    goat=next(r for r in coverage if r['label']=='goat')
    assert goat['remaining_deficit']==2


def test_deterministic_assets_and_identity_exclusion(tmp_path):
    data=campaign()
    path=tmp_path/'ledger.json'
    path.write_text(json.dumps(data),encoding='utf-8')
    a=figures.build(path,tmp_path/'a',ledger_pin=q.digest(data))
    b=figures.build(path,tmp_path/'b',ledger_pin=q.digest(data))
    assert a==b
    assert a['ledger_file_sha256']==hashlib.sha256(path.read_bytes()).hexdigest()
    assert a['evidence_class']=='synthetic' and a['release_review_required']
    assert len(a['assets'])==6
    identities=set().union(*(set(v) for v in data['seen_identities'].values()))
    for name,pin in a['assets'].items():
        raw=(tmp_path/'a'/name).read_bytes()
        assert raw==(tmp_path/'b'/name).read_bytes()
        assert hashlib.sha256(raw).hexdigest()==pin
        assert all(v.encode() not in raw for v in identities)
        if name.endswith('.svg'):
            ElementTree.fromstring(raw)
            assert b'SYNTHETIC' in raw and b'PRIVATE STAGING' in raw
    with (tmp_path/'a/acquisition-efficiency.csv').open(newline='') as f:
        rows=list(csv.DictReader(f))
    assert rows[2]['numerator']=='2' and rows[2]['denominator']=='3'
    with pytest.raises(ValueError,match='new canonical'):
        figures.build(path,tmp_path/'a',ledger_pin=q.digest(data))


def test_empty_and_small_denominator():
    g=genesis()
    empty=ledger.replay(g,[],genesis_pin=q.digest(g))
    efficiency,coverage,history=figures.metrics(empty,q.digest(empty))
    assert not history
    assert all(r['percent'] is None for r in efficiency)
    assert all(r['realised_additions'] is None for r in coverage)


def test_reject_changed_pin_or_invalid_projected_count():
    data=campaign()
    with pytest.raises(ValueError,match='pinned ledger'):
        figures.metrics(data,'0'*64)
    g=genesis()
    report=original(g)
    report['regional_coverage']['north']['planned_additions']=8
    bad=ledger.replay(g,[(report,q.digest(report))],genesis_pin=q.digest(g))
    with pytest.raises(ValueError,match='projected coverage'):
        figures.metrics(bad,q.digest(bad))


def two_amendments(report):
    first=amendment(report)
    first['recovered_identities']=first['recovered_identities'][:1]
    for dim,label in (('regional_targets','north'),('pronunciation_targets','goat')):
        first['proposed_next_baselines'][dim][label]['have']-=1
    second=amendment(report)
    second['recovered_identities']=second['recovered_identities'][1:]
    for key in ('recovery_sha256','annotations_sha256','prepared_sha256'):
        second[key]=q.digest(['new',key])
    return first,second


@pytest.mark.parametrize('key',['recovery_sha256','annotations_sha256','prepared_sha256'])
def test_repeated_amendment_evidence_with_disjoint_groups(key):
    g=genesis()
    report=original(g)
    first,second=two_amendments(report)
    second[key]=first[key]
    with pytest.raises(ValueError,match='Repeated recovery evidence: '+key):
        ledger.replay(g,[(r,q.digest(r)) for r in (report,first,second)],
                      genesis_pin=q.digest(g))


def test_distinct_recovery_evidence_preserves_cumulative_counts():
    g=genesis()
    report=original(g)
    first,second=two_amendments(report)
    data=ledger.replay(g,[(r,q.digest(r)) for r in (report,first,second)],
                       genesis_pin=q.digest(g))
    assert data['baselines']['pronunciation_targets']['goat']['have']==4
    assert len(data['seen_identities']['source_group_sha256'])==6
    assert len(data['seen_identities']['pcm_sha256'])==5
    _,_,history=figures.metrics(data,q.digest(data))
    assert [r['acquired'] for r in history]==[6,6,6]
    assert [r['prepared'] for r in history]==[3,4,5]
    # A repinned ledger with a reused evidence binding must also fail at
    # the reporting boundary, not just when generating a new amendment.
    data['rounds'][-1]['report']['annotations_sha256']=first['annotations_sha256']
    data['rounds'][-1]['report_sha256']=q.digest(data['rounds'][-1]['report'])
    with pytest.raises(ValueError,match='Repeated recovery evidence'):
        figures.metrics(data,q.digest(data))


SVG_NS={'s':'http://www.w3.org/2000/svg'}
SERIES=[('value','value','#31799a')]


def render_test(rows, *, percent=False):
    raw=figures.graphic('Test chart','Synthetic qualification','synthetic',
                        rows,SERIES,percent=percent)
    return raw,ElementTree.fromstring(raw)


def text_values(root):
    return [t.text for t in root.findall('.//s:text',SVG_NS)]


def test_svg_distinguishes_missing_and_withheld():
    _,root=render_test([
        {'label':'withheld','value':None,'status':'withheld-small-denominator'},
        {'label':'unavailable','value':None,'status':'unavailable'}])
    assert 'value: WITHHELD' in text_values(root)
    assert 'value: N/A' in text_values(root)
    assert len(root.findall('.//s:rect',SVG_NS))==1


def test_svg_wraps_long_labels():
    label='pronunciation / '+'w'*64
    _,root=render_test([{'label':label,'value':1,'status':'available'}])
    lines=[t.text for t in root.findall('.//s:text',SVG_NS) if t.get('x')=='568']
    assert len(lines)>1
    assert ''.join(lines).replace(' ','')==label.replace(' ','')
    assert all(len(line)<=36 for line in lines)


def test_svg_fixed_percentage_geometry():
    rows=[{'label':name,'value':value,'status':'available'}
          for name,value in [('zero',0),('half',50),('full',100)]]
    raw,root=render_test(rows,percent=True)
    rects=root.findall('.//s:rect',SVG_NS)[1:]
    assert [float(r.get('width')) for r in rects]==[0,275,550]
    assert raw==render_test(rows,percent=True)[0]


def test_svg_empty_chart_and_precise_count():
    _,root=render_test([])
    assert 'No collection events recorded.' in text_values(root)
    _,root=render_test([{'label':'A & B < C','value':1000001,'status':'available'}])
    assert 'A & B < C' in text_values(root)
    assert 'value: 1000001' in text_values(root)


@pytest.mark.parametrize('value',[-1,101,float('nan'),float('inf'),True])
def test_svg_rejects_invalid_percent(value):
    with pytest.raises(ValueError,match='Invalid figure value'):
        render_test([{'label':'bad','value':value,'status':'available'}],percent=True)


@pytest.mark.parametrize('value',[-1,0.5,True,float('inf')])
def test_svg_rejects_invalid_count(value):
    with pytest.raises(ValueError,match='Invalid figure value'):
        render_test([{'label':'bad','value':value,'status':'available'}])
