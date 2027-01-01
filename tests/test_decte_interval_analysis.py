"""Synthetic evidence tests; no actual model inference or restricted corpus."""
import json
import wave

import pytest

from gobshite import decte_alignment_import as decte
from gobshite import decte_interval_analysis as analysis
from gobshite import licensed_speech_pending as cv
from gobshite import synthesis_acoustics as acoustics
from gobshite import synthesis_audio as native

ID='decten1tlsg01'
RATE=8000


def xml_bytes():
    return f'''<TEI xmlns="http://www.tei-c.org/ns/1.0" xml:id="{ID}">
    <teiHeader><profileDesc><particDesc><person xml:id="p1"/></particDesc></profileDesc></teiHeader>
    <text><group><text xml:id="{ID}necteortho"><body><u who="#p1">
    <anchor xml:id="{ID}necteortho0020"/>Publisher text only
    <anchor xml:id="{ID}necteortho0040"/></u></body></text></group></text></TEI>'''.encode()


def fake_observation(block,**kwargs):
    start=block.start
    rate=block.rate
    words=[{'start':start+rate+i*rate,'end':start+rate+(i+1)*rate,
            'text':'model','confidence':.95,'inside_core':True,'touches_block_edge':False}
           for i in range(5)]
    shared={'session':block.session,'native_pcm_sha256':block.pcm_sha256,
            'native_start':block.start,'native_end':block.end,'analysis_wav_sha256':'a'*64,
            'training_eligible':False}
    return {'schema':acoustics.SCHEMA,'session':block.session,'native_pcm_sha256':block.pcm_sha256,
            **{k:getattr(block,k) for k in ('start','end','rate','channels','core_start','core_end')},
            'analysis':{'wav_sha256':'a'*64},
            'events':{'intervals':[{'start':block.start,'end':block.end,
                                   'scores':{'Speech':.95,'Music':.01,'Singing':.01}}]},
            'asr':{**shared,'words':words,'flags':[]},
            'diarization':{**shared,'intervals':[{'start':block.start,'end':block.end,
                'activity':'single-cluster-detected','speakers':['speaker-0000']}]},
            'training_eligible':False}


@pytest.fixture
def local_pair(owned_tmp):
    xml=owned_tmp/'source.xml'
    audio=owned_tmp/'source.wav'
    alignment=owned_tmp/'alignment.json'
    scratch=owned_tmp/'scratch'
    scratch.mkdir()
    xml.write_bytes(xml_bytes())
    with wave.open(str(audio),'wb') as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(b'\x01\x00\x02\x00'*(40*RATE))
    decte.import_interview(xml,audio,alignment,interview=ID,xml_sha256=cv.file_sha(xml),
                            audio_sha256=cv.file_sha(audio),acknowledge=True)
    options={'alignment_sha256':cv.file_sha(alignment),'indices':[0],'scratch_root':scratch,
             'events':object(),'asr':object(),'diarizer':object(),'observer':fake_observation}
    return xml,audio,alignment,options


def test_native_clock_replay_and_provisional_proposals(local_pair,owned_tmp):
    xml,audio,alignment,opts=local_pair
    out=owned_tmp/'analysis.json'
    with pytest.raises(PermissionError):
        analysis.analyse(xml,audio,alignment,out,**opts)
    report=analysis.analyse(xml,audio,alignment,out,acknowledge=True,**opts)
    row=report['results'][0]
    assert row['observation']['start']==20*RATE and row['observation']['end']==40*RATE
    assert row['observation']['channels']==2
    assert row['publisher_interval_sha256']==analysis.q.digest(cv.read_json(alignment)['intervals'][0])
    assert len(row['proposals'])==1
    proposal=row['proposals'][0]
    assert (proposal['start'],proposal['end'])==(21*RATE,26*RATE)
    assert proposal['pcm_sha256']==cv.sha(b'\x01\x00\x02\x00'*(5*RATE))
    assert not proposal['speaker_verified'] and not proposal['alignment_verified']
    assert not proposal['training_eligible'] and not report['training_authorized']
    assert 'Publisher text only' not in out.read_text()
    assert cv.read_json(out)==report


@pytest.mark.parametrize('mode',['overlap','music','flagged','bad-clock','bad-input'])
def test_shared_evidence_veto_or_reject(local_pair,owned_tmp,mode):
    xml,audio,alignment,opts=local_pair
    def observer(block,**kwargs):
        obs=fake_observation(block)
        if mode=='overlap':
            obs['diarization']['intervals'][0].update(
                {'activity':'overlap-detected','speakers':['speaker-0000','speaker-0001']})
        elif mode=='music':
            obs['events']['intervals'][0]['scores']['Music']=.9
        elif mode=='flagged':
            obs['asr']['flags']=['unmappable-word-timing']
        elif mode=='bad-clock':
            obs['diarization']['intervals'][0]['end']-=1
        else:
            obs['asr']['analysis_wav_sha256']='b'*64
        return obs
    opts['observer']=observer
    out=owned_tmp/'analysis.json'
    if mode.startswith('bad-'):
        with pytest.raises(ValueError):
            analysis.analyse(xml,audio,alignment,out,acknowledge=True,**opts)
        assert not out.exists()
    else:
        result=analysis.analyse(xml,audio,alignment,out,acknowledge=True,**opts)
        assert result['results'][0]['proposals']==[]


def test_modified_publisher_interval_fails_replay(local_pair,owned_tmp):
    xml,audio,alignment,opts=local_pair
    doc=cv.read_json(alignment)
    doc['intervals'][0]['end_ms']-=1000
    alignment.write_text(json.dumps(doc))
    opts['alignment_sha256']=cv.file_sha(alignment)
    with pytest.raises(ValueError,match='replay differs'):
        analysis.analyse(xml,audio,alignment,owned_tmp/'analysis.json',acknowledge=True,**opts)


def quality_observation(block,**kwargs):
    from gobshite import synthesis_quality as quality
    obs=fake_observation(block,**kwargs)
    obs['quality']={**{k:obs['asr'][k] for k in ('session','native_pcm_sha256',
                    'native_start','native_end','analysis_wav_sha256','training_eligible')},
                    'schema':quality.SCHEMA,'native_rate':block.rate,
                    'calibrated_quality_verified':False,'status':'estimated',
                    'intervals':[{'start':block.start,'end':block.end,
                                  'mos':{'SIG':3.0,'BAK':3.1,'OVRL':3.2}}]}
    return obs


def test_quality_context_bound_and_missing_quality_rejected(local_pair,owned_tmp):
    xml,audio,alignment,opts=local_pair
    opts.update(observer=quality_observation,quality=object())
    out=owned_tmp/'analysis.json'
    result=analysis.analyse(xml,audio,alignment,out,acknowledge=True,**opts)
    assert result['results'][0]['observation']['quality']['status']=='estimated'
    assert not result['results'][0]['observation']['quality']['calibrated_quality_verified']
    def wrong(block,**kwargs):
        obs=quality_observation(block,**kwargs)
        obs['quality']['analysis_wav_sha256']='b'*64
        return obs
    opts['observer']=wrong
    with pytest.raises(ValueError,match='Quality observations'):
        analysis.analyse(xml,audio,alignment,owned_tmp/'bad.json',acknowledge=True,**opts)
    opts['observer']=fake_observation
    with pytest.raises(ValueError,match='Requested quality evidence'):
        analysis.analyse(xml,audio,alignment,owned_tmp/'missing.json',acknowledge=True,**opts)


def test_exact_native_review_package_and_independent_reference(local_pair,owned_tmp):
    from gobshite import decte_native_review as review
    xml,audio,alignment,opts=local_pair
    opts.update(observer=quality_observation,quality=object())
    receipt=owned_tmp/'analysis.json'
    analysis.analyse(xml,audio,alignment,receipt,acknowledge=True,**opts)
    pins={'alignment_sha256':opts['alignment_sha256'],'analysis_sha256':cv.file_sha(receipt)}
    package=owned_tmp/'package'
    with pytest.raises(PermissionError):
        review.extract(xml,audio,alignment,receipt,package,interval_index=0,proposal_index=0,**pins)
    meta=review.extract(xml,audio,alignment,receipt,package,interval_index=0,proposal_index=0,
                        acknowledge=True,**pins)
    assert meta['quality_status']=='estimated' and meta['quality_context_count']==1
    assert meta['start']==21*RATE and meta['end']==26*RATE
    assert meta['review']=='pending-independent-listening'
    assert 'model' not in (package/'package.json').read_text()
    with wave.open(str(package/'clip.wav'),'rb') as wav:
        assert wav.getframerate()==RATE and wav.getnchannels()==2
        assert wav.readframes(wav.getnframes())==b'\x01\x00\x02\x00'*(5*RATE)
    package_pin=cv.file_sha(package/'package.json')
    ref={'schema':review.ANNOTATION,'package_sha256':package_pin,
         'listening_evidence_sha256':'a'*64,'independent_of_asr':True,
         'decision':'usable-for-further-review',
         'words':[{'start':(21+i)*RATE,'end':(22+i)*RATE,
                   'text':'different' if i==0 else 'model'} for i in range(5)]}
    annotation=owned_tmp/'annotation.json'
    annotation.write_text(json.dumps(ref))
    output=owned_tmp/'review.json'
    result=review.review(xml,audio,alignment,receipt,package,annotation,output,
        package_sha256=package_pin,annotation_sha256=cv.file_sha(annotation),acknowledge=True,**pins)
    assert result['reference_word_error_rate']==pytest.approx(.2)
    assert result['reference_words']==5 and not result['alignment_verified']
    assert not result['training_authorized'] and not result['training_eligible']
    assert 'different' not in output.read_text()
    ref['words'][0]['start']=20*RATE
    annotation.write_text(json.dumps(ref))
    with pytest.raises(ValueError,match='independently annotated native word'):
        review.review(xml,audio,alignment,receipt,package,annotation,owned_tmp/'bad.json',
            package_sha256=package_pin,annotation_sha256=cv.file_sha(annotation),acknowledge=True,**pins)
    ref['words'][0]['start']=21*RATE
    annotation.write_text(json.dumps(ref))
    with (package/'clip.wav').open('ab') as stream:
        stream.write(b'x')
    with pytest.raises(ValueError,match='package differs'):
        review.review(xml,audio,alignment,receipt,package,annotation,owned_tmp/'tampered.json',
            package_sha256=package_pin,annotation_sha256=cv.file_sha(annotation),acknowledge=True,**pins)


def test_panel_decte_blind_task_and_immutable_submission(local_pair,owned_tmp):
    import base64
    from gobshite import panel_decte as panel
    from gobshite import decte_native_review as review
    xml,audio,alignment,opts=local_pair
    receipt=owned_tmp/'analysis.json'
    analysis.analyse(xml,audio,alignment,receipt,acknowledge=True,**opts)
    pins={'alignment_sha256':opts['alignment_sha256'],'analysis_sha256':cv.file_sha(receipt)}
    package=owned_tmp/'package'
    review.extract(xml,audio,alignment,receipt,package,interval_index=0,proposal_index=0,
                   acknowledge=True,**pins)
    store=owned_tmp/'review-store'
    store.mkdir()
    config=owned_tmp/'panel.json'
    package_pin=cv.file_sha(package/'package.json')
    config.write_text(json.dumps({'schema':panel.SCHEMA,'acknowledge_source_terms':True,
        'xml':str(xml),'audio':str(audio),'alignment':str(alignment),'receipt':str(receipt),
        'package':str(package),'output_root':str(store),'package_sha256':package_pin,**pins}))
    pin=cv.file_sha(config)
    def call(op,**extra):
        return panel.dispatch(config,pin,{'operation':op,**extra})
    task=call('decte-task')
    assert task['package_sha256']==package_pin and task['frames']==5*RATE
    assert set(task)=={'package_sha256','wav_sha256','rate','channels','start','end','frames','training_authorized'}
    detail=call('decte-detail',package_sha256=package_pin)
    assert len(detail['waveform'])<=512
    assert base64.b64decode(call('decte-audio',package_sha256=package_pin)['wav_base64'])==(package/'clip.wav').read_bytes()
    with pytest.raises(ValueError):
        call('decte-detail',package_sha256='0'*64)
    with pytest.raises(ValueError):
        call('decte-task',path=str(xml))
    ref={'schema':review.ANNOTATION,'package_sha256':package_pin,
         'listening_evidence_sha256':'a'*64,'independent_of_asr':True,'decision':'usable-for-further-review',
         'words':[{'start':21*RATE,'end':22*RATE,'text':'independent'}]}
    bound={'package_sha256':package_pin}
    empty=call('decte-draft-load',**bound)
    assert empty['draft'] is None and empty['annotation'] is None and empty['receipt'] is None
    draft={'schema':panel.DRAFT,'package_sha256':package_pin,
           'words':[{'text':'','start':'','end':''}],'decision':'','evidence':'','pending':False}
    saved=call('decte-draft-save',**bound,expected_sha256=None,draft=draft)
    assert saved['draft']==draft and saved['draft_sha256']==cv.sha(panel.encoded(draft))
    assert call('decte-draft-save',**bound,expected_sha256=None,draft=draft)==saved
    assert call('decte-draft-load',**bound)==saved
    with pytest.raises(ValueError,match='Stale or locked'):
        call('decte-draft-save',**bound,expected_sha256=None,draft={**draft,'decision':'reject'})
    intent={**draft,'pending':True,'decision':ref['decision'],'evidence':ref['listening_evidence_sha256'],
            'words':[{**w,'start':str(w['start']),'end':str(w['end'])} for w in ref['words']]}
    pending=call('decte-draft-save',**bound,expected_sha256=saved['draft_sha256'],draft=intent)
    assert pending['annotation']==ref and pending['receipt'] is None
    assert call('decte-draft-load',**bound)==pending
    assert call('decte-draft-save',**bound,expected_sha256=saved['draft_sha256'],draft=intent)==pending
    with pytest.raises(ValueError,match='Stale or locked'):
        call('decte-draft-save',**bound,expected_sha256=pending['draft_sha256'],draft=draft)
    with pytest.raises(ValueError,match='stored intent'):
        call('decte-submit',**bound,annotation={**ref,'decision':'reject'})
    # Simulate the original immutable annotation having committed before the
    # receipt writer ran. Loading still reconstructs the exact pending request.
    (store/(package_pin+'.annotation.json')).write_bytes(panel.encoded(ref))
    assert call('decte-draft-load',**bound)==pending
    submitted=call('decte-submit',package_sha256=package_pin,annotation=ref)
    assert submitted==call('decte-submit',package_sha256=package_pin,annotation=ref)
    assert submitted['reference_words']==1 and not submitted['training_authorized']
    assert 'reference_word_error_rate' not in submitted
    complete=call('decte-draft-load',**bound)
    assert complete['receipt']==submitted and complete['annotation']==ref
    assert {p.name for p in store.iterdir()}=={package_pin+suffix for suffix in
        ('.annotation.json','.review.json','.draft.json','.lock')}
    with pytest.raises(ValueError):
        call('decte-submit',package_sha256=package_pin,annotation={**ref,'decision':'reject'})
    with (package/'clip.wav').open('ab') as stream:
        stream.write(b'x')
    with pytest.raises(ValueError):
        call('decte-audio',package_sha256=package_pin)
