"""Synthetic packet bridge regressions, no real participant data."""
import base64
import json

import pytest

from gobshite import panel_ivie as panel
from gobshite import synthesis_ivie_review as review
from test_synthesis_ivie_review import setup
from test_synthesis_ivie_submission import fixture


def packet_fixture(tmp_path):
    source,target,receipt=setup(tmp_path)
    report=review.prepare(source,receipt,target)
    name=report['packet']
    listing=panel.dispatch(target,name,{'operation':'ivie-packet'})
    task,=listing['tasks']
    req=dict(packet_sha256=listing['packet_sha256'],task_id=task['task_id'])
    return source,target,name,task,req


def test_blind_packet_metadata_audio_and_waveform(tmp_path):
    source,target,name,task,req=packet_fixture(tmp_path)
    assert set(task)=={'task_id','audio_sha256','rate','channels','frames'}
    detail=panel.dispatch(target,name,dict(operation='ivie-detail',**req))
    assert len(detail['waveform'])<=512
    assert detail['rate']==16000 and detail['frames']==48000
    assert detail['transcript'] is not None
    assert not detail['training_authorized']
    assert 'source_group_sha256' not in detail
    audio=panel.dispatch(target,name,dict(operation='ivie-audio',**req))
    assert base64.b64decode(audio['wav_base64'])==(source/'a.wav').read_bytes()


@pytest.mark.parametrize('bad',[
    {'task_id':'../secret'},
    {'packet_sha256':'0'*64},
    {'path':'/private/pms'},
    {'operation':'ivie-proposals'},
])
def test_refuse_out_of_scope_requests(tmp_path,bad):
    _,target,name,_,req=packet_fixture(tmp_path)
    with pytest.raises((ValueError,KeyError)):
        panel.dispatch(target,name,{**req,'operation':'ivie-detail',**bad})


def test_tampered_wav_refused(tmp_path):
    _,target,name,task,req=packet_fixture(tmp_path)
    (target/(task['task_id']+'.wav')).write_bytes(b'changed')
    with pytest.raises(ValueError,match='missing or changed'):
        panel.dispatch(target,name,dict(operation='ivie-audio',**req))


def test_submission_returns_pinned_receipt(tmp_path):
    target,name,packet,value=fixture(tmp_path)
    req=dict(operation='ivie-submit',packet_sha256=value['packet_sha256'],submission=value)
    result=panel.dispatch(target,name,req)
    assert result['clips']==1 and not result['qualification_passed']
    assert (target/result['submission']).is_file()
    assert panel.dispatch(target,name,req)==result
    value['tasks'][0]['prediction']='injected'
    with pytest.raises(ValueError,match='Unexpected timing review fields'):
        panel.dispatch(target,name,req)
