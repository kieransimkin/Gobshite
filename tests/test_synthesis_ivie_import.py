"""Synthetic IViE-format fixtures, not real corpus data."""
import hashlib
import wave

import pytest

from gobshite import synthesis_ivie_import as ivie
from gobshite import synthesis_prominence_benchmark as bench

R=24000


def test_tier_decimal_clock_and_original_labels():
    assert ivie.tier(b'nfields 1\n#\n0.125 100 P\n0.500 100 %\n',R,R)==[(3000,'P'),(12000,'%')]
    with pytest.raises(ValueError,match='colliding'):
        ivie.tier(b'nfields 1\n#\n0.10000 100 P\n0.10001 100 P\n',R,R)
    with pytest.raises(ValueError,match='outside'):
        ivie.tier(b'nfields 1\n#\n2.0 100 P\n',R,R)


def test_reviewed_starts_and_hesitations():
    ends=[(100,'first'),(200,'second'),(300,'third')]
    review=[dict(start=10,end=100,kind='word'),dict(start=120,end=200,kind='word'),
            dict(start=210,end=300,kind='word')]
    assert ivie.labels(ends,[(50,'P'),(100,'%'),(150,'#')],review,0,300)==[
        dict(start=10,end=100,label='prominent'),dict(start=120,end=200,label='uncertain'),
        dict(start=210,end=300,label='not-prominent')]
    with pytest.raises(ValueError,match='unambiguous'):
        ivie.labels(ends,[(110,'P')],review,0,300)
    with pytest.raises(ValueError,match='every orthographic'):
        ivie.labels(ends,[],review[1:],0,300)
    with pytest.raises(ValueError,match='Unsupported'):
        ivie.labels(ends,[(50,'X')],review,0,300)


def fixture(root):
    pcm=bytes(3*R*2)
    with wave.open(str(root/'sample.wav'),'wb') as out:
        out.setparams((1,2,R,3*R,'NONE','not compressed'))
        out.writeframes(pcm)
    (root/'words.lab').write_text('nfields 1\n#\n1.0 100 first\n2.0 100 second\n3.0 100 third\n')
    (root/'prom.lab').write_text('nfields 1\n#\n0.5 100 P\n1.5 100 #\n2.0 100 %\n')
    def spec(name):
        return dict(path=name,sha256=hashlib.sha256((root/name).read_bytes()).hexdigest())
    plan=dict(schema=ivie.SCHEMA,training_authorized=False,terms_acknowledged=True,
        pipeline_sha256='a'*64,rights_evidence='Synthetic WAV and labels, not actual IViE data.',
        independence_evidence='Synthetic test fixture with no development overlap.',
        annotation_evidence='Synthetic reviewed native word spans for contract checks.',
        excluded={k:[] for k in ('pcm_sha256','speaker_group_sha256','source_group_sha256')},
        cases=[dict(wav=spec('sample.wav'),orthographic=spec('words.lab'),prominence=spec('prom.lab'),
            source_group_sha256='b'*64,speaker_group_sha256='c'*64,region='leeds',style='passage',
            complete_annotation_reviewed=True,start=0,end=3*R,
            reviewed_spans=[dict(start=i*R,end=(i+1)*R,kind='word') for i in range(3)])])
    return plan,pcm


def build(root,plan):
    return ivie.build(root,plan,plan_sha256=bench.digest(plan))


def test_local_reference_and_strata(tmp_path):
    plan,pcm=fixture(tmp_path)
    ref=build(tmp_path,plan)
    case,=ref['cases']
    assert ref['label_task']==ivie.TASK
    assert case['pcm_sha256']==hashlib.sha256(pcm).hexdigest()
    assert [r['label'] for r in case['words']]==['prominent','uncertain','not-prominent']
    assert ref['ivie_import']['strata']==[dict(region='leeds',style='passage',clips=1,
        source_groups=1,speaker_groups=1)]
    assert not ref['training_authorized']
    assert 'first' not in repr(ref)
    observations=dict(schema=bench.PREDICTIONS,reference_sha256=bench.digest(ref),
        pipeline_sha256=ref['pipeline_sha256'],training_authorized=False,cases=[])
    report=bench.evaluate(ref,observations,reference_sha256=bench.digest(ref),
        observations_sha256=bench.digest(observations),cluster=lambda *_:None)
    assert report['task']==ivie.TASK and report['coverage']==0


def test_modified_assets_and_declared_overlap(tmp_path):
    plan,_=fixture(tmp_path)
    plan['excluded']['source_group_sha256']=['b'*64]
    with pytest.raises(ValueError,match='overlaps'):
        build(tmp_path,plan)
    plan['excluded']['source_group_sha256']=[]
    (tmp_path/'prom.lab').write_text('changed')
    with pytest.raises(ValueError,match='digest'):
        build(tmp_path,plan)


def test_review_terms_and_duplicate_slices(tmp_path):
    plan,_=fixture(tmp_path)
    plan['terms_acknowledged']=False
    with pytest.raises(ValueError,match='terms'):
        build(tmp_path,plan)
    plan['terms_acknowledged']=True
    plan['cases'][0]['complete_annotation_reviewed']=False
    with pytest.raises(ValueError,match='complete independent'):
        build(tmp_path,plan)
    plan['cases'][0]['complete_annotation_reviewed']=True
    plan['cases'].append(dict(plan['cases'][0]))
    with pytest.raises(ValueError,match='Overlapping'):
        build(tmp_path,plan)


def test_path_escape(tmp_path):
    with pytest.raises(ValueError,match='asset path'):
        ivie.asset(tmp_path,'../outside','a'*64,100)
