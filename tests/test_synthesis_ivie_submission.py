import json
import pytest
from gobshite import synthesis_ivie_submission as sub
from gobshite import synthesis_ivie_review as review
from gobshite import synthesis_prominence_benchmark as bench
from test_synthesis_ivie_review import setup


def fixture(tmp_path):
    source,target,name=setup(tmp_path)
    result=review.prepare(source,name,target)
    packet=json.loads((target/result['packet']).read_bytes())
    task=packet['tasks'][0]
    row=dict(task_id=task['task_id'],audio_sha256=task['audio_sha256'],
             status='reviewed',clips=[dict(start=0,end=48000,
             spans=[dict(start=100,end=8000,kind='word')])])
    submission=dict(schema=sub.SCHEMA,packet_sha256=bench.digest(packet),
        training_authorized=False,independence_evidence='Synthetic independent review fixture only.',
        tasks=[row])
    return target,result['packet'],packet,submission


def test_accept(tmp_path):
    root,name,packet,s=fixture(tmp_path)
    result=sub.accept(root,name,s)
    assert result['clips']==1 and not result['qualification_passed']
    assert (root/result['submission']).is_file()


@pytest.mark.parametrize('change', ['missing','clock','overlap','audio','packet','unusable'])
def test_reject(tmp_path,change):
    root,name,p,s=fixture(tmp_path)
    row=s['tasks'][0]
    if change=='missing': s['tasks']=[]
    elif change=='clock': row['clips'][0]['end']=48001
    elif change=='overlap': row['clips'].append(row['clips'][0].copy())
    elif change=='audio': row['audio_sha256']='0'*64
    elif change=='packet': s['packet_sha256']='0'*64
    else: row['status']='unusable'
    with pytest.raises(ValueError):
        sub.accept(root,name,s)


def test_changed_audio(tmp_path):
    root,name,p,s=fixture(tmp_path)
    (root/p['tasks'][0]['audio']).write_bytes(b'changed')
    with pytest.raises(ValueError,match='audio missing or changed'):
        sub.accept(root,name,s)
