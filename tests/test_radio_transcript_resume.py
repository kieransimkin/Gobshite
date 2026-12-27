"""Resume checks use synthetic receipts; no model weights or network needed."""
import pytest
from gobshite.radio_transcription import validate_receipt


def receipt():
    current={'audio_sha256':'a'*64,'duration_ms':1000}
    cfg={'model':{'model_id':'fixture'},'device':'cpu','vad_mode':'speech'}
    permission='Synthetic test recording.'
    plan_hash='b'*64
    fingerprint='c'*64
    saved={'schema':'gobshite.radio-transcript.v1','capture':current,
           'plan_sha256':plan_hash,'model_fingerprint':fingerprint,'model':cfg['model'],
           'transcription_permission_evidence':permission,'review':'pending',
           'accent_confirmed':False,'training_eligible':False,'transcript':'Fixture speech.',
           'timing_evidence':{'schema':'gobshite.stemlab-speech.v1','crop_sha256':current['audio_sha256'],
               'source_sample_rate':16000,'source_start_frame':0,'source_end_frame':16000,
               'device':'cpu','vad_mode':'speech','stemlab_version':'fixture','flags':[],
               'segments':[{'text':'Fixture speech.','start_seconds':.1,'end_seconds':.5,
                           'words':[{'word':'Fixture','start_seconds':.1,'end_seconds':.3,'probability':.9}]}]}}
    return saved,(current,permission,cfg,plan_hash,fingerprint)


def test_valid_receipt():
    saved,args=receipt()
    validate_receipt(saved,*args)


@pytest.mark.parametrize('key,value', [('transcript','altered'),('review','approved'),
    ('accent_confirmed',True),('training_eligible',True),('transcription_permission_evidence','changed'),
    ('timing_evidence',None),('model',{})])
def test_incomplete_or_altered_receipt(key,value):
    saved,args=receipt()
    saved[key]=value
    with pytest.raises(ValueError,match='receipt'):
        validate_receipt(saved,*args)


@pytest.mark.parametrize('key,value',[('crop_sha256','d'*64),('source_end_frame',32000),
    ('segments',[]),('stemlab_version',''),('flags',None)])
def test_invalid_evidence(key,value):
    saved,args=receipt()
    saved['timing_evidence'][key]=value
    with pytest.raises(ValueError,match='receipt'):
        validate_receipt(saved,*args)


def test_nonfinite_timed_word():
    saved,args=receipt()
    saved['timing_evidence']['segments'][0]['words'][0]['probability']=float('nan')
    with pytest.raises(ValueError,match='receipt'):
        validate_receipt(saved,*args)
