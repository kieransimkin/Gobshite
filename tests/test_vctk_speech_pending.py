"""Synthetic VCTK source-contract fixtures; not real dataset or model evidence."""
import hashlib
import json
from types import SimpleNamespace
import wave

import pytest

from gobshite import vctk_speech_pending as vctk
from gobshite import pending_speech_inventory as inventory

PIN='a'*64


def flac_header(frames=192000,rate=48000,channels=1,bits=16):
    word=(rate<<44)|((channels-1)<<41)|((bits-1)<<36)|frames
    return b'fLaC'+b'\x80\x00\x00\x22'+bytes(10)+word.to_bytes(8,'big')+bytes(16)


@pytest.fixture
def corpus(owned_tmp,monkeypatch):
    root=owned_tmp/'source'
    root.mkdir()
    readme=b'synthetic publisher README'
    (root/'README.txt').write_bytes(readme)
    monkeypatch.setattr(vctk,'README_MD5',hashlib.md5(readme,usedforsecurity=False).hexdigest())
    labels=[('p225','English'),('p226','Scottish'),('p227','Welsh'),('p228','American')]
    (root/'speaker-info.txt').write_text('ID AGE GENDER ACCENTS REGION\n'+'\n'.join(
        f'{speaker} 30 F {label} fixture' for speaker,label in labels))
    for i,(speaker,label) in enumerate(labels):
        audio=root/'wav48_silence_trimmed'/speaker
        text=root/'txt'/speaker
        audio.mkdir(parents=True)
        text.mkdir(parents=True)
        for mic in ('mic1','mic2'):
            (audio/f'{speaker}_001_{mic}.flac').write_bytes(flac_header()+bytes([i]))
        (text/f'{speaker}_001.txt').write_text('Synthetic transcript')
    return root


def test_plan_pins_and_balances_distinct_mic2_groups(corpus):
    plan=vctk.plan(corpus,3)
    rows=plan['source_rows']
    assert {r['accent_lead'] for r in rows}=={'English','Scottish','Welsh'}
    assert all(r['microphone']=='mic2' and r['material_kind']=='read-speech'
               and r['training_eligible'] is False for r in rows)
    assert len({r['publisher_group_sha256'] for r in rows})==3
    assert len(vctk.validate_plan(corpus,plan))==3
    first=rows[0]
    second=vctk.plan(corpus,2,exclude_groups=[first['publisher_group_sha256']])
    assert first['publisher_group_sha256'] not in {r['publisher_group_sha256'] for r in second['source_rows']}
    with pytest.raises(ValueError,match='Insufficient distinct'):
        vctk.plan(corpus,4)


def test_changed_original_or_transcript_rejects_plan(corpus):
    plan=vctk.plan(corpus,1)
    relative=plan['source_rows'][0]['relative_source']
    audio=corpus/relative
    audio.write_bytes(audio.read_bytes()+b'changed')
    with pytest.raises(ValueError,match='evidence changed'):
        vctk.validate_plan(corpus,plan)


def test_publisher_readme_required(corpus):
    (corpus/'README.txt').write_text('different edition')
    with pytest.raises(ValueError,match='publisher VCTK'):
        vctk.plan(corpus,1)


@pytest.mark.parametrize('change',[{'rate':16000},{'channels':2},{'bits':24},{'frames':0}])
def test_native_flac_clock_rejects_wrong_format(owned_tmp,change):
    path=owned_tmp/'fixture.flac'
    path.write_bytes(flac_header(**change))
    with pytest.raises(ValueError,match='native clock'):
        vctk.clock(path)


def test_prepare_audit_and_combined_inventory(corpus,owned_tmp,monkeypatch):
    manifest=owned_tmp/'plan.json'
    manifest.write_text(json.dumps(vctk.plan(corpus,2)))
    cohort=owned_tmp/'cohort'
    monkeypatch.setattr(vctk.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))
    monkeypatch.setattr(vctk.cv,'resolve',lambda _: 'fake-ffmpeg')
    class Gate:
        fingerprint=PIN
        def score(self,path):
            return {'model_fingerprint':PIN,'backend':'stemlab.speech_events',
                    'frames':64000,'accent_confirmed':False,'training_eligible':False,
                    'passes':True,'clean_fraction':1.,'windows':1,
                    'model_id':'fixture','stemlab_version':'fixture',
                    'thresholds':{'speech_event_threshold':.5,'music_event_threshold':.25,
                                  'min_clean_fraction':.8}}
    def decode(src,dest,fmt,seconds,tool):
        assert fmt=='flac'
        with wave.open(str(dest),'wb') as stream:
            stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(16000)
            stream.writeframes(bytes([src.read_bytes()[-1],0])*64000)
    kwargs=dict(config=None,fingerprint=PIN,gate_factory=lambda *a,**k:Gate(),decoder=decode)
    with pytest.raises(PermissionError):
        vctk.prepare(corpus,manifest,cohort,**kwargs)
    result=vctk.prepare(corpus,manifest,cohort,acknowledge=True,**kwargs)
    assert result['source_count']==2 and result['pending_seconds']==8
    assert vctk.audit(corpus,cohort,fingerprint=PIN)==result
    plan={'schema':inventory.PLAN,'training_eligible':False,'cohorts':[
        {'kind':'vctk','directory':str(cohort),'source_root':str(corpus),
         'fingerprint':PIN,'results_sha256':result['results_sha256']}]}
    assert inventory.inventory(plan)['totals']['distinct_pending']==2
    from gobshite import licensed_collection_index as idx
    state=owned_tmp/'state';state.mkdir()
    with idx.locked(state) as index:
        assert index.register(plan)['records']==2
        assert len(index.vctk_groups())==2
        assert not index.exclusions()[1]
    score=next(cohort.glob('*.score.json'))
    doc=json.loads(score.read_text());doc['accent_confirmed']=True
    score.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        vctk.audit(corpus,cohort,fingerprint=PIN)
