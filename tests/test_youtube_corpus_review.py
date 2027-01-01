"""Synthetic scheduled YouTube candidate handoff; no participant data/inference."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
import wave

import pytest

from gobshite import youtube_audio as audio
from gobshite import youtube_collection as collection
from gobshite import youtube_stemlab as bridge
from gobshite import youtube_corpus_review as handoff
from gobshite import synthesis_qualification as q
from gobshite.synthesis_corpus import Corpus
from test_youtube_street_interviews import approved, fake_tools, fake_auditor
from test_youtube_stemlab import observation
from test_synthesis_qualification import outcomes, PIN, REVIEW, h
from test_synthesis_research_corpus import basis_for, future


@pytest.fixture
def committed(approved,tmp_path):
    pytest.importorskip('numpy')
    plan,p=approved
    directory=tmp_path/'workspace'/'.gobshite'/'youtube-collection'/p['video_id']
    directory.mkdir(parents=True)
    tool=fake_tools(p,[])
    def run(argv,dest,**kw):
        tool(argv,dest,**kw)
        if '--dump-single-json' in argv:
            path=kw['stdout']; doc=json.loads(path.read_text());doc['duration']=16
            path.write_text(json.dumps(doc),encoding='utf-8')
        elif '--write-info-json' in argv:
            path=dest/'source.info.json';doc=json.loads(path.read_text());doc['duration']=16
            path.write_text(json.dumps(doc),encoding='utf-8')
        elif '-show_entries' not in argv:
            with wave.open(str(dest/'source.wav'),'wb') as f:
                f.setparams((1,2,48000,0,'NONE','not compressed'))
                f.writeframes(bytes(16*48000*2))
    receipt=audio.acquire(plan,directory/'acquisition',plan_pin=audio.digest(p),
                          runner=run,resolve_tool=lambda n:sys.executable,auditor=fake_auditor)
    model=tmp_path/'model';model.mkdir()
    seg=tmp_path/'seg.onnx';seg.write_bytes(b'fixture')
    emb=tmp_path/'emb.onnx';emb.write_bytes(b'fixture')
    scratch=tmp_path/'scratch';scratch.mkdir()
    cfg={'schema':bridge.CONFIG,'device':'cpu',
         'asr':{'model':str(model),'expected_fingerprint':'c'*64},
         'diarizer':{'segmentation':str(seg),'embedding':str(emb),
                     'segmentation_sha256':'d'*64,'embedding_sha256':'e'*64,'runtime_version':'fixture'}}
    cfg_path=tmp_path/'config.json';cfg_path.write_text(json.dumps(cfg),encoding='utf-8')
    def observer(block,**kw):
        r=block.rate
        return observation(block,[('host',r//2,r*3//2,'Where are you from?'),
            ('guest',2*r,3*r,'Liverpool'),('host',4*r,5*r,'Tell me more'),
            ('guest',6*r,14*r,'Here is some ordinary conversation for review')])
    target=directory/'analysis-000000'
    manifest=bridge.analyse(directory/'acquisition',target,receipt_pin=audio.digest(receipt),
                plan_path=plan,plan_pin=audio.digest(p),config_path=cfg_path,config_pin=audio.digest(cfg),
                scratch=scratch,limit=1,factory=lambda cfg:{},observer=observer)
    status=dict(schema=collection.STATUS,video_id=p['video_id'],state='complete',next_block=1,
                receipt_sha256=audio.digest(receipt),plan_sha256=audio.digest(p),
                config_sha256=audio.digest(cfg),training_authorized=False,
                batches=[dict(first_block=0,manifest_sha256=audio.digest(manifest))])
    collection.save(directory/'status.json',status)
    path=target/manifest['blocks'][0]['file']
    row=audio.load_json(path)
    candidate,=row['speaker_candidates']['rows']
    kwargs=dict(status_pin=audio.digest(status),plan_path=plan,config_path=cfg_path,
                block_index=0,candidate_pin=audio.digest(candidate))
    return directory,kwargs,receipt,candidate,path


def test_prepare_native_audio_and_provenance(committed,tmp_path):
    directory,kwargs,receipt,candidate,_=committed
    output=tmp_path/'review'
    result=handoff.prepare(directory,output,**kwargs)
    with wave.open(str(output/'candidate.wav'),'rb') as f:
        assert f.getframerate()==48000 and f.getnchannels()==1
        assert f.getnframes()==8*48000
        assert hashlib.sha256(f.readframes(f.getnframes())).hexdigest()==candidate['pcm_sha256']
    assert result['listening_wav_sha256']==audio.file_sha(output/'candidate.wav')
    ctx=result['context']
    assert ctx['origin']['reference']=='https://youtu.be/abcdefghijk'
    assert ctx['origin']['capture_receipt_sha256']==audio.digest(receipt)
    claims={r['field']:r for r in ctx['claims']}
    assert claims['speaker-origin-leads']['status']=='model-hypothesis'
    assert claims['speaker-origin-leads']['value'][0]['place']=='Liverpool'
    assert all(r['interval'] is None for r in claims.values())
    assert not result['training_authorized']


@pytest.mark.parametrize('change',['status','candidate','asset','workspace'])
def test_prepare_rejects_changed_or_exposed_input(committed,tmp_path,change):
    directory,kwargs,_,_,path=committed
    output=tmp_path/'review'
    if change=='status':kwargs['status_pin']='0'*64
    elif change=='candidate':kwargs['candidate_pin']='0'*64
    elif change=='asset':path.write_bytes(path.read_bytes()+b' ')
    else:output=tmp_path/'workspace'/'review'
    with pytest.raises(ValueError):
        handoff.prepare(directory,output,**kwargs)
    assert not output.exists()


def test_independent_review_stages_only_pending(committed,tmp_path):
    directory,kwargs,receipt,candidate,_=committed
    evidence,clip,_=handoff.selected(directory,**kwargs)
    r=clip.rate
    # Independently reviewed words leave genuine boundary context; the
    # native selector refuses candidates touching the reconstructed block edge.
    obs=observation(clip,[('guest',clip.start+r//2,clip.end-r//2,'Here is some ordinary conversation for review')])
    obs.update(events={'intervals':[{'start':clip.start,'end':clip.end,
            'scores':{'Speech':.99,'Music':.0,'Singing':.0}}]},
        quality={'intervals':[]},pitch={'frames':[]},phones=None,
        phone_request={'status':'no-safe-words'})
    words=[{'start':w['start'],'end':w['end'],'text':w['text'],
            'confidence':.98,'phones':['a'],'clause_end':False} for w in obs['asr']['words']]
    review=dict(observation_sha256=q.digest(obs),pipeline_sha256=PIN,alignment_evidence=REVIEW,
        quality_evidence=REVIEW,turns=[dict(start=clip.start,end=clip.end,speaker='anonymous',words=words)],
        quality=[dict(start=clip.start,end=clip.end,speech_quality=.95,clean_background=.95,
                      overlap=0.,music=0.,clipped=0.,bandwidth_hz=10000,aligned=True)])
    qualification=q.qualification(outcomes(),pipeline_sha256=PIN,independence_evidence=REVIEW)
    corpus=Corpus(tmp_path/'research.sqlite',research_only=True)
    group=h('video-group')
    basis=basis_for(clip,{'group_sha256':group})
    basis['capture_receipt_sha256']=audio.digest(receipt)
    grant=corpus.grant_research(source_pcm_sha256=clip.pcm_sha256,group_sha256=group,
        speaker='speaker-fixture',capture_receipt_sha256=audio.digest(receipt),
        research_basis=basis,speaker_consent_evidence=REVIEW,expires_utc=future(1))
    options=dict(observation=obs,observation_pin=q.digest(obs),review=review,review_pin=q.digest(review),
                 pipeline_sha256=PIN,qualification_report=qualification,qualification_sha256=q.digest(qualification),
                 group_sha256=group,grant_id=grant,**kwargs)
    ids=handoff.stage(directory,corpus,**options)
    assert len(ids)==1 and corpus.pending()==ids
    assert handoff.stage(directory,corpus,**options)==ids
    record,pcm=corpus.inspect_pending(ids[0])
    assert record['context']['origin']==evidence['context']['origin']
    from gobshite.synthesis_youtube_outcomes import publisher
    assert publisher(record)==receipt['video']['channel_id']
    start, end = record['candidate']['start'], record['candidate']['end']
    assert (start,end)==(clip.start+r//2-round(.10*r),clip.end-r//2+round(.15*r))
    assert pcm==clip.slice(start,end)
    assert record['context']['claims'][:-1]==evidence['context']['claims']
    final=record['context']['claims'][-1]
    assert final['field']=='final-clip-source-position'
    assert final['value']['native_frames']==[record['candidate']['start'],record['candidate']['end']]
    assert final['value']['local_presentation']['status']=='verified-local'
    assert final['value']['local_presentation']['runs']==[[record['candidate']['start'],record['candidate']['end'],record['candidate']['start']]]
    with pytest.raises(PermissionError,match='approved'):
        corpus.export(tmp_path/'not-approved',ids,qualification_report=qualification,
                      qualification_sha256=q.digest(qualification))
    with pytest.raises(ValueError,match='pin changed'):
        handoff.stage(directory,corpus,**{**options,'review_pin':'0'*64})
    # The local audit joins exact acquisition receipts, not publisher totals.
    from gobshite import youtube_publisher_efficiency as efficiency
    from gobshite import youtube_efficiency_metrics as metrics
    from gobshite import synthesis_coverage_index as index
    from test_synthesis_corpus import approve, export_args
    from test_synthesis_research_coverage import TARGET
    status=audio.load_json(directory/'status.json')
    exposure=collection.verify_progress(directory,status)
    channel=receipt['video']['channel_id']
    def audit():
        rows,info=efficiency.corpus_rows(corpus.path,q.digest(qualification))
        assert info['complete']
        cached,progress=efficiency.corpus_rows(corpus.path,q.digest(qualification),incremental=True)
        assert progress['complete'] and cached==rows
        repeated,progress=efficiency.corpus_rows(corpus.path,q.digest(qualification),incremental=True)
        assert repeated==rows and progress['newly_indexed_rows']==0
        return metrics.summarize([exposure],cached)['channels'][channel]
    assert audit()['pending']==1 and audit()['recorded_review_acceptance'] is None
    approve(corpus,ids[0])
    assert audit()['approved_seconds_per_analysed_hour'] is None
    index.current(corpus,TARGET,**export_args(options))
    measured=audit()
    assert measured['recorded_review_acceptance']==1
    assert measured['current_approved_seconds']==(end-start)/r
    assert measured['approved_seconds_per_analysed_hour']==pytest.approx(3600*(end-start)/receipt['frames'])
    corpus.revoke(grant)
    assert audit()['inactive_approved']==1 and audit()['current_approved_seconds']==0
    with pytest.raises(PermissionError):
        handoff.stage(directory,corpus,**options)


@pytest.mark.parametrize('name',['inside-source','ancestor','workspace-sibling','relative','symlink'])
def test_private_destination(tmp_path,name):
    directory=tmp_path/'workspace'/'.gobshite'/'youtube-collection'/'abcdefghijk'
    directory.mkdir(parents=True)
    targets={'inside-source':directory/'out','ancestor':directory.parent,
             'workspace-sibling':tmp_path/'workspace'/'public','relative':Path('relative'),
             'symlink':tmp_path/'alias'}
    if name=='symlink':
        try: targets[name].symlink_to(directory,target_is_directory=True)
        except OSError: pytest.skip('Symlink unavailable')
    with pytest.raises(ValueError):handoff.private_destination(directory,targets[name])
    handoff.private_destination(directory,tmp_path/'private-review')


def test_automatic_review_queue_from_committed_candidate(committed,tmp_path,monkeypatch):
    from gobshite import youtube_review_queue as queue
    directory,kwargs,receipt,candidate,_=committed
    root=directory.parent
    scratch=tmp_path/'scratch'
    full_path=tmp_path/'full.json'
    full_path.write_text('{}',encoding='utf-8')
    full_pin='f'*64
    cfg,event={},full_path
    monkeypatch.setattr(handoff,'full_config',lambda *a,**kw:(cfg,event))
    current=audio.load_json(directory/'status.json')
    row={'video_id':directory.name,'plan':str(kwargs['plan_path']),
         'config':str(kwargs['config_path']),'plan_sha256':current['plan_sha256'],
         'config_sha256':current['config_sha256']}
    calls=[]
    def analyse(block,cfg,event,scratch,guard):
        calls.append('analyse')
        guard()
        obs=observation(block,[('guest',block.start,block.end,'Synthetic ordinary speech')])
        obs.update(events={'intervals':[]},quality={'intervals':[]},
                   pitch={'frames':[]},phone_request={'status':'no-safe-words'},phones=None)
        return obs
    doc={'full_analysis':{'config':str(full_path),'config_sha256':full_pin},
         'max_storage_bytes':2*1024**3,'min_free_bytes':256*1024**2}
    monkeypatch.setattr(queue.shutil,'disk_usage',lambda p:SimpleNamespace(free=10*1024**3))
    worker=queue.ReviewQueue()
    assert worker.tick(root,doc,[row],scratch,0,lambda:calls.append('release'),lambda:False,analyse=analyse)
    assert calls==['release','analyse']
    result=queue.worklist(root,[row],full_pin)
    item,=result['rows']
    assert item['candidate_sha256']==audio.digest(candidate)
    assert item['source_position']['native_frames']==candidate['native_frames']
    assert item['source_position']['approximate_seek_url'].endswith('?t=6')
    assert not result['training_authorized']
    assert not queue.ReviewQueue().tick(root,doc,[row],scratch,0,lambda:calls.append('release'),lambda:False,analyse=analyse)
    assert calls==['release','analyse']
    from gobshite import youtube_panel as panel
    import base64
    prepared=item['prepared_sha256']
    request={'operation':'detail','item':item['id'],'prepared_pin':prepared}
    detail=panel.dispatch(root,[row],full_pin,request)
    assert detail['source_position']==item['source_position']
    assert detail['sample_rate']==48000 and detail['channels']==1
    assert detail['origin_claims'][0]['place']=='Liverpool'
    assert len(detail['waveform'])==256 and not detail['training_authorized']
    payload=panel.dispatch(root,[row],full_pin,{**request,'operation':'audio'})
    assert base64.b64decode(payload['wav_base64'])==(root/'review-queue'/item['id']/'candidate.wav').read_bytes()
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,{**request,'prepared_pin':'0'*64})
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,{**request,'path':'/private/source.wav'})
    load={**request,'operation':'draft-load','observation_pin':item['observation_sha256']}
    assert panel.dispatch(root,[row],full_pin,load)=={'draft':None}
    readiness={**load,'operation':'review-readiness'}
    initial=panel.dispatch(root,[row],full_pin,readiness)
    assert initial['draft_blockers']==['transcript-unconfirmed','acoustic-unconfirmed','phonetic-unconfirmed']
    assert initial['submission_authorized'] is False
    assert not (root/'review-dispositions.sqlite').exists()
    save={**load,'operation':'draft-save','rows':[{'text':'Corrected','start':'0','end':'1000'}],
          'confirmed':True,'expected_sha256':None}
    draft=panel.dispatch(root,[row],full_pin,save)['draft']
    assert draft['record']['binding']['source_start']==candidate['native_frames'][0]
    assert draft['record']['binding']['frames']==detail['frames']
    assert draft['record']['training_authorized'] is False
    assert panel.dispatch(root,[row],full_pin,load)=={'draft':draft}
    assert panel.dispatch(root,[row],full_pin,save)=={'draft':draft}
    assert panel.dispatch(root,[row],full_pin,request)==detail
    assert len(queue.worklist(root,[row],full_pin)['rows'])==1
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,{**load,'observation_pin':'0'*64})
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,{**save,'rows':[{'text':'Other','start':'0','end':'1000'}]})
    acoustic_load={**load,'operation':'acoustic-load'}
    assert panel.dispatch(root,[row],full_pin,acoustic_load)=={'draft':None}
    acoustic_save={**acoustic_load,'operation':'acoustic-save','expected_sha256':None,
                   'confirmed':True,'intervals':[{'start':0,'end':1000,
                       'background':'clean','overlap':'uncertain','music':'absent',
                       'clipping':'not-audible','clarity':'clear'}]}
    acoustic=panel.dispatch(root,[row],full_pin,acoustic_save)['draft']
    assert acoustic['record']['binding']==draft['record']['binding']
    assert acoustic['record']['training_authorized'] is False
    assert panel.dispatch(root,[row],full_pin,acoustic_load)=={'draft':acoustic}
    assert panel.dispatch(root,[row],full_pin,acoustic_save)=={'draft':acoustic}
    assert panel.dispatch(root,[row],full_pin,load)=={'draft':draft}
    assert panel.dispatch(root,[row],full_pin,request)==detail
    assert len(queue.worklist(root,[row],full_pin)['rows'])==1
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,{**acoustic_load,'observation_pin':'0'*64})
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,{**acoustic_save,'intervals':[
            {**acoustic_save['intervals'][0],'end':detail['frames']+1}]})
    phones_load={**load,'operation':'phone-hypotheses','word_index':None}
    assert panel.dispatch(root,[row],full_pin,phones_load)=={
        'status':'unavailable','words':[],'training_authorized':False}
    phonetic_load={**load,'operation':'phonetic-load','transcript_pin':draft['draft_sha256']}
    assert panel.dispatch(root,[row],full_pin,phonetic_load)=={'draft':None}
    phonetic_save={**phonetic_load,'operation':'phonetic-save','expected_sha256':None,
                   'confirmed':True,'rows':[{'word_index':0,'status':'annotated',
                     'phones':[{'phone':'k','start':0,'end':100}]}]}
    phonetic=panel.dispatch(root,[row],full_pin,phonetic_save)['draft']
    assert phonetic['record']['transcript_sha256']==draft['draft_sha256']
    assert phonetic['record']['training_authorized'] is False
    assert panel.dispatch(root,[row],full_pin,phonetic_load)=={'draft':phonetic}
    assert panel.dispatch(root,[row],full_pin,phonetic_save)=={'draft':phonetic}
    with pytest.raises(PermissionError):
        panel.dispatch(root,[row],full_pin,{**phonetic_load,'transcript_pin':'0'*64})
    assert panel.dispatch(root,[row],full_pin,load)=={'draft':draft}
    assert panel.dispatch(root,[row],full_pin,acoustic_load)=={'draft':acoustic}
    preflight=panel.dispatch(root,[row],full_pin,readiness)
    assert preflight['transcript']['sha256']==draft['draft_sha256']
    assert preflight['acoustic']['sha256']==acoustic['draft_sha256']
    assert preflight['phonetic']['sha256']==phonetic['draft_sha256']
    assert preflight['assessed_word_span_frames']==1000
    assert preflight['clear_word_span_frames']==0
    assert preflight['phonetic_gap_frames']==900
    assert preflight['draft_blockers']==['word-span-acoustic-defect-or-uncertainty','phonetic-coverage-gaps']
    assert preflight['submission_authorized'] is preflight['training_authorized'] is False
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,{**readiness,'observation_pin':'0'*64})
    (root/'review-queue'/item['id']/'candidate.wav').write_bytes(b'changed')
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,readiness)
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,phonetic_load)
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,acoustic_load)
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,load)
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,request)
    with pytest.raises(ValueError,match='asset changed'):
        queue.worklist(root,[row],full_pin)

    # Dismissal does not reopen tampered or expired audio, and must not
    # remove the source. The pinned prepared observation identifies the
    # exact candidate the operator is dismissing.
    decision={**request,'operation':'dismiss','observation_pin':item['observation_sha256'],
              'reason':'quality'}
    for bad in ({'observation_pin':'0'*64},{'prepared_pin':'0'*64},
                {'reason':'arbitrary'},{'reason':['quality']},{'path':'/private'},
                {'operation':'stage'}):
        with pytest.raises(ValueError):
            panel.dispatch(root,[row],full_pin,{**decision,**bad})
    from gobshite import youtube_review_disposition as dispositions
    assert dispositions.get(root,item['id'],prepared) is None
    receipt=panel.dispatch(root,[row],full_pin,decision)
    assert receipt['outcome']=='dismissed' and receipt['corpus_ids']==[]
    assert receipt['request']['evidence_sha256']==item['observation_sha256']
    assert not receipt['training_authorized']
    assert panel.dispatch(root,[row],full_pin,decision)==receipt
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,{**decision,'reason':'duplicate'})
    assert queue.worklist(root,[row],full_pin)['rows']==[]
    assert (root/'review-queue'/item['id']/'candidate.wav').read_bytes()==b'changed'
    with pytest.raises(PermissionError):
        panel.dispatch(root,[row],full_pin,request)
    with pytest.raises(PermissionError):
        panel.dispatch(root,[row],full_pin,load)
    with pytest.raises(PermissionError):
        panel.dispatch(root,[row],full_pin,acoustic_load)
    with pytest.raises(PermissionError):
        panel.dispatch(root,[row],full_pin,phonetic_load)
    with pytest.raises(PermissionError):
        panel.dispatch(root,[row],full_pin,readiness)


def test_saved_bundle_to_qualified_pending_corpus(committed,tmp_path,monkeypatch):
    """Exercise the real prepared-source and corpus route with synthetic evidence."""
    from gobshite import youtube_review_queue as queue
    from gobshite import youtube_panel as panel
    from gobshite import youtube_review_bundle as bundles
    directory,kwargs,receipt,candidate,_=committed
    root=directory.parent
    scratch=tmp_path/'scratch'
    full_path=tmp_path/'full.json'
    full_path.write_text('{}',encoding='utf-8')
    full_pin='f'*64
    monkeypatch.setattr(handoff,'full_config',lambda *a,**kw:({},full_path))
    status=audio.load_json(directory/'status.json')
    row={'video_id':directory.name,'plan':str(kwargs['plan_path']),
         'config':str(kwargs['config_path']),'plan_sha256':status['plan_sha256'],
         'config_sha256':status['config_sha256']}
    def analyse(block,cfg,event,scratch,guard):
        guard()
        obs=observation(block,[('guest',block.start+block.rate//2,block.end-block.rate//2,
                                  'Here is some ordinary conversation for review')])
        obs.update(events={'intervals':[{'start':block.start,'end':block.end,
                   'scores':{'Speech':.99,'Music':0.,'Singing':0.}}]},
                   quality={'intervals':[]},pitch={'frames':[]},phones=None,
                   phone_request={'status':'no-safe-words'})
        return obs
    doc={'full_analysis':{'config':str(full_path),'config_sha256':full_pin},
         'max_storage_bytes':2*1024**3,'min_free_bytes':256*1024**2}
    monkeypatch.setattr(queue.shutil,'disk_usage',lambda p:SimpleNamespace(free=10*1024**3))
    assert queue.ReviewQueue().tick(root,doc,[row],scratch,0,lambda:None,lambda:False,analyse=analyse)
    item,=queue.worklist(root,[row],full_pin)['rows']
    def guard():
        return panel.resolve(root,[row],full_pin,item['id'],item['prepared_sha256'])
    _,clip,obs,_,_=guard()
    from gobshite import youtube_review_draft as drafts
    from gobshite import youtube_acoustic_draft as acoustic
    from gobshite import youtube_phonetic_draft as phonetic
    binding=drafts.binding(item['id'],item['prepared_sha256'],item['observation_sha256'],clip.frames,clip.start)
    words=[dict(text=w['text'],start=str(w['start']-clip.start),end=str(w['end']-clip.start)) for w in obs['asr']['words']]
    transcript=drafts.save(root,binding,words,True,None,guard)
    acoustic.save(root,binding,[dict(start=0,end=clip.frames,background='clean',overlap='absent',
                  music='absent',clipping='not-audible',clarity='clear')],True,None,guard)
    phonetic.save(root,binding,transcript['draft_sha256'],[
        dict(word_index=i,status='annotated',phones=[dict(phone='a',start=int(w['start']),end=int(w['end']))])
        for i,w in enumerate(words)],True,None,guard)
    bundle=bundles.snapshot(root,binding,guard)
    independent=dict(observation_sha256=q.digest(obs),pipeline_sha256=PIN,alignment_evidence=REVIEW,
        quality_evidence=REVIEW,turns=[dict(start=clip.start,end=clip.end,speaker='anonymous',words=[
            dict(start=w['start'],end=w['end'],text=w['text'],confidence=.98,phones=['a'],clause_end=False)
            for w in obs['asr']['words']])],
        quality=[dict(start=clip.start,end=clip.end,speech_quality=.95,clean_background=.95,
                      overlap=0.,music=0.,clipped=0.,bandwidth_hz=10000,aligned=True)])
    qualification=q.qualification(outcomes(),pipeline_sha256=PIN,independence_evidence=REVIEW)
    corpus=Corpus(tmp_path/'research.sqlite',research_only=True)
    group=h('video-group')
    basis=basis_for(clip,{'group_sha256':group})
    basis['capture_receipt_sha256']=audio.digest(receipt)
    grant=corpus.grant_research(source_pcm_sha256=clip.pcm_sha256,group_sha256=group,
        speaker='speaker-fixture',capture_receipt_sha256=audio.digest(receipt),
        research_basis=basis,speaker_consent_evidence=REVIEW,expires_utc=future(1))
    review_path=tmp_path/'review.json'
    qualification_path=tmp_path/'qualification.json'
    qualification_path.write_text(json.dumps(qualification),encoding='utf-8')
    stage_inputs=dict(corpus=str(corpus.path),review=str(review_path),
        review_sha256=q.digest(independent),pipeline_sha256=PIN,qualification=str(qualification_path),
        qualification_sha256=q.digest(qualification),group_sha256=group,grant_id=grant)
    options=dict(item=item['id'],prepared_pin=item['prepared_sha256'],action='stage',
        evidence_pin=item['observation_sha256'],stage_inputs=stage_inputs,review_bundle_sha256=audio.digest(bundle))
    review_path.write_text(json.dumps(independent),encoding='utf-8')
    with pytest.raises(ValueError,match='bundle changed'):
        queue.decide(root,[row],full_pin,**{**options,'review_bundle_sha256':'0'*64})
    assert corpus.pending()==[] and bundles.snapshot(root,binding,guard)==bundle
    from gobshite import youtube_panel_stage as staging
    manifest=staging.validate_manifest({'schema':staging.SCHEMA,'decisions':[options]})
    request={'operation':'stage-status','item':item['id'],'prepared_pin':item['prepared_sha256'],
             'observation_pin':item['observation_sha256']}
    assert panel.dispatch(root,[row],full_pin,request)['state']=='not-provisioned'
    provisioned=panel.dispatch(root,[row],full_pin,request,stage_manifest=manifest)
    assert provisioned=={'state':'provisioned','decision_sha256':audio.digest(options),
                         'receipt':None,'training_authorized':False}
    submit={**request,'operation':'stage-submit','decision_pin':audio.digest(options)}
    with pytest.raises(PermissionError):
        panel.dispatch(root,[row],full_pin,{**submit,'decision_pin':'0'*64},stage_manifest=manifest)
    with pytest.raises(ValueError):
        panel.dispatch(root,[row],full_pin,{**submit,'stage_inputs':stage_inputs},stage_manifest=manifest)
    assert corpus.pending()==[]
    # Lose the journal response after the independent corpus transaction
    # commits. The immutable same-bundle retry must not duplicate the clip.
    original_stage=handoff.stage
    def interrupted_stage(*args,**kw):
        original_stage(*args,**kw)
        raise InterruptedError('Synthetic lost disposition response')
    monkeypatch.setattr(handoff,'stage',interrupted_stage)
    with pytest.raises(InterruptedError):
        panel.dispatch(root,[row],full_pin,submit,stage_manifest=manifest)
    staged_ids=corpus.pending()
    assert len(staged_ids)==1
    monkeypatch.setattr(handoff,'stage',original_stage)
    response=panel.dispatch(root,[row],full_pin,submit,stage_manifest=manifest)
    result=response['receipt']
    assert result['corpus_ids']==staged_ids
    assert response['decision_sha256']==audio.digest(options)
    assert panel.dispatch(root,[row],full_pin,submit,stage_manifest=manifest)==response
    terminal=panel.dispatch(root,[row],full_pin,request,stage_manifest=manifest)
    assert terminal['state']=='staged' and terminal['receipt']==result
    assert result['outcome']=='staged' and not result['training_authorized']
    assert result['request']['inputs_sha256']==audio.digest({
        'stage_inputs':stage_inputs,'review_bundle_sha256':audio.digest(bundle)})
    assert len(result['corpus_ids'])==1 and corpus.pending()==result['corpus_ids']
    from gobshite import panel_pending_corpus as pending_panel
    assert pending_panel.list_pending(corpus.path,None)['clip_ids']==result['corpus_ids']
    key=result['corpus_ids'][0]
    inspection=pending_panel.detail(corpus.path,key)
    record,pcm=corpus.inspect_pending(key)
    annotations=record['review_annotations']
    assert annotations['bundle_sha256']==audio.digest(bundle)
    assert annotations['scope']==[record['candidate']['start'],record['candidate']['end']]
    assert annotations['coordinate_system']=='absolute-native-source-frames'
    assert annotations['sample_rate']==clip.rate
    assert annotations['applies_to']=='staged-transcript'
    assert annotations['phone_boundaries_independently_verified'] is False
    for word in annotations['words']:
        original=words[word['bundle_word_index']]
        assert word['start']==clip.start+int(original['start'])
        assert word['end']==clip.start+int(original['end'])
        assert word['phones']==[dict(phone='a',start=word['start'],end=word['end'])]
    assert inspection['transcript']==record['candidate']['text']
    assert inspection['audio']['pcm_sha256']==record['pcm_sha256']
    assert inspection['final_review_required'] and not inspection['export_authorized']
    import base64,io,wave
    with wave.open(io.BytesIO(base64.b64decode(pending_panel.audio(corpus.path,key)['wav_base64'])),'rb') as stream:
        assert stream.readframes(stream.getnframes())==pcm
    assert corpus.pending()==result['corpus_ids']
    assert queue.decide(root,[row],full_pin,**options)==result
    assert queue.worklist(root,[row],full_pin)['rows']==[]
    with pytest.raises(PermissionError,match='approved'):
        corpus.export(tmp_path/'not-approved',result['corpus_ids'],qualification_report=qualification,
                      qualification_sha256=q.digest(qualification))
    from gobshite import panel_corpus_decision as final
    from gobshite.synthesis_corpus import CHECKS
    assert final.status(corpus.path,key)['decision']=='pending'
    review=dict(decision='approved',speaker='speaker-fixture',dialect='fixture',
                transcript='Corrected final transcript',checks={k:True for k in CHECKS},evidence=REVIEW)
    with pytest.raises(PermissionError):
        final.decide(corpus.path,key,{**review,'speaker':'wrong-speaker'})
    approved=final.decide(corpus.path,key,review)
    assert approved['decision']=='approved' and not approved['training_authorized']
    assert final.decide(corpus.path,key,review)==approved
    assert final.status(corpus.path,key)['receipt']==approved
    assert corpus.pending()==[]
    with pytest.raises(ValueError):
        final.decide(corpus.path,key,{**review,'decision':'rejected'})
    exported=tmp_path/'annotated-export'
    args=dict(qualification_report=qualification,qualification_sha256=q.digest(qualification))
    outcome=corpus.export(exported,[key],**args)
    saved=json.loads((exported/'manifest.json').read_text(encoding='utf-8'))['entries'][0]
    assert saved['record']['review_annotations']==annotations
    assert saved['review']['transcript']=='Corrected final transcript'
    assert saved['review']['corrected_text_has_verified_alignment'] is False
    assert saved['record']['candidate']['text']!=saved['review']['transcript']
    from gobshite.synthesis_annotation_contract import annotation_view
    view=annotation_view(saved)
    assert view['final_transcript_matches'] is False
    assert view['source_scope']==annotations['scope']
    assert view['staged_transcript']==saved['record']['candidate']['text']
    assert view['staged_words'][0]['start']==annotations['words'][0]['start']-annotations['scope'][0]
    assert view['staged_words'][0]['phones'][0]['end']==annotations['words'][0]['phones'][0]['end']-annotations['scope'][0]
    assert view['training_authorized'] is False
    assert corpus.revalidate(exported,expected_manifest_sha256=outcome['manifest_sha256'],**args)==outcome
    # Even a newly pinned edited export must match the live immutable corpus.
    path=exported/'manifest.json'
    original=path.read_bytes()
    doc=json.loads(original)
    doc['entries'][0]['record']['review_annotations']['words'][0]['phones'][0]['end']-=1
    changed=json.dumps(doc).encode()
    path.write_bytes(changed)
    from gobshite.synthesis_corpus import sha_bytes
    with pytest.raises(ValueError,match='metadata or grant changed'):
        corpus.revalidate(exported,expected_manifest_sha256=sha_bytes(changed),**args)
    path.write_bytes(original)
    corpus.revoke(grant)
    with pytest.raises(PermissionError):
        corpus.revalidate(exported,expected_manifest_sha256=outcome['manifest_sha256'],**args)
    assert final.status(corpus.path,key)['receipt']==approved
    with pytest.raises(PermissionError):
        corpus.export(tmp_path/'revoked',result['corpus_ids'],qualification_report=qualification,
                      qualification_sha256=q.digest(qualification))
