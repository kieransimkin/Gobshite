"""Consumer-side conformance tests against the real producer projection."""
import copy

import pytest

from gobshite.synthesis_annotation_contract import annotation_view, digest
from test_synthesis_review_annotations import fixture, validate, clip, SOURCE, OBS


def entry():
    bundle,review=fixture()
    validate(bundle,review)
    annotations=clip(bundle,review)
    record=dict(source=SOURCE,candidate=dict(start=12500,end=16500,text='hello there'),
        observations=dict(observation_sha256=OBS),
        reviewed_candidate_evidence=dict(words=review['turns'][0]['words'][1:3]),
        review_annotations=annotations)
    final=dict(decision='approved',transcript='hello there')
    return dict(id=digest(record),record=copy.deepcopy(record),review=final,
        review_sha256=digest(final),audio=dict(sample_rate=48000,frames=4000))


def test_exact_consumer_view_and_unchanged_input():
    e=entry()
    original=copy.deepcopy(e)
    view=annotation_view(e)
    assert e==original
    assert view['source_scope']==[12500,16500]
    assert view['coordinate_system']=='clip-relative-native-frames'
    assert view['sample_rate']==48000
    assert view['staged_transcript']=='hello there'
    assert view['final_transcript_matches'] is True
    assert view['staged_words'][0]==dict(bundle_word_index=1,text='hello',start=500,end=1500,
        phones=[dict(phone='ə',start=500,end=900),dict(phone='ɹ',start=900,end=1500)])
    assert [(r['start'],r['end']) for r in view['acoustic_intervals']]==[(0,2000),(2000,4000)]
    assert view['bundle_sha256']==e['record']['review_annotations']['bundle_sha256']
    assert view['revisions']==e['record']['review_annotations']['revisions']
    assert view['phone_boundaries_independently_verified'] is view['acoustic_scores_calibrated'] is view['training_authorized'] is False


def test_corrected_text_keeps_only_staged_timing():
    e=entry()
    e['review']['transcript']='corrected text'
    e['review_sha256']=digest(e['review'])
    v=annotation_view(e)
    assert v['final_transcript_matches'] is False
    assert v['staged_transcript']=='hello there'
    assert 'words' not in v and 'final_words' not in v
    assert [w['text'] for w in v['staged_words']]==['hello','there']


def test_legacy_entry_has_no_preserved_timing():
    e=entry()
    del e['record']['review_annotations']
    e['id']=digest(e['record'])
    assert annotation_view(e) is None


@pytest.mark.parametrize('change',['scope','rate','observation','binding','revision','index','word','phone-gap',
    'phone-label','phone-overrun','acoustic-gap','acoustic-defect','authority','calibrated','wrong-referent','extra'])
def test_semantic_errors_rejected_even_with_new_record_digest(change):
    e=entry()
    a=e['record']['review_annotations']
    if change=='scope':a['scope'][0]-=1
    elif change=='rate':a['sample_rate']=44100
    elif change=='observation':a['binding']['observation_sha256']='0'*64
    elif change=='binding':a['binding']['frames']+=1
    elif change=='revision':a['revisions']['phonetic']['revision']=True
    elif change=='index':a['words'][1]['bundle_word_index']=1
    elif change=='word':a['words'][0]['text']='wrong'
    elif change=='phone-gap':a['words'][0]['phones'][1]['start']+=1
    elif change=='phone-label':a['words'][0]['phones'][0]['phone']='i'
    elif change=='phone-overrun':a['words'][0]['phones'][1]['end']+=1
    elif change=='acoustic-gap':a['acoustic_intervals'][1]['start']+=1
    elif change=='acoustic-defect':a['acoustic_intervals'][0]['music']='uncertain'
    elif change=='authority':a['phone_boundaries_independently_verified']=True
    elif change=='calibrated':a['acoustic_scores_calibrated']=True
    elif change=='wrong-referent':a['applies_to']='final-transcript'
    else:a['training_authorized']=True
    e['id']=digest(e['record'])
    with pytest.raises(ValueError):annotation_view(e)


@pytest.mark.parametrize('change',['record-pin','review-pin','audio-rate','audio-frames'])
def test_entry_identity_and_native_audio_clock(change):
    e=entry()
    if change=='record-pin':e['id']='0'*64
    elif change=='review-pin':e['review_sha256']='0'*64
    elif change=='audio-rate':e['audio']['sample_rate']=44100
    else:e['audio']['frames']=3999
    with pytest.raises(ValueError):annotation_view(e)


def test_unassessed_margins_not_fabricated():
    e=entry()
    a=e['record']['review_annotations']
    a['acoustic_intervals'][0]['start']=13000
    a['acoustic_intervals'][-1]['end']=16000
    e['id']=digest(e['record'])
    v=annotation_view(e)
    assert [(r['start'],r['end']) for r in v['acoustic_intervals']]==[(500,2000),(2000,3500)]
