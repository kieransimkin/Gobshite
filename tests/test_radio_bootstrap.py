from datetime import datetime, timezone
import hashlib
import json
import wave
import pytest

from gobshite.radio_bootstrap import bootstrap, SCHEMA
from gobshite.radio_review import init, export
from gobshite.accent_prepare import reviewed_intervals
from gobshite.dataset import write_jsonl


def setup(root):
    p=root/'plan.json'
    p.write_text(json.dumps({'schema':SCHEMA,'source_id':'florrie-radio','dialect':'scouse',
        'stream_url':'https://example.org/live.mp3','programme':'Fixture local interview',
        'local_production_evidence':'Synthetic test fixture production evidence',
        'permission_evidence':'Synthetic test fixture recording permission',
        'starts_at':'2026-12-26T10:00:00Z','ends_at':'2026-12-26T11:00:00Z',
        'seconds':10,'interval_seconds':60,'max_clips':2}))
    return p


def fake_capture():
    n=0
    def capture(source,url,dest,**kwargs):
        nonlocal n
        n+=1
        dest.mkdir()
        audio=dest/'sample.wav'
        with wave.open(str(audio),'wb') as f:
            f.setparams((1,2,16000,0,'NONE','not compressed'))
            f.writeframes(n.to_bytes(2,'little')+bytes(319998))
        receipt={'schema':'gobshite.radio-capture.v1','source_id':source,
                 'programme':kwargs['programme'],'capture_started_utc':'2026-12-26T10:10:00Z',
                 'capture_ended_utc':'2026-12-26T10:10:10Z','training_eligible':False,
                 'review':'pending','audio':{'path':'sample.wav','sha256':hashlib.sha256(audio.read_bytes()).hexdigest()}}
        write_jsonl(dest/'receipt.jsonl',[receipt])
        return receipt
    return capture


def test_bootstrap_and_export(owned_tmp):
    plan=setup(owned_tmp)
    root=owned_tmp/'radio'
    clock=lambda:datetime(2026,12,26,10,10,tzinfo=timezone.utc)
    result=bootstrap(plan,root,capture_fn=fake_capture(),clock=clock,sleep=lambda _:None)
    assert result['captured']==2 and result['training_cases_created']==0
    review=root/'review.json'
    assert init(root,review)['pending']==2
    obj=json.loads(review.read_text())
    assert all(c['label'] is None and not c['allow_training'] for c in obj['cases'])
    with pytest.raises(ValueError,match='No explicitly approved'):
        export(root,review,root/'manifest.json')
    obj['independence_evidence']='Synthetic independent fixture groups only'
    for i,c in enumerate(obj['cases']):
        c.update(decision='approved',label=('scouse' if i==0 else 'other-accent'),
                 split='train',speaker_group=f'fixture-{i}',source_group=f'source-{i}',
                 start_ms=0,end_ms=3000,reviewer='fixture',
                 attribution_evidence='Synthetic attribution test only',
                 rights_evidence='Original fixture audio for tests',
                 clean_speech_confirmed=True,allow_training=True)
    review.write_text(json.dumps(obj))
    report=export(root,review,root/'manifest.json')
    assert report['approved_intervals']==2 and not report['training_started']
    assert len(reviewed_intervals(root/'manifest.json')[1])==2
    # Tampered audio cannot be exported as an approved interval.
    (root/'clip-0001'/'sample.wav').write_bytes(b'changed')
    with pytest.raises(ValueError,match='hash mismatch'):
        export(root,review,root/'other.json')


def test_bootstrap_outside_window(owned_tmp):
    plan=setup(owned_tmp)
    with pytest.raises(PermissionError,match='during'):
        bootstrap(plan,owned_tmp/'radio',capture_fn=fake_capture(),
                  clock=lambda:datetime(2026,12,26,12,tzinfo=timezone.utc))
    assert not (owned_tmp/'radio').exists()


def test_discard_out_of_window_capture(owned_tmp):
    plan=setup(owned_tmp)
    underlying=fake_capture()
    def late(*args,**kwargs):
        receipt=underlying(*args,**kwargs)
        receipt['capture_ended_utc']='2026-12-26T11:00:01Z'
        return receipt
    root=owned_tmp/'radio'
    result=bootstrap(plan,root,capture_fn=late,
                clock=lambda:datetime(2026,12,26,10,10,tzinfo=timezone.utc),sleep=lambda _:None)
    assert result['captured']==0 and result['failed']==2
    assert not list(root.glob('clip-*'))
