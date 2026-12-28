"""Synthetic contract tests, not actual acoustic qualification."""
from copy import deepcopy
import hashlib

import pytest

from gobshite.synthesis_audio import Block
from gobshite import synthesis_qualification as q

PIN='a'*64
RATE=24000
REVIEW='Independent review of exact native source frames.'


def block():
    return Block('session',RATE,1,0,0,8*RATE,bytes(16*RATE))


def fixture(b):
    s=q.source(b)
    obs={'schema':'gobshite.synthesis-acoustic-evidence.v1','session':s['session'],
         'native_pcm_sha256':s['pcm_sha256'],**{k:s[k] for k in ('rate','channels','start','end','core_start','core_end')},
         'training_eligible':False,'analysis':{'wav_sha256':'b'*64},
         'diarization':{'session':b.session,'native_pcm_sha256':b.pcm_sha256,
                        'native_start':b.start,'native_end':b.end,'native_rate':b.rate,
                        'analysis_wav_sha256':'b'*64,'intervals':[{'start':0,'end':b.end,'activity':'single-cluster-detected'}]},
         'events':{'intervals':[{'start':0,'end':b.end,'scores':{'Speech':.9,'Music':.01,'Singing':.01}}]}}
    words=[{'start':i*RATE+RATE//3,'end':i*RATE+RATE*3//4,'text':str(i),
            'confidence':.98,'phones':['a'],'clause_end':False} for i in range(1,7)]
    review={'observation_sha256':q.digest(obs),'pipeline_sha256':PIN,'alignment_evidence':REVIEW,
            'quality_evidence':REVIEW,'turns':[{'start':RATE,'end':7*RATE,'speaker':'anonymous','words':words}],
            'quality':[{'start':0,'end':b.end,'speech_quality':.95,'clean_background':.95,'overlap':0.,'music':0.,
                        'clipped':0.,'bandwidth_hz':10000,'aligned':True}]}
    return obs,review


def proposal(b):
    obs,review=fixture(b)
    return q.propose_reviewed(b,obs,review,pipeline_sha256=PIN)


def test_reviewed_adapter_and_reference_comparison():
    b=block(); p=proposal(b)
    assert len(p['candidates'])==1 and not p['training_authorized']
    c=p['candidates'][0]
    ref={'source':q.source(b),'label':'usable','group_sha256':'c'*64,'review_evidence':REVIEW,
         'rights_evidence':REVIEW,'reference_intervals':[{k:c[k] for k in ('start','end','text')}]}
    row=q.case_outcome(b,p,ref)
    assert row['matched']==row['expected']==row['proposed']==1
    ref['reference_intervals'][0]['text']='unrelated text'
    assert q.case_outcome(b,p,ref)['text_errors']==1
    ref['reference_intervals'][0]['start']+=RATE//2
    assert q.case_outcome(b,p,ref)['boundary_errors']==1


@pytest.mark.parametrize('kind',['music','overlap','unaligned'])
def test_detector_or_independent_review_veto(kind):
    b=block(); obs,review=fixture(b)
    if kind=='music':
        obs['events']['intervals'][0]['scores']['Music']=.8
    elif kind=='overlap':
        obs['diarization']['intervals'][0]['activity']='overlap-detected'
    else:
        review['quality'][0]['aligned']=False
    review['observation_sha256']=q.digest(obs)
    assert q.propose_reviewed(b,obs,review,pipeline_sha256=PIN)['candidates']==[]


def test_missing_review_or_changed_binding_fails_closed():
    b=block(); obs,review=fixture(b)
    obs['events']['intervals'][0]['scores']['Music']=.2
    with pytest.raises(ValueError,match='Review does not bind'):
        q.propose_reviewed(b,obs,review,pipeline_sha256=PIN)
    obs,review=fixture(b)
    obs['diarization']['native_pcm_sha256']='f'*64
    review['observation_sha256']=q.digest(obs)
    with pytest.raises(ValueError,match='Diarization evidence'):
        q.propose_reviewed(b,obs,review,pipeline_sha256=PIN)


def h(text):
    return hashlib.sha256(text.encode()).hexdigest()


def outcomes():
    result=[]
    for label in q.LABELS:
        for i in range(30):
            yes=int(label=='usable')
            result.append({'pcm_sha256':h(f'{label}-{i}'),'group_sha256':h(f'group-{i%10}'),
                           'label':label,'pipeline_sha256':PIN,'proposal_sha256':h(f'p-{label}-{i}'),
                           'reference_sha256':h(f'r-{label}-{i}'),'expected':yes,'proposed':yes,
                           'matched':yes,'boundary_errors':0,'text_errors':0})
    return result


def test_coverage_and_group_balanced_gates():
    rows=outcomes()
    assert q.evaluate(rows,PIN)['passes']
    with pytest.raises(ValueError,match='30 cases'):
        q.evaluate(rows[:-1],PIN)
    # Two false accepts out of 30 in the music class exceed 5%.
    for r in [r for r in rows if r['label']=='music'][:2]:
        r.update(proposed=1,boundary_errors=1)
    assert not q.evaluate(rows,PIN)['passes']


def test_pinned_gate_and_heldout_exclusion():
    report=q.qualification(outcomes(),pipeline_sha256=PIN,independence_evidence=REVIEW)
    kwargs={'pipeline_sha256':PIN,'expected_sha256':q.digest(report),'pcm_sha256':'c'*64,'group_sha256':'d'*64}
    assert q.check(report,**kwargs)==kwargs['expected_sha256']
    for key in ('pcm_sha256','group_sha256'):
        with pytest.raises(PermissionError,match='held-out'):
            q.check(report,**{**kwargs,key:report['outcomes'][0][key]})
    altered=deepcopy(report); altered['metrics']['passes']=False
    with pytest.raises(PermissionError,match='identity'):
        q.check(altered,**kwargs)
    with pytest.raises(PermissionError,match='qualification failed'):
        q.check(altered,**{**kwargs,'expected_sha256':q.digest(altered)})
    b=block(); obs,review=fixture(b)
    result=q.propose_qualified(b,obs,review,pipeline_sha256=PIN,qualification_report=report,
                               qualification_sha256=q.digest(report),group_sha256='d'*64)
    assert result['candidates'] and not result['training_authorized']


def test_qualification_entrypoint_runs_real_selector(monkeypatch):
    # Reduce only the sample-size gate for this tiny synthetic orchestration test.
    monkeypatch.setattr(q,'MIN_CASES',1)
    monkeypatch.setattr(q,'MIN_GROUPS',1)
    items=[]
    for i,label in enumerate(q.LABELS):
        b=Block(f'case-{i}',RATE,1,0,0,8*RATE,bytes([i])*16*RATE)
        obs,review=fixture(b)
        if label!='usable':
            review['quality'][0]['aligned']=False
        # Independently specified expected bounds for the fixture's six words.
        target={'start':RATE+RATE//3-round(.1*RATE),
                'end':6*RATE+RATE*3//4+round(.15*RATE),'text':'1 2 3 4 5 6'}
        ref={'source':q.source(b),'label':label,'group_sha256':h(f'independent-{i}'),
             'review_evidence':'Separate reference reviewer for this synthetic test.',
             'rights_evidence':REVIEW,'reference_intervals':[target] if label=='usable' else []}
        items.append((b,obs,review,ref))
    progress=[]
    report=q.qualify_cases(items,pipeline_sha256=PIN,independence_evidence=REVIEW,progress=progress.append)
    assert report['metrics']['passes'] and len(progress)==6
    assert not report['training_authorized']
