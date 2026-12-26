import hashlib
import json
from types import SimpleNamespace
import wave

import pytest

from gobshite.radio_acoustic import SCHEMA, combine, load_config, read_pcm, window_bounds
from gobshite.radio_qualification import (SCHEMA as QUAL_SCHEMA, evaluate, thresholds,
                                           check_qualification, PROTOCOL, manifest_rows)
from gobshite import radio_qualification as rq


def digest(s):
    return hashlib.sha256(str(s).encode()).hexdigest()


def model(root, labels):
    root.mkdir()
    (root/'config.json').write_text(json.dumps({'id2label':{i:v for i,v in enumerate(labels)}}))
    (root/'preprocessor_config.json').write_text('{}')
    (root/'model.safetensors').write_bytes(b'mock weights')
    return {'path':str(root),'model_id':'fixture','revision':'a'*40}


def test_exact_dialect_labels_and_model_fingerprint(owned_tmp):
    cfg={'schema':SCHEMA,'speech':model(owned_tmp/'speech',['Speech','Music','Singing']),
         'accent':model(owned_tmp/'accent',['scouse','Northern English','geordie']),
         'dialects':{'scouse':'scouse','geordie':'geordie'},'window_seconds':5,
         'speech_event_threshold':.5,'music_event_threshold':.25}
    p=owned_tmp/'config.json'
    p.write_text(json.dumps(cfg))
    _,before=load_config(p)
    (owned_tmp/'accent'/'model.safetensors').write_bytes(b'changed')
    assert load_config(p)[1]!=before
    cfg['dialects']={'scouse':'Northern English'}
    p.write_text(json.dumps(cfg))
    with pytest.raises(ValueError,match='Broad or ambiguous'):
        load_config(p)
    cfg['dialects']={'brighton-town-boy':'scouse'}
    p.write_text(json.dumps(cfg))
    with pytest.raises(ValueError,match='Broad or ambiguous'):
        load_config(p)


def test_complete_window_coverage_and_conservative_scores():
    bounds=window_bounds(16000*11,5)
    assert bounds[0][0]==0 and bounds[-1][1]==16000*11
    assert all(b==c for (a,b),(c,d) in zip(bounds,bounds[1:]))
    assert combine([{'clean':True,'accent':.99,'frames':100},
                    {'clean':True,'accent':.2,'frames':100},
                    {'clean':False,'accent':0,'frames':100}],300)==(2/3,.2)
    assert combine([{'clean':False,'accent':0,'frames':100}],100)==(0.,0.)


def outcomes():
    rows=[]
    for label in rq.LABELS:
        for i in range(30):
            rows.append({'sha256':digest((label,i)),'label':label,'group':digest((label,i//3)),
                         'speech_score':0. if label=='non-speech' else 1.,
                         'accent_score':.99 if label=='target' else .1})
    return rows


def test_qualification_requires_negatives_and_independent_groups():
    rows=outcomes()
    limits=thresholds(.9,.85)
    assert evaluate(rows,limits)['passes']
    for r in rows:
        if r['label']=='other-accent':
            r['accent_score']=.99
    assert not evaluate(rows,limits)['passes']
    with pytest.raises(ValueError,match='Incomplete'):
        evaluate([r for r in rows if r['label']!='non-speech'],limits)
    for r in rows:
        if r['label']=='target':
            r['group']=digest('one speaker')
    with pytest.raises(ValueError,match='Incomplete'):
        evaluate(rows,limits)


def test_receipt_is_bound_to_model_runtime_dialect_and_thresholds(owned_tmp,monkeypatch):
    runtime={'device':'cpu','torch':'test','transformers':'test'}
    monkeypatch.setattr(rq,'runtime',lambda scorer:runtime)
    scorer=SimpleNamespace(fingerprint='a'*64)
    rows=outcomes()
    limits=thresholds(.9,.85)
    report={'schema':QUAL_SCHEMA,'protocol':PROTOCOL,'dialect':'scouse',
            'fingerprint':scorer.fingerprint,'runtime':runtime,'thresholds':limits,
            'training_authorized':False,'outcomes':rows,'metrics':evaluate(rows,limits)}
    path=owned_tmp/'qualification.json'
    path.write_text(json.dumps(report))
    assert check_qualification(path,scorer,'scouse',.9,.85)
    with pytest.raises(PermissionError):
        check_qualification(path,scorer,'scouse',.9,.8)
    with pytest.raises(PermissionError):
        check_qualification(path,scorer,'geordie',.9,.85)
    report['metrics']['precision']=0.
    path.write_text(json.dumps(report))
    with pytest.raises(PermissionError):
        check_qualification(path,scorer,'scouse',.9,.85)


def test_pcm_requires_exact_format(owned_tmp):
    path=owned_tmp/'clip.wav'
    with wave.open(str(path),'wb') as f:
        f.setparams((1,2,16000,0,'NONE','not compressed'))
        f.writeframes(b'\\0\\0'*48000)
    # Replace the fixture with actual PCM rather than an encoded escape sequence.
    with wave.open(str(path),'wb') as f:
        f.setparams((1,2,16000,0,'NONE','not compressed'))
        f.writeframes(bytes(96000))
    assert len(read_pcm(path))==96000
    with wave.open(str(path),'wb') as f:
        f.setparams((2,2,16000,0,'NONE','not compressed'))
        f.writeframes(bytes(192000))
    with pytest.raises(ValueError,match='mono'):
        read_pcm(path)
