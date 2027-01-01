"""Synthetic WAV and native-clock preflight tests; no corpus data."""
import copy
import hashlib
import wave

import pytest

from gobshite import synthesis_ivie_preflight as pre
from gobshite import synthesis_ivie_import as ivie
from gobshite import synthesis_prominence_benchmark as bench
from gobshite import synthesis_vowel_occupancy as vowel
from test_synthesis_ivie_import import fixture,build
from test_synthesis_prominence_benchmark import inputs,evaluate
from test_synthesis_vowel_occupancy import cluster


def native_fixture(root,rate=16000):
    plan,_=fixture(root)
    pcm=bytes(rate*3*2)
    with wave.open(str(root/'sample.wav'),'wb') as audio:
        audio.setparams((1,2,rate,rate*3,'NONE','not compressed'))
        audio.writeframes(pcm)
    row=plan['cases'][0]
    row['wav']['sha256']=hashlib.sha256((root/'sample.wav').read_bytes()).hexdigest()
    row['end']=3*rate
    row['reviewed_spans']=[dict(start=i*rate,end=(i+1)*rate,kind='word') for i in range(3)]
    inventory=dict(schema=pre.SCHEMA,terms_acknowledged=True,training_authorized=False,
        rights_evidence=plan['rights_evidence'],recordings=[{**{k:row[k] for k in (
            'region','style','source_group_sha256','speaker_group_sha256')},
            **{k:row[k]['path'] for k in pre.FIELDS}}])
    return plan,inventory,pcm


def audit(root,inventory):
    return pre.audit(root,inventory,inventory_sha256=bench.digest(inventory))


def test_native_16k_preflight_and_import(tmp_path):
    plan,inventory,pcm=native_fixture(tmp_path)
    report=audit(tmp_path,inventory)
    row,=report['recordings']
    assert row['status']=='needs-independent-word-review'
    assert row['clock']==dict(rate=16000,channels=1,frames=48000,sample_width=2)
    assert row['known_mark_counts']=={'P':1,'%':1,'#':1}
    assert row['assets']=={k:plan['cases'][0][k] for k in pre.FIELDS}
    assert report['review_required'] and not report['training_authorized']
    assert 'first' not in repr(report)
    ref=build(tmp_path,plan)
    assert ref['cases'][0]['rate']==16000
    assert ref['cases'][0]['pcm_sha256']==hashlib.sha256(pcm).hexdigest()
    ref['label_task']='perceived-word-prominence'
    with pytest.raises(ValueError,match='native clock'):
        bench.reference_cases(ref)


def test_missing_invalid_and_unsupported_assets(tmp_path):
    _,inventory,_=native_fixture(tmp_path,8000)
    assert audit(tmp_path,inventory)['status_counts']=={'unsupported-native-format':1}
    _,inventory,_=native_fixture(tmp_path)
    (tmp_path/'prom.lab').unlink()
    assert audit(tmp_path,inventory)['recordings'][0]['missing']==['prominence']
    (tmp_path/'prom.lab').write_text('nfields 1\n#\n0.5 100 X\n')
    assert audit(tmp_path,inventory)['status_counts']=={'unsupported-annotation-label':1}
    (tmp_path/'prom.lab').write_text('nfields 1\n#\n4.0 100 P\n')
    assert audit(tmp_path,inventory)['status_counts']=={'invalid-annotation-clock-or-format':1}


def test_preflight_budget_path_and_pin(tmp_path,monkeypatch):
    _,inventory,_=native_fixture(tmp_path)
    with pytest.raises(ValueError,match='pin'):
        pre.audit(tmp_path,inventory,inventory_sha256='f'*64)
    bad=copy.deepcopy(inventory); bad['recordings'][0]['wav']='../outside.wav'
    with pytest.raises(ValueError,match='asset path'):
        audit(tmp_path,bad)
    monkeypatch.setattr(ivie,'MAX_TOTAL',10)
    with pytest.raises(ValueError,match='budget'):
        audit(tmp_path,inventory)


def test_16k_cues_use_original_clock_only_for_ivie():
    ref,bundle=inputs()
    obs=bundle['cases'][0]['observation']
    def scale(obj):
        if isinstance(obj,dict):
            for k,v in obj.items():
                if k in ('start','end','native_start','native_end','core_start','core_end','frame'):
                    obj[k]=v*2//3
                elif k=='rate':
                    obj[k]=16000
                else:
                    scale(v)
        elif isinstance(obj,list):
            for x in obj:
                scale(x)
    scale(ref['cases']); scale(obs)
    bundle['cases'][0]['observation_sha256']=bench.digest(obs)
    assert vowel.describe(obs,cluster=cluster) is None
    with pytest.raises(ValueError,match='native clock'):
        evaluate(ref,bundle)
    ref['label_task']=ivie.TASK
    report=evaluate(ref,bundle)
    assert report['coverage']==1
    assert report['rules']['two-of-three']['strict_balanced_accuracy']==1
