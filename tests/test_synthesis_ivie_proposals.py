"""Synthetic local ASR handoff; never real acoustic qualification."""
import io
import json
import wave
import pytest

from gobshite import synthesis_ivie_proposals as proposals
from gobshite import synthesis_ivie_review as review
from gobshite import synthesis_prominence_benchmark as bench
from test_synthesis_ivie_review import setup

PIN='a'*64


def mock_receipt(block,analysis):
    import hashlib
    return dict(schema='gobshite.synthesis-asr-evidence.v1',
        session=block.session,native_pcm_sha256=block.pcm_sha256,
        native_rate=block.rate,native_channels=block.channels,
        native_start=block.start,native_end=block.end,
        core_start=block.core_start,core_end=block.core_end,
        analysis_wav_sha256=hashlib.sha256(analysis.read_bytes()).hexdigest(),
        model_fingerprint=PIN,device='cpu',stemlab_version='synthetic',
        training_eligible=False,independent_alignment_verified=False,flags=[],
        words=[dict(start=block.core_start+8000,end=block.core_start+16000,
                    text='test',confidence=.95,inside_core=True,touches_block_edge=False)])


def test_local_proposal_separate_from_reference(tmp_path,monkeypatch):
    source,target,name=setup(tmp_path)
    packet=review.prepare(source,name,target)
    output=tmp_path/'proposals'; output.mkdir()
    model=tmp_path/'model'; model.mkdir()
    def score(self,block,analysis):
        assert analysis.name=='native.wav'
        return mock_receipt(block,analysis)
    monkeypatch.setattr(proposals.PinnedASR,'score',score)
    report=proposals.propose(target,packet['packet'],output,
        model=model,model_sha256=PIN,device='cpu')
    assert report['blocks']==1 and report['status_counts']=={'proposed':1}
    data=json.loads((output/report['proposals']).read_bytes())
    assert data['schema']==proposals.SCHEMA and data['reference_eligible'] is False
    assert data['tasks'][0]['windows'][0]['words']==[
        dict(start=8000,end=16000,text='test',confidence=.95)]
    assert not list(target.glob('timing-proposals-*'))
    assert not list(output.glob('.ivie-asr-*'))
    with pytest.raises(ValueError,match='separate'):
        proposals.propose(target,packet['packet'],target,model=model,
                          model_sha256=PIN,device='cpu')


def test_final_partial_core_and_context_are_preserved():
    rate=16000
    frames=42*rate
    stream=io.BytesIO()
    with wave.open(stream,'wb') as out:
        out.setparams((1,2,rate,frames,'NONE','not compressed'))
        out.writeframes(bytes(frames*2))
    task=dict(task_id='x',rate=rate,channels=1,frames=frames)
    rows=list(proposals.blocks(task,stream.getvalue()))
    assert [(b.start,b.core_start,b.core_end,b.end) for b in rows]==[
        (0,0,20*rate,22*rate),(18*rate,20*rate,40*rate,42*rate),
        (38*rate,40*rate,42*rate,42*rate)]
    assert sum(b.core_end-b.core_start for b in rows)==frames


def test_candidate_flags_ownership_and_binding(tmp_path):
    block=proposals.Block('x',16000,1,0,0,48000,bytes(96000))
    analysis=tmp_path/'a.wav'
    proposals._write_wave(analysis,block.pcm,block.rate,block.channels)
    receipt=mock_receipt(block,analysis)
    pin=receipt['analysis_wav_sha256']
    def candidates():
        return proposals.candidates(block,receipt,PIN,pin,'cpu')
    assert candidates()[1]=='proposed'
    receipt['flags']=['repetition']
    assert candidates()==([], 'flagged-asr')
    receipt['flags']=[]
    receipt['words'][0]['confidence']=.6
    assert candidates()==([], 'no-safe-words')
    receipt['words'][0]['confidence']=.95
    receipt['words'][0]['inside_core']=False
    with pytest.raises(ValueError,match='ownership'):
        candidates()
    receipt['model_fingerprint']='b'*64
    with pytest.raises(ValueError,match='binding'):
        candidates()


def test_changed_packet_audio_refused_before_score(tmp_path,monkeypatch):
    source,target,name=setup(tmp_path)
    packet=review.prepare(source,name,target)
    data=json.loads((target/packet['packet']).read_bytes())
    (target/data['tasks'][0]['audio']).write_bytes(b'changed')
    output=tmp_path/'proposals'; output.mkdir()
    model=tmp_path/'model'; model.mkdir()
    monkeypatch.setattr(proposals.PinnedASR,'score',
                        lambda *args: pytest.fail('Unexpected inference'))
    with pytest.raises(ValueError,match='audio missing or changed'):
        proposals.propose(target,packet['packet'],output,model=model,
                          model_sha256=PIN,device='cpu')
