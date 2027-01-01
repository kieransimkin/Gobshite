"""Expanded archive navigation and independent feedback audit budgets."""
import json
import pytest

from gobshite import librivox_committed_cohorts as archive
from gobshite import librivox_review_feedback as human
from gobshite import licensed_speech_pending as cv
from gobshite.dataset import write_jsonl


def test_archive_capacity_and_final_page(owned_tmp):
    state=owned_tmp/'state'
    state.mkdir()
    rows=[{'directory':str(owned_tmp/f'cohort-{i:04d}'),
           'source_plan_sha256':cv.row_hash([i,'plan']),
           'results_sha256':cv.row_hash([i,'results']),
           'fingerprint':'a'*64,'config_sha256':'b'*64,'committed_epoch':i}
          for i in range(1024)]
    doc={'schema':archive.SCHEMA,'cohorts':rows,'training_authorized':False}
    assert archive.validate(doc,state)==doc
    assert archive.MAX_COHORTS==human.MAX_COHORTS==1024
    assert archive.MAX_PAGES==32
    model,first=archive.select(rows,page=0)
    assert model=='a'*64 and len(first)==32
    assert first[0]['directory']==rows[-1]['directory']
    _,last=archive.select(rows,page=31)
    assert len(last)==32 and last[-1]['directory']==rows[0]['directory']
    assert not {r['directory'] for r in first}&{r['directory'] for r in last}
    with pytest.raises(ValueError,match='Invalid historical cohort page'):
        archive.select(rows,page=32)
    with pytest.raises(ValueError,match='Invalid committed cohort index'):
        archive.validate({**doc,'cohorts':rows+[rows[-1]]},state)


def test_large_review_store_retains_all_decisions_but_bounds_feedback(owned_tmp,monkeypatch):
    # Exact synthetic metadata, without audio: selection must not infer a
    # completed full audit. Preserve rare older leads outside the recent tail.
    from gobshite import librivox_speech_pending as excerpt
    from gobshite import licensed_speech_priority as coverage
    monkeypatch.setattr(coverage,'coverage_feedback',lambda workspace:({},None,'not-configured'))
    rows=[]
    for i in range(1024):
        root=owned_tmp/f'cohort-{i:04d}'
        root.mkdir()
        reader='7315' if i==0 else '6896' if i==1 else '2487'
        source={'id':cv.row_hash([i,'id']),'actual_sha256':cv.row_hash([i,'chapter']),
                'reader_id':reader}
        pcm=cv.row_hash([i,'pcm'])
        plan=root/'source-plan.json'
        journal=root/'results.jsonl'
        write_jsonl(plan,[{'schema':excerpt.READER_SCHEMA,'source_rows':[source]}])
        write_jsonl(journal,[{**source,'model_fingerprint':'a'*64,'training_eligible':False,
                              'accent_confirmed':False,'speech_gate_pass':True,'pcm_sha256':pcm}])
        rows.append({'directory':str(root),'source_plan_sha256':cv.file_sha(plan),
                     'results_sha256':cv.file_sha(journal),
                     'decisions':[{'id':source['id'],'pcm_sha256':pcm,
                                   'decision':'useful' if i%2 else 'not-useful',
                                   'evidence_sha256':cv.row_hash([i,'decision'])}]})
    doc={'schema':human.SCHEMA,'fingerprint':'a'*64,'cohorts':rows,
         'training_authorized':False}
    store=owned_tmp/'reviews.json'
    write_jsonl(store,[doc])
    original=store.read_bytes()
    pin=cv.file_sha(store)
    assert human.read(store,pin)[0]==doc
    with pytest.raises(ValueError,match='Feedback audit cohort budget exceeded'):
        human.feedback(store,pin)
    monkeypatch.delenv(human.ENV,raising=False)
    monkeypatch.delenv(human.PIN_ENV,raising=False)
    monkeypatch.setenv(human.STORE_ENV,str(store))
    snapshot=owned_tmp/'bounded-feedback.json'
    report={}
    path,selected_pin=human.snapshot(snapshot,fingerprint='a'*64,selection_report=report)
    assert path==snapshot and selected_pin==cv.file_sha(snapshot)
    selected,_=human.read(snapshot,selected_pin)
    assert selected=={**doc,'cohorts':rows[:2]+rows[-254:]}
    assert report['selected_indices']==[0,1]+list(range(770,1024))
    assert report['selected_region_counts']=={'south-west':254,'wales':1,'yorkshire':1}
    assert report['source_store_sha256']==pin and report['selected_manifest_sha256']==selected_pin
    assert store.read_bytes()==original
    assert cv.file_sha(store)==pin
    # The original explicitly pinned manifest is not silently rewritten.
    monkeypatch.delenv(human.STORE_ENV)
    monkeypatch.setenv(human.ENV,str(store))
    monkeypatch.setenv(human.PIN_ENV,pin)
    explicit,explicit_pin=human.snapshot(owned_tmp/'explicit.json')
    assert explicit.read_bytes()==original and explicit_pin==pin
