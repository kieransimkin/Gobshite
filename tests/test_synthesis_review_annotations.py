"""Synthetic saved bundle and clip projection tests; no participant data."""
import copy

import pytest

from gobshite import synthesis_qualification as q
from gobshite import synthesis_review_annotations as annotations
from gobshite import youtube_review_bundle as bundles
from gobshite import youtube_review_draft as drafts
from gobshite import youtube_phonetic_draft as phonetic
from gobshite import youtube_acoustic_draft as acoustic

SOURCE={'start':10000,'end':20000,'rate':48000}
OBS='c'*64
BOUND=drafts.binding('a'*64,'b'*64,OBS,10000,10000)


def fixture():
    def receipt(schema,**kw):
        r=dict(schema=schema,binding=BOUND,revision=2,human_confirmation_declared=True,
               training_authorized=False,**kw)
        return dict(record=r,draft_sha256=q.digest(r))
    words=[dict(text='before',start='1000',end='2000'),
           dict(text='hello',start='3000',end='4000'),
           dict(text='there',start='5000',end='6000'),
           dict(text='after',start='7000',end='8000')]
    t=receipt(drafts.SCHEMA,rows=words)
    p=receipt(phonetic.SCHEMA,transcript_sha256=t['draft_sha256'],rows=[
        dict(word_index=i,status='annotated',phones=[
            dict(phone='ə',start=int(w['start']),end=int(w['start'])+400),
            dict(phone='ɹ',start=int(w['start'])+400,end=int(w['end']))])
        for i,w in enumerate(words)])
    a=receipt(acoustic.SCHEMA,intervals=[
        dict(start=0,end=4500,background='clean',overlap='absent',music='absent',clipping='not-audible',clarity='clear'),
        dict(start=4500,end=10000,background='clean',overlap='absent',music='absent',clipping='not-audible',clarity='clear')])
    bundle=dict(schema=bundles.SCHEMA,binding=BOUND,transcript=t,acoustic=a,phonetic=p,
                training_authorized=False,submission_authorized=False)
    review=dict(observation_sha256=OBS,turns=[dict(words=[
        dict(text=w['text'],start=10000+int(w['start']),end=10000+int(w['end']),phones=['ə','ɹ'])
        for w in words])])
    return copy.deepcopy(bundle),review


def validate(bundle,review,*,pin=None,source=SOURCE,obs=OBS):
    annotations.validate_bundle(bundle,q.digest(bundle) if pin is None else pin,source,obs,review)


def clip(bundle,review):
    return annotations.project(bundle,q.digest(bundle),SOURCE,
        dict(start=12500,end=16500,text='hello there'),dict(words=review['turns'][0]['words'][1:3]))


def repin(bundle,name):
    bundle[name]['draft_sha256']=q.digest(bundle[name]['record'])


def test_exact_scoped_words_phones_and_listening_intervals():
    bundle,review=fixture()
    validate(bundle,review)
    out=clip(bundle,review)
    assert out['schema']==annotations.SCHEMA and out['bundle_sha256']==q.digest(bundle)
    assert out['scope']==[12500,16500] and out['sample_rate']==48000
    assert out['coordinate_system']=='absolute-native-source-frames'
    assert out['applies_to']=='staged-transcript'
    assert out['phone_boundaries_independently_verified'] is out['acoustic_scores_calibrated'] is out['training_authorized'] is False
    assert out['binding']==BOUND
    assert out['revisions']=={k:dict(sha256=bundle[k]['draft_sha256'],revision=2)
                              for k in ('transcript','acoustic','phonetic')}
    assert [w['text'] for w in out['words']]==['hello','there']
    assert [w['bundle_word_index'] for w in out['words']]==[1,2]
    assert out['words'][0]['phones']==[dict(phone='ə',start=13000,end=13400),dict(phone='ɹ',start=13400,end=14000)]
    assert [(r['start'],r['end']) for r in out['acoustic_intervals']]==[(12500,14500),(14500,16500)]
    assert clip(bundle,review)==out


@pytest.mark.parametrize('change',['pin','clock','observation','receipt','revision','confirmation','training','transcript-pin'])
def test_invalid_bindings_and_receipts_rejected(change):
    b,r=fixture()
    kwargs={}
    if change=='pin':kwargs['pin']='0'*64
    elif change=='clock':kwargs['source']={**SOURCE,'end':20001}
    elif change=='observation':kwargs['obs']='0'*64
    elif change=='receipt':b['acoustic']['draft_sha256']='0'*64
    elif change=='revision':b['phonetic']['record']['revision']=True;repin(b,'phonetic')
    elif change=='confirmation':b['acoustic']['record']['human_confirmation_declared']=False;repin(b,'acoustic')
    elif change=='training':b['training_authorized']=True
    else:b['phonetic']['record']['transcript_sha256']='0'*64;repin(b,'phonetic')
    with pytest.raises(ValueError):validate(b,r,**kwargs)


@pytest.mark.parametrize('change',['gap','uncertain','acoustic-gap','acoustic-defect'])
def test_readiness_cannot_be_bypassed_by_rehashing(change):
    b,r=fixture()
    if change=='gap':
        b['phonetic']['record']['rows'][1]['phones'][0]['end']-=1;repin(b,'phonetic')
    elif change=='uncertain':
        b['phonetic']['record']['rows'][1].update(status='uncertain',phones=[]);repin(b,'phonetic')
    elif change=='acoustic-gap':
        b['acoustic']['record']['intervals'][1]['start']+=1;repin(b,'acoustic')
    else:
        b['acoustic']['record']['intervals'][1]['music']='uncertain';repin(b,'acoustic')
    with pytest.raises(ValueError,match='Outstanding'):validate(b,r)


@pytest.mark.parametrize('change',['text','clock','phones'])
def test_independent_evidence_must_match_exactly(change):
    b,r=fixture()
    w=r['turns'][0]['words'][1]
    if change=='text':w['text']='different'
    elif change=='clock':w['end']+=1
    else:w['phones']=['i']
    with pytest.raises(ValueError,match='differ'):validate(b,r)


def test_projection_refuses_partial_word_or_mismatched_selected_evidence():
    b,r=fixture()
    validate(b,r)
    with pytest.raises(ValueError,match='cuts'):
        annotations.project(b,q.digest(b),SOURCE,dict(start=13500,end=16500,text='hello there'),
                            dict(words=r['turns'][0]['words'][1:3]))
    with pytest.raises(ValueError,match='differ'):
        annotations.project(b,q.digest(b),SOURCE,dict(start=12500,end=16500,text='hello there'),
                            dict(words=r['turns'][0]['words'][:2]))
    with pytest.raises(ValueError,match='transcript differs'):
        annotations.project(b,q.digest(b),SOURCE,dict(start=12500,end=16500,text='corrected text'),
                            dict(words=r['turns'][0]['words'][1:3]))
