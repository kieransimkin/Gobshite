"""Synthetic native WAV and metadata fixtures; no real corpus or inference."""
import hashlib
import io
import json
from types import SimpleNamespace
import wave
import zipfile

import pytest

from gobshite import slr83_acquisition as acq
from gobshite import slr83_speech_pending as slr
from gobshite import licensed_acquisition as manager
from gobshite import pending_speech_inventory as inventory
from gobshite import licensed_collection_index as index

FP='a'*64
LICENSE=b'Attribution-ShareAlike 4.0 International\nfixture'


def wav_bytes(rate,seconds,value):
    stream=io.BytesIO()
    with wave.open(stream,'wb') as w:
        w.setparams((1,2,rate,int(rate*seconds),'NONE',''))
        w.writeframes(bytes([value,0])*int(rate*seconds))
    return stream.getvalue()


@pytest.fixture(params=list(acq.ARCHIVES),ids=lambda name:name.removesuffix('.zip'))
def corpus(owned_tmp,monkeypatch,request):
    archive_name=request.param
    _,prefix,_=acq.ARCHIVES[archive_name]
    root=owned_tmp/'source'
    rows=[('EN100','mif_00001_00000000001','Fixture one',1,4),
          ('EN100','mif_00002_00000000002','Fixture one',2,4),
          ('EN101','mif_00001_00000000003','Fixture two',3,5),
          ('EN102','mif_00002_00000000004','Fixture three',4,3),
          ('EN103','mif_00002_00000000005','Fixture short',5,2)]
    rows=[(script,prefix+ident[3:],text,value,duration)
          for script,ident,text,value,duration in rows]
    csv=''.join(f'{script}, {ident}, "{text}"\n' for script,ident,text,_,_ in rows).encode()
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('LICENSE',LICENSE)
        z.writestr('line_index.csv',csv)
        for _,ident,_,value,duration in rows:
            z.writestr(ident+'.wav',wav_bytes(48000,duration,value))
    assets={'about.html':(archive_name.removesuffix('.zip').replace('_',' ')+'; line_index.csv').encode(),
            'publisher-LICENSE':LICENSE,'line_index_all.csv':csv,archive_name:stream.getvalue()}
    def fetch(directory,name,*,progress):
        raw=assets[name]
        (directory/name).write_bytes(raw)
        return {'url':acq.BASE+acq.remote(name),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
    monkeypatch.setattr(acq,'fetch',fetch)
    monkeypatch.setattr(acq.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))
    acq.acquire(root,archive=archive_name,acknowledge=True)
    return root


def test_distinct_scripts_round_robin_and_source_exclusion(corpus):
    plan=slr.plan(corpus,3)
    rows=plan['source_rows']
    name=acq.archive_name(acq.receipt(corpus))
    label,prefix,_=acq.ARCHIVES[name]
    assert plan['selection']==(slr.POLICY if name==acq.ARCHIVE else slr.REGIONAL_POLICY)
    assert plan.get('archive',acq.ARCHIVE)==name
    assert all(r['source_member'].startswith(prefix+'_') and
               r['accent_lead']==label+' (publisher label)' for r in rows)
    assert len({r['script_sha256'] for r in rows})==3
    assert len({r['speaker_group_sha256'] for r in rows[:2]})==2
    assert all(3*48000<=r['native_frames']<=10*48000 for r in rows)
    assert slr.validate_plan(corpus,plan)==rows
    excluded=rows[0]['source_wav_sha256']
    assert excluded not in {r['source_wav_sha256'] for r in slr.plan(corpus,2,exclude=[excluded])['source_rows']}
    with pytest.raises(ValueError,match='Insufficient distinct'):
        slr.plan(corpus,4)


def test_mutated_plan_and_combined_index_are_rejected(corpus):
    plan=slr.plan(corpus,1)
    plan['source_rows'][0]['script_sha256']='b'*64
    with pytest.raises(ValueError,match='source row changed'):
        slr.validate_plan(corpus,plan)
    index_path=corpus/'line_index_all.csv'
    index_path.write_bytes(index_path.read_bytes().replace(b'Fixture one',b'Fixture bad'))
    with pytest.raises(ValueError,match='metadata changed'):
        slr.plan(corpus,1)


def test_prepare_audit_and_real_inventory_registration(corpus,owned_tmp,monkeypatch):
    plan=slr.plan(corpus,3)
    manifest=owned_tmp/'plan.json'
    manifest.write_text(json.dumps(plan))
    cohort=corpus/'pending-fixture'
    monkeypatch.setattr(slr.cv,'resolve',lambda _: 'fake-ffmpeg')
    class Gate:
        fingerprint=FP
        def score(self,path):
            with wave.open(str(path),'rb') as stream:
                frames=stream.getnframes()
            return {'backend':'stemlab.speech_events','frames':frames,'model_fingerprint':FP,
                    'accent_confirmed':False,'training_eligible':False,'passes':True,
                    'clean_fraction':1.,'windows':1,'model_id':'fixture','stemlab_version':'fixture',
                    'thresholds':{'speech_event_threshold':.5,'music_event_threshold':.25,
                                  'min_clean_fraction':.8}}
    def decode(src,dest,fmt,seconds,tool):
        assert fmt=='wav'
        with wave.open(str(src),'rb') as stream:
            frames=stream.getnframes()
            value=stream.readframes(1)[0]
        dest.write_bytes(wav_bytes(16000,frames/48000,value))
    kwargs=dict(config=None,fingerprint=FP,gate_factory=lambda *a,**k:Gate(),decoder=decode)
    with pytest.raises(PermissionError):
        slr.prepare(corpus,manifest,cohort,**kwargs)
    result=slr.prepare(corpus,manifest,cohort,acknowledge=True,**kwargs)
    assert result['pending_review']==3 and result['training_eligible'] is False
    assert slr.audit(corpus,cohort,fingerprint=FP)==result
    plan={'schema':inventory.PLAN,'training_eligible':False,'cohorts':[{
        'kind':'slr83','directory':str(cohort),'combined_index':str(corpus/'line_index_all.csv'),
        'fingerprint':FP,'results_sha256':result['results_sha256']}]}
    assert inventory.inventory(plan)['totals']['distinct_pending']==3
    state=owned_tmp/'state';state.mkdir()
    with index.locked(state) as collection:
        assert collection.register(plan)['records']==3
        assert {r['source_sha256'] for r in result['rows']}<=collection.exclusions()[0]
    score=next(cohort.glob('*.score.json'))
    doc=json.loads(score.read_text());doc['accent_confirmed']=True
    score.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        slr.audit(corpus,cohort,fingerprint=FP)


def test_index_rejects_malformed_or_duplicate_ids(owned_tmp):
    path=owned_tmp/'index.csv'
    row='EN1,mif_00001_00000000001,"Example, with comma"\n'
    path.write_text(row)
    assert slr.parse_index(path)['mif_00001_00000000001']==('EN1','Example, with comma')
    path.write_text(row+row)
    with pytest.raises(ValueError,match='repeated'):
        slr.parse_index(path)


def test_manager_dispatch_protects_output_tree(corpus,owned_tmp,monkeypatch):
    inv=owned_tmp/'inventory.json'
    inv.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,
        'sources':[{'id':'regional','kind':'slr83-source','directory':str(corpus),
                    'archive':acq.archive_name(acq.receipt(corpus))}]}))
    _,entries=manager.load(inv)
    entry=entries['regional']
    calls=[]
    monkeypatch.setattr(slr,'main',lambda args:calls.append(args))
    args=SimpleNamespace(output=owned_tmp/'plan.json',count=3,workspace=None)
    manager.dispatch_intake(entry,'plan',args,inv,entries)
    assert calls==[['plan',str(corpus),str(args.output),'--count','3']]
    manifest=owned_tmp/'plan.json';manifest.write_text('{}')
    config=owned_tmp/'config.json';config.write_text('{}')
    args=SimpleNamespace(output=corpus/'pending-1',manifest=manifest,speech_config=config,
                         model_fingerprint=FP,workspace=None,acknowledge_source_terms=True)
    manager.dispatch_intake(entry,'prepare',args,inv,entries)
    assert calls[-1][0]=='prepare'
    args.output=owned_tmp/'wrong'
    with pytest.raises(ValueError,match='pending-'):
        manager.dispatch_intake(entry,'prepare',args,inv,entries)
