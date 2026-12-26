import hashlib
import json
import wave
from collections import defaultdict

import pytest

from gobshite.accent_training import SCHEMA, manifest_rows, metrics, plan, weights


def fixture(root):
    cases=[]
    for split,n,groups in [('train',20,5),('dev',10,3)]:
        for label in ('scouse','other-accent'):
            for i in range(n):
                j=len(cases)
                path=root/f'clip-{j}.wav'
                with wave.open(str(path),'wb') as w:
                    w.setparams((1,2,16000,0,'NONE','not compressed'))
                    w.writeframes(j.to_bytes(2,'little')+bytes(95998))
                cases.append({'audio':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                              'label':label,'split':split,'speaker_group':f'{label}-{split}-{i%groups}',
                              'source_group':f'{label}-{split}-source-{i%groups}',
                              'reviewer':'fixture reviewer','attribution_evidence':'Synthetic fixture label, not authentic speech.',
                              'rights_evidence':'Original synthetic test fixture.',
                              'allow_training':True})
    obj={'schema':SCHEMA,'labels':['scouse','other-accent'],
         'independence_evidence':'Synthetic disjoint test groups, not real speakers.',
         'cases':cases}
    path=root/'manifest.json'
    path.write_text(json.dumps(obj))
    return path,obj


def test_manifest_plan(owned_tmp):
    path,obj=fixture(owned_tmp)
    result=plan(path)
    assert result['cases']==60 and not result['training_started']
    assert result['coverage']['train']['scouse']=={'clips':20,'speaker_groups':5}
    assert result['coverage']['dev']['other-accent']=={'clips':10,'speaker_groups':3}


@pytest.mark.parametrize('field,error,match',[
    ('speaker_group',ValueError,'Speaker group crosses'),
    ('source_group',ValueError,'Source group crosses'),
    ('allow_training',PermissionError,'explicit training permission'),
    ('sha256',ValueError,'Duplicate or changed'),
])
def test_invalid_manifest(owned_tmp,field,error,match):
    path,obj=fixture(owned_tmp)
    train=next(r for r in obj['cases'] if r['split']=='train')
    dev=next(r for r in obj['cases'] if r['split']=='dev')
    dev[field]=False if field=='allow_training' else train[field]
    path.write_text(json.dumps(obj))
    with pytest.raises(error,match=match):
        manifest_rows(path)


def test_balancing():
    records=[{'label':'scouse','speaker_group':'a'}]*3+[
        {'label':'scouse','speaker_group':'b'},{'label':'other-accent','speaker_group':'c'}]
    totals=defaultdict(float)
    for r,w in zip(records,weights(records)):
        totals[(r['label'],r['speaker_group'])]+=w
    assert totals[('scouse','a')]==pytest.approx(.5)
    assert totals[('scouse','b')]==pytest.approx(.5)
    assert totals[('other-accent','c')]==pytest.approx(1.)
    result=metrics(records,['scouse']*3+['other-accent','other-accent'],['scouse','other-accent'])
    assert result['accuracy']==.8
    assert result['classes']['scouse']['recall']==.75
    assert result['classes']['scouse']['speaker_balanced_recall']==.5
    assert result['speaker_balanced_macro_recall']==.75


def test_local_training_receipt_overlap(owned_tmp):
    from gobshite.accent_training import digest
    from gobshite.radio_acoustic import model_receipt
    from gobshite.radio_qualification import local_training_receipt
    checkpoint=owned_tmp/'model'
    checkpoint.mkdir()
    (checkpoint/'config.json').write_text('{}')
    (checkpoint/'preprocessor_config.json').write_text('{}')
    (checkpoint/'model.safetensors').write_bytes(b'fixture')
    files=model_receipt(checkpoint)
    model={'path':str(checkpoint),'model_id':'gobshite-local/wavlm-regional','revision':digest(files)}
    h=hashlib.sha256(b'audio').hexdigest()
    g=hashlib.sha256(b'group').hexdigest()
    receipt={'schema':'gobshite.accent-training-result.v1','model':model,'model_files':files,
             'reload_verified':True,'input_audio_hashes':[h],'input_group_hashes':[g]}
    (owned_tmp/'training-result.jsonl').write_text(json.dumps(receipt))
    cfg={'accent':model}
    assert local_training_receipt(cfg,[(None,{'sha256':'b'*64,'group':'unseen'})])
    with pytest.raises(PermissionError,match='overlaps'):
        local_training_receipt(cfg,[(None,{'sha256':h,'group':'unseen'})])
    with pytest.raises(PermissionError,match='overlaps'):
        local_training_receipt(cfg,[(None,{'sha256':'b'*64,'group':'group'})])
