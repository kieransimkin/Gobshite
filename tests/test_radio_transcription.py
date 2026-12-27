from datetime import datetime, timezone
import json
import pytest

from gobshite.radio_bootstrap import bootstrap
from gobshite.radio_review import clip_record
from gobshite.radio_transcription import transcribe, SCHEMA
from test_radio_bootstrap import setup, fake_capture


def fixture(root):
    p=setup(root)
    captures=root/'radio'
    bootstrap(p,captures,capture_fn=fake_capture(),
              clock=lambda:datetime(2026,12,26,10,10,tzinfo=timezone.utc),sleep=lambda _:None)
    model=root/'model'
    model.mkdir()
    for name in ('model.bin','config.json','tokenizer.json'):
        (model/name).write_bytes(b'fixture')
    rows=[clip_record(captures,p.relative_to(captures)) for p in sorted(captures.glob('clip-*'))]
    obj={'schema':SCHEMA,'model':{'path':str(model),'model_id':'fixture','revision':'a'*40},
         'device':'cpu','vad_mode':'speech','clips':[
             {**{k:r[k] for k in ('clip','audio_sha256','receipt_sha256','bootstrap_sha256')},
              'transcription_permission_evidence':'Original synthetic audio for testing.'} for r in rows]}
    path=root/'transcribe.json'
    path.write_text(json.dumps(obj))
    return captures,path,obj


def fake_asr(path,model,device,*,vad_mode):
    return {'device':device,'vad_mode':vad_mode,'language':'en',
            'repetition_diagnostics':{'suspicious_decoder_repetition':False},
            'segments':[{'start':0.1,'end':0.5,'text':'Fixture speech.',
              'words':[{'start':0.1,'end':0.5,'word':'Fixture','probability':.9}]}]},'fixture'


def test_resumable_transcription_retains_source_clock(owned_tmp):
    captures,plan,obj=fixture(owned_tmp)
    out=owned_tmp/'transcripts'
    result=transcribe(captures,plan,out,limit=1,analyser=fake_asr)
    assert result['counts']=={'transcribed':1,'remaining':1}
    saved=json.loads(next(out.glob('*.json')).read_text())
    assert saved['transcript']=='Fixture speech.'
    assert saved['timing_evidence']['segments'][0]['start_seconds']==.1
    assert saved['timing_evidence']['crop_sha256']==saved['capture']['audio_sha256']
    assert saved['review']=='pending' and not saved['training_eligible']
    assert transcribe(captures,plan,out,limit=1,analyser=fake_asr)['counts']=={'existing':1,'transcribed':1}
    assert transcribe(captures,plan,out,analyser=fake_asr)['counts']=={'existing':2}


def test_permission_and_capture_tampering_blocked(owned_tmp):
    captures,plan,obj=fixture(owned_tmp)
    obj['clips'][0]['transcription_permission_evidence']=''
    plan.write_text(json.dumps(obj))
    with pytest.raises(PermissionError):
        transcribe(captures,plan,owned_tmp/'out',analyser=fake_asr)
    obj['clips'][0]['transcription_permission_evidence']='Original synthetic audio for testing.'
    plan.write_text(json.dumps(obj))
    (captures/'clip-0001'/'sample.wav').write_bytes(b'changed')
    with pytest.raises(ValueError,match='hash mismatch'):
        transcribe(captures,plan,owned_tmp/'out',analyser=fake_asr)
