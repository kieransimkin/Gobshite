import csv
import hashlib
import json
from pathlib import Path
import wave

import pytest

from gobshite.accent_corpus import scan
from gobshite.accent_prepare import INPUT, prepare, reviewed_intervals
from gobshite.accent_training import plan
from gobshite.dataset import read_jsonl


def index(root, split, rows):
    with (root/(split+'.tsv')).open('w',encoding='utf-8',newline='') as f:
        w=csv.writer(f,delimiter='\t')
        w.writerow(['client_id','path','accents','sentence'])
        w.writerows(rows)


def cv(root):
    root.mkdir()
    index(root,'train',[
        ['a','one.mp3','England English|Liverpool English','Private text.'],
        ['a','two.mp3','Liverpool English','Private text.'],
        ['b','three.mp3','Liverpool English|Lancashire English','Private text.'],
        ['c','four.mp3','Northern England','Private text.'],
        ['d','five.mp3','geordie','Private text.']])
    index(root,'dev',[['e','six.mp3','Glaswegian','Private text.']])
    index(root,'test',[['f','holdout.mp3','geordie','Holdout text.']])


def test_cv_review_only_and_preserves_test_split(owned_tmp):
    root=owned_tmp/'cv'
    cv(root)
    out=owned_tmp/'audit'
    with pytest.raises(PermissionError):
        scan(root,out)
    summary=scan(root,out,per_speaker=1,acknowledge_terms=True)
    assert summary['official_rows']=={'train':5,'dev':1,'test':1}
    assert summary['coverage']['scouse']['train']=={
        'clips':2,'speaker_groups':1,'ambiguous_tag_clips':1,'review_leads':1}
    assert summary['holdout_leads_exported']==0
    rows=read_jsonl(out/'review-leads.jsonl')
    assert len(rows)==3
    assert all(not r['allow_training'] and not r['training_eligible'] for r in rows)
    assert all(r['official_split']!='test' for r in rows)
    raw=(out/'review-leads.jsonl').read_text()
    assert 'Private text.' not in raw and 'holdout.mp3' not in raw and 'client_id' not in raw


def test_cv_rejects_official_group_leakage(owned_tmp):
    root=owned_tmp/'cv'
    cv(root)
    index(root,'test',[['a','holdout.mp3','geordie','Holdout text.']])
    with pytest.raises(ValueError,match='crosses official splits'):
        scan(root,owned_tmp/'bad',acknowledge_terms=True)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def create_manifest(root):
    cases=[]
    for split,n,groups in [('train',20,5),('dev',10,3)]:
        for label in ('scouse','other-accent'):
            for i in range(n):
                j=len(cases)
                path=root/f'clip-{j}.wav'
                with wave.open(str(path),'wb') as f:
                    f.setparams((1,2,16000,0,'NONE','not compressed'))
                    f.writeframes(j.to_bytes(2,'little')+bytes(95998))
                cases.append({'audio':path.name,'sha256':sha(path),'label':label,'split':split,
                    'speaker_group':f'{label}-{split}-{i%groups}',
                    'source_group':f'{label}-{split}-source-{i%groups}',
                    'reviewer':'fixture','attribution_evidence':'Synthetic fixture, not real speech.',
                    'rights_evidence':'Original synthetic fixture for testing.',
                    'allow_training':True,'clean_speech_confirmed':True,'start_ms':0,'end_ms':3000})
    obj={'schema':INPUT,'labels':['scouse','other-accent'],
         'independence_evidence':'Synthetic separate groups for testing.','cases':cases}
    path=root/'reviewed.json'
    path.write_text(json.dumps(obj))
    return path,obj


def test_prepares_validated_dataset(owned_tmp,monkeypatch):
    import shutil
    monkeypatch.setattr(shutil,'which',lambda _: '/fixture/ffmpeg')
    path,obj=create_manifest(owned_tmp)
    output=owned_tmp/'prepared'
    def decoder(executable,source,dest,a,b):
        assert (a,b)==(0,3000)
        dest.write_bytes(source.read_bytes())
    summary=prepare(path,output,decoder=decoder)
    assert summary['cases']==60
    assert plan(output/'manifest.json')['cases']==60
    assert len(read_jsonl(output/'preparation-receipts.jsonl'))==60
    assert not summary['radio_qualified']
    with pytest.raises(FileExistsError):
        prepare(path,output,decoder=decoder)


def test_refuses_duplicate_source_interval_and_unreviewed_data(owned_tmp):
    path,obj=create_manifest(owned_tmp)
    first=obj['cases'][0]
    obj['cases'].append({**first,'speaker_group':'different','source_group':'different'})
    path.write_text(json.dumps(obj))
    with pytest.raises(ValueError,match='overlap'):
        reviewed_intervals(path)
    obj['cases'].pop()
    first['clean_speech_confirmed']=False
    path.write_text(json.dumps(obj))
    with pytest.raises(PermissionError):
        reviewed_intervals(path)


def test_ambiguous_review_retains_competing_labels_without_assignment(owned_tmp):
    root=owned_tmp/'cv'
    cv(root)
    index(root,'train',[
        ['a','one.mp3','Liverpool English','Private text.'],
        ['a','two.mp3','Liverpool English|Lancashire English','Private text.'],
        ['b','three.mp3','Liverpool English|Lancashire English','Private text.'],
        ['b','four.mp3','Liverpool English|Lancashire English','Private text.'],
        ['c','five.mp3','Geordie|unknown private tag','Private text.']])
    out=owned_tmp/'audit'
    report=scan(root,out,per_speaker=1,acknowledge_terms=True,include_ambiguous=True)
    assert report['ambiguous_tag_rows']=={'train':4}
    assert report['ambiguous_review_leads']==3
    assert report['ambiguous_coverage']['scouse']['train']=={
        'clips':3,'speaker_groups':2,'additional_speaker_groups':1,'review_leads':2}
    rows=read_jsonl(out/'ambiguous-review-leads.jsonl')
    assert len({r['speaker_group'] for r in rows})==3
    assert len({r['audio'] for r in rows})==3
    assert all(r['candidate_dialect'] is None and not r['allow_training']
               and not r['training_eligible'] and r['official_split']=='train' for r in rows)
    assert sum(r['candidate_dialects']==['lancashire','scouse'] for r in rows)==2
    assert sum(r['has_unrecognised_tag'] for r in rows)==1
    raw=(out/'ambiguous-review-leads.jsonl').read_text()
    assert 'unknown private tag' not in raw and 'Private text.' not in raw
    assert 'holdout.mp3' not in raw
    assert report['training_cases_created']==0


def test_ambiguous_coverage_available_without_export(owned_tmp):
    root=owned_tmp/'cv'
    cv(root)
    out=owned_tmp/'audit'
    report=scan(root,out,acknowledge_terms=True)
    assert report['ambiguous_coverage']['scouse']['train']['speaker_groups']==1
    assert report['ambiguous_review_leads']==0
    assert not (out/'ambiguous-review-leads.jsonl').exists()
