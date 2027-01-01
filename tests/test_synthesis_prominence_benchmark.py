"""Synthetic evaluator contracts; no independently annotated real audio."""
import copy
import pytest

from gobshite import synthesis_prominence_benchmark as bench
from test_synthesis_vowel_occupancy import fixture,cluster,R

PCM='a'*64
WAV='b'*64
PIPE='c'*64


def inputs():
    obs=fixture()
    shared=dict(native_pcm_sha256=PCM,session='local',native_start=0,
                native_end=3*R,analysis_wav_sha256=WAV)
    obs.update(schema='gobshite.synthesis-acoustic-evidence.v1',session='local',
        native_pcm_sha256=PCM,channels=1,core_start=0,core_end=3*R,training_eligible=False,
        analysis={'wav_sha256':WAV})
    for field in ('asr','phones','diarization'):
        obs[field].update(shared)
    frames=[]
    for i,row in enumerate(obs['phones']['words']):
        v=row['variants'][0]['intervals'][1]
        if i==2:
            v['end']+=80*R//1000
        for p in range(v['start'],v['end'],16*R//1000):
            frames.append(dict(frame=p,confidence=.95,f0_hz=130 if i==2 else 100,
                               loudness_db=-24 if i==2 else -30))
    obs['pitch']={'frames':frames,'provenance':{'crop_sha256':WAV}}
    case=dict(pcm_sha256=PCM,source_group_sha256='d'*64,speaker_group_sha256='e'*64,
        rate=R,channels=1,start=0,end=3*R,words=[dict(start=w['start'],end=w['end'],
        label='prominent' if i==2 else 'not-prominent') for i,w in enumerate(obs['asr']['words'])])
    reference=dict(schema=bench.REFERENCE,label_task='perceived-word-prominence',held_out=True,
        training_authorized=False,pipeline_sha256=PIPE,
        rights_evidence='Synthetic test data only, not a real rights assertion.',
        independence_evidence='Synthetic reference contract fixture, not real evaluation.',
        annotation_evidence='Synthetic labels for checking metric arithmetic only.',
        excluded={k:[] for k in ('pcm_sha256','source_group_sha256','speaker_group_sha256')},cases=[case])
    bundle=dict(schema=bench.PREDICTIONS,reference_sha256=bench.digest(reference),
        pipeline_sha256=PIPE,training_authorized=False,cases=[dict(pcm_sha256=PCM,
        observation_sha256=bench.digest(obs),observation=obs)])
    return reference,bundle


def evaluate(ref,bundle):
    bundle['reference_sha256']=bench.digest(ref)
    return bench.evaluate(ref,bundle,reference_sha256=bench.digest(ref),
                          observations_sha256=bench.digest(bundle),cluster=cluster)


def test_shared_detector_and_metrics():
    ref,bundle=inputs()
    result=evaluate(ref,bundle)
    assert result['coverage']==1 and result['primary_rule']=='two-of-three'
    assert result['masks_by_label']['prominent']==[0]*7+[1]
    assert result['rules']['two-of-three']['strict_balanced_accuracy']==1
    assert result['qualification_passed'] is False and result['training_authorized'] is False
    assert PCM not in repr(result)


def test_missing_clip_stays_in_denominator():
    ref,bundle=inputs()
    case=copy.deepcopy(ref['cases'][0]); case['pcm_sha256']='f'*64
    ref['cases'].append(case)
    result=evaluate(ref,bundle)
    assert result['missing_clips']==1 and result['labelled_words']==6 and result['coverage']==.5
    rule=result['rules']['two-of-three']
    assert rule['conditional_balanced_accuracy']==1 and rule['strict_balanced_accuracy']==.5
    assert rule['abstain_positive']==1 and rule['abstain_negative']==2


def test_uncertain_and_misaligned_words_are_separate():
    ref,bundle=inputs()
    words=ref['cases'][0]['words']
    words[0]['label']='uncertain'
    words[2]['end']=words[2]['start']+R//10
    result=evaluate(ref,bundle)
    assert result['uncertain_reference_words']==1 and result['coverage']==.5
    assert result['unmatched_predictions']==1
    assert result['rules']['two-of-three']['abstain_positive']==1
    assert result['rules']['two-of-three']['conditional_balanced_accuracy'] is None


@pytest.mark.parametrize('field',['pcm_sha256','source_group_sha256','speaker_group_sha256'])
def test_declared_heldout_overlap_rejected(field):
    ref,bundle=inputs(); ref['excluded'][field]=[ref['cases'][0][field]]
    with pytest.raises(ValueError,match='overlaps'):
        evaluate(ref,bundle)


def test_tampered_observation_and_pins_rejected():
    ref,bundle=inputs(); bundle['cases'][0]['observation']['pitch']['frames'][0]['confidence']=.1
    with pytest.raises(ValueError,match='changed observation'):
        evaluate(ref,bundle)
    ref,bundle=inputs()
    with pytest.raises(ValueError,match='input pin'):
        bench.evaluate(ref,bundle,reference_sha256='f'*64,
                       observations_sha256=bench.digest(bundle),cluster=cluster)
    row=bundle['cases'][0]; row['observation']['pitch']['provenance']['crop_sha256']='f'*64
    row['observation_sha256']=bench.digest(row['observation'])
    with pytest.raises(ValueError,match='Pitch observation provenance'):
        evaluate(ref,bundle)


def test_reject_lexical_stress_and_overlapping_reference_words():
    ref,bundle=inputs(); ref['label_task']='lexical-stress'
    with pytest.raises(ValueError,match='word prominence'):
        evaluate(ref,bundle)
    ref,bundle=inputs(); ref['cases'][0]['words'][1]['start']=ref['cases'][0]['words'][0]['end']-1
    with pytest.raises(ValueError,match='word interval'):
        evaluate(ref,bundle)


def test_channel_clock_and_duplicate_observation_rejected():
    ref,bundle=inputs()
    ref['cases'][0]['channels']=2
    with pytest.raises(ValueError,match='native source'):
        evaluate(ref,bundle)
    ref,bundle=inputs()
    bundle['cases'].append(copy.deepcopy(bundle['cases'][0]))
    with pytest.raises(ValueError,match='inventory'):
        evaluate(ref,bundle)
