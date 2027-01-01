import csv
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import wave

import pytest

from gobshite import licensed_speech_pending as intake

PIN='a'*64

@pytest.fixture
def corpus(tmp_path):
    root=tmp_path/'source';root.mkdir();(root/'audios').mkdir()
    (root/'README.md').write_text('Creative Commons Zero (CC-0); do not determine the identity of speakers')
    fields=['client_id','audio_file','duration_ms','split','accents','transcription']
    rows=[]
    for i,(speaker,split) in enumerate((('one','train'),('two','train'),('mixed','train'),('mixed','test'))):
        name=f'{i}.mp3';(root/'audios'/name).write_bytes(bytes([i])*32)
        rows.append(dict(client_id=speaker,audio_file=name,duration_ms='8000',split=split,accents='British English',transcription='fixture'))
    with (root/'ss-corpus-en.tsv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,delimiter='\t');w.writeheader();w.writerows(rows)
    return root


def test_plan_distinct_train_only_and_source_change(corpus):
    plan=intake.plan(corpus,2)
    assert len(plan['source_rows'])==2 and not plan['training_eligible']
    assert len({r['speaker_group_sha256'] for r in plan['source_rows']})==2
    assert 'client_id' not in plan['source_rows'][0] and 'transcription' not in plan['source_rows'][0]
    records=intake.validate_plan(corpus,plan)
    assert len(records)==2
    with pytest.raises(ValueError):intake.plan(corpus,3)
    records[0][1].write_bytes(b'changed')
    with pytest.raises(ValueError):intake.validate_plan(corpus,plan)


def test_first_class_pending_receipt_and_audit(corpus,tmp_path,monkeypatch):
    plan=intake.plan(corpus,2)
    manifest=tmp_path/'plan.json';manifest.write_text(json.dumps(plan)+'\n')
    output=tmp_path/'pending'
    monkeypatch.setattr(intake.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))
    monkeypatch.setenv('GOBSHITE_FFMPEG',sys.executable)
    class Gate:
        fingerprint=PIN
        def score(self,wav):
            passed=wav.stem==plan['source_rows'][0]['id']
            return {'model_fingerprint':PIN,'backend':'stemlab.speech_events','frames':128000,
                    'accent_confirmed':False,'training_eligible':False,'passes':passed,
                    'clean_fraction':1.0 if passed else .5,'windows':2,'model_id':'fixture','stemlab_version':'fixture',
                    'thresholds':{'speech_event_threshold':.5,'music_event_threshold':.25,'min_clean_fraction':.8}}
    def decoder(source,path,fmt,seconds,tool):
        value=source.read_bytes()[0]
        with wave.open(str(path),'wb') as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(bytes([value,0])*128000)
    gate_factory=lambda *a,**kw:Gate()
    with pytest.raises(PermissionError):
        intake.prepare(corpus,manifest,output,fingerprint=PIN,config=None,gate_factory=gate_factory,decoder=decoder)
    result=intake.prepare(corpus,manifest,output,fingerprint=PIN,config=None,acknowledge=True,gate_factory=gate_factory,decoder=decoder)
    assert result['pending_review']==1 and result['held_acoustic']==1
    assert result['pending_seconds']==result['held_seconds']==8
    assert result['unique_pcm']==2 and not result['training_eligible'] and not result['formal_qualification']
    assert intake.audit(corpus,output,fingerprint=PIN)==result
    record=output/(plan['source_rows'][0]['id']+'.score.json')
    value=json.loads(record.read_text());value['accent_confirmed']=True;record.write_text(json.dumps(value))
    with pytest.raises(ValueError):intake.audit(corpus,output,fingerprint=PIN)


def test_plan_balances_regional_leads_and_preserves_unassigned(corpus,monkeypatch):
    monkeypatch.delenv('GOBSHITE_SYNTHESIS_COLLECTION_PLAN',raising=False)
    root=corpus.resolve()
    fields=['client_id','audio_file','duration_ms','split','accents','transcription']
    labels=['Liverpool','Liverpool','Liverpool','Geordie','Scottish','British English']
    rows=[]
    for i,label in enumerate(labels):
        name=f'balanced-{i}.mp3'
        (root/'audios'/name).write_bytes(bytes([10+i])*32)
        rows.append(dict(client_id=f'group-{i}',audio_file=name,duration_ms='8000',
                         split='train',accents=label,transcription='fixture'))
    with (root/'ss-corpus-en.tsv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields,delimiter='\t')
        writer.writeheader()
        writer.writerows(rows)
    plan=intake.plan(root,4)
    selected={r['metadata_row_sha256'] for r in plan['source_rows']}
    assert {r['accents'] for r in rows if intake.row_hash(r) in selected}=={
        'Liverpool','Geordie','Scottish','British English'}
    assert intake.plan(root,4)==plan
    assert len(intake.validate_plan(root,plan))==4
    assert all(r['training_eligible'] is False for r in plan['source_rows'])
    assert 'regional-lead-round-robin-v1' in plan['selection']
    assert all('accents' not in r and 'client_id' not in r for r in plan['source_rows'])


def test_plan_uses_approved_feedback_and_records_snapshot(corpus,monkeypatch):
    root=corpus.resolve()
    fields=['client_id','audio_file','duration_ms','split','accents','transcription']
    rows=[]
    for i,label in enumerate(['Geordie']*4+['Liverpool']*4+['British English']*2):
        name=f'weighted-{i}.mp3'
        (root/'audios'/name).write_bytes(bytes([40+i])*32)
        rows.append(dict(client_id=f'weighted-{i}',audio_file=name,duration_ms='8000',
                         split='train',accents=label,transcription='fixture'))
    with (root/'ss-corpus-en.tsv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields,delimiter='\t')
        writer.writeheader()
        writer.writerows(rows)
    monkeypatch.setattr(intake.priority,'coverage_feedback',
        lambda workspace:({'north-east':1.,'north-west':0.},'a'*64,'available'))
    plan=intake.plan(root,5)
    by_hash={intake.row_hash(r):r['accents'] for r in rows}
    assert [by_hash[r['metadata_row_sha256']] for r in plan['source_rows']]==[
        'Geordie','Liverpool','British English','Geordie','Geordie']
    assert 'approved-duration-weighted-round-robin-v1' in plan['selection']
    assert 'a'*64 in plan['selection']
    assert len(intake.validate_plan(root,plan))==5
    monkeypatch.setattr(intake.priority,'coverage_feedback',
        lambda workspace:({'north-east':1.},'a'*64,'stale'))
    fallback=intake.plan(root,5)
    assert 'approved coverage stale none' in fallback['selection']
    assert [by_hash[r['metadata_row_sha256']] for r in fallback['source_rows']]==[
        'Geordie','Liverpool','British English','Geordie','Liverpool']


def test_plan_excludes_previously_reserved_groups(corpus,monkeypatch):
    monkeypatch.delenv('GOBSHITE_SYNTHESIS_COLLECTION_PLAN',raising=False)
    first=intake.plan(corpus,1)
    second=intake.plan(corpus,1,exclude_groups=[first['source_rows'][0]['speaker_group_sha256']])
    assert second['source_rows'][0]['speaker_group_sha256']!=first['source_rows'][0]['speaker_group_sha256']
    with pytest.raises(ValueError):
        intake.plan(corpus,2,exclude_groups=[first['source_rows'][0]['speaker_group_sha256']])


def test_prior_cohort_exclusions_used_by_manual_plan(corpus,monkeypatch):
    from gobshite import licensed_speech_exclusions as ex
    monkeypatch.delenv('GOBSHITE_SYNTHESIS_COLLECTION_PLAN',raising=False)
    first=intake.plan(corpus,1)['source_rows'][0]
    binding={'path':'private-inventory','sha256':'f'*64}
    def exclusions(value,*,writers):
        assert value==binding
        return {first['source_sha256']},{first['speaker_group_sha256']},set(),{
            'inventory_sha256':'f'*64}
    monkeypatch.setattr(ex,'exclusions',exclusions)
    result=intake.plan(corpus,1,prior_inventory=binding)
    assert result['source_rows'][0]['source_sha256']!=first['source_sha256']
    assert result['source_rows'][0]['speaker_group_sha256']!=first['speaker_group_sha256']
    assert 'prior inventory '+binding['sha256'] in result['selection']
    intake.validate_plan(corpus,result)
