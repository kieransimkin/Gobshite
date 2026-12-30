"""Synthetic orthographic navigation fixtures, without real ASR inference."""
import copy
import json
import pytest

from gobshite import synthesis_saa_navigation as nav
from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_saa_annotator as ui
from gobshite import synthesis_saa_agreement as paired
from gobshite import synthesis_qualification as q
from test_synthesis_saa_reference import reference, ANNOTATION, R
from test_synthesis_saa_annotator import review

PIN='a'*64
CONFIG='b'*64


def receipt(block,words,flags=None):
    return {'schema':'gobshite.synthesis-asr-evidence.v1','session':block.session,
            'native_pcm_sha256':block.pcm_sha256,'native_rate':block.rate,
            'native_channels':block.channels,'native_start':block.start,'native_end':block.end,
            'core_start':block.core_start,'core_end':block.core_end,
            'model_fingerprint':PIN,'training_eligible':False,'analysis_wav_sha256':CONFIG,
            'flags':flags if flags is not None else [],'words':words}


def word(a,b,text,confidence=.95):
    return {'start':a,'end':b,'text':text,'confidence':confidence,
            'inside_core':True,'touches_block_edge':False}


def build(root,prepared,observer):
    return nav.build(root,prepared,ANNOTATION,'synthetic',model_fingerprint=PIN,
                     settings_pin=CONFIG,observe=observer)


def test_native_windows_preserve_clock_and_nonoverlapping_ownership():
    item={'rate':R,'channels':1,'frames':45*R,'wav_sha256':'c'*64}
    pcm=b'\x01\x00'*(45*R)
    blocks=list(nav.windows(item,pcm))
    assert [(b.start,b.core_start,b.core_end,b.end) for b in blocks]==[
        (0,0,20*R,22*R),(18*R,20*R,40*R,42*R),(38*R,40*R,45*R,45*R)]
    assert all(b.pcm==pcm[b.start*2:b.end*2] for b in blocks)


def test_hint_is_coarse_and_contains_no_predicted_reference(reference):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    doc=build(root,prepared,lambda b:receipt(b,[word(R+123,2*R-123,'Brother!')]))
    tasks=nav.validate(prepared,doc,ANNOTATION,'synthetic')
    assert tasks['sample-a','saa-brother']['viewport']==[0,3*R]
    assert tasks['sample-a','saa-ask']['status']=='no-match'
    assert tasks['sample-b','saa-brother']['status']=='unsupported-native-rate'
    assert not doc['fully_model_blind_boundaries']
    assert not doc['training_authorized']
    for row in tasks.values():
        assert set(row)=={'id','family','wav_sha256','status','viewport'}
    html=ui.page(prepared,ANNOTATION,'synthetic',hints=doc)
    embedded=json.loads(html.split('<script id="initial" type="application/json">')[1].split('</script>')[0])
    assert embedded['navigation_hints_sha256']==q.digest(doc)
    assert embedded['tasks'][0]['navigation']['viewport']==[0,3*R]
    assert 'confidence' not in json.dumps(embedded)
    assert 'navigation' not in ui.metadata(prepared,ANNOTATION,'synthetic')['tasks'][0]


@pytest.mark.parametrize('words,flags,status',[
    ([word(R,R+100,'go'),word(2*R,2*R+100,'go')],[],'ambiguous-or-unsafe'),
    ([word(R,R+100,'go',.5)],[],'ambiguous-or-unsafe'),
    ([word(R,R+100,'go')],['bad-timing'],'incomplete-asr'),
    ([],[],'no-match'),
])
def test_unusable_matches_are_not_guessed(reference,words,flags,status):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    doc=build(root,prepared,lambda b:receipt(b,words,flags))
    indexed=nav.validate(prepared,doc,ANNOTATION,'synthetic')
    assert indexed['sample-a','goat']['status']==status
    assert indexed['sample-a','goat']['viewport'] is None


def test_wrong_receipt_and_wrong_hint_protocol_rejected(reference):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    with pytest.raises(ValueError,match='pinned native window'):
        build(root,prepared,lambda b:{**receipt(b,[]),'model_fingerprint':'f'*64})
    doc=build(root,prepared,lambda b:receipt(b,[word(R+123,2*R-123,'brother')]))
    with pytest.raises(ValueError,match='inventory/protocol'):
        nav.validate(prepared,doc,'f'*64,'synthetic')
    bad=copy.deepcopy(doc)
    bad['tasks'][0]['viewport']=[R+123,2*R-123]
    with pytest.raises(ValueError,match='coarse navigation'):
        nav.validate(prepared,bad,ANNOTATION,'synthetic')


def test_assisted_review_digests_and_agreement_separate(reference):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    left=review(prepared)
    doc=build(root,prepared,lambda b:receipt(b,[]))
    assisted={**left,'navigation_hints_sha256':q.digest(doc)}
    assert ui.decision_digest(left,left['decisions'][0])!=ui.decision_digest(assisted,left['decisions'][0])
    resolved=ui.finalise(prepared,assisted,ANNOTATION,'synthetic')
    assert len(saa.annotations(prepared,resolved)[0])==5
    options={'protocol_pin':ANNOTATION,'evidence_class':'synthetic','left_reviewer':'1'*64,
             'right_reviewer':'2'*64,'independence_evidence':'3'*64}
    with pytest.raises(ValueError,match='Do not mix'):
        paired.compare(prepared,left,assisted,**options)
    report=paired.compare(prepared,assisted,assisted,**options)
    assert report['navigation_hints_sha256']==q.digest(doc)
    assert not report['fully_model_blind_boundaries']
    assert not report['adjudication_required']
    assert paired.resolve(prepared,assisted,assisted,report,report_pin=q.digest(report))
