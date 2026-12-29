"""Synthetic local files only: never download or process real archive speakers in CI."""
import copy
import wave
import pytest

from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_qualification as q

PIN='a'*64
WAV_PIN='b'*64
ANNOTATION='c'*64
LABELS=('<pad>','ɡ','o','ː','ə','ʊ')
R=24000


def make_wav(path,rate,value):
    with wave.open(str(path),'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(value.to_bytes(2,'little')*(6*rate))


@pytest.fixture
def reference(tmp_path):
    root=tmp_path/'archive'
    root.mkdir()
    make_wav(root/'sample-a.wav',R,1)
    make_wav(root/'sample-b.wav',16000,2)
    (root/'sample-a.txt').write_text('synthetic passage annotation',encoding='utf-8')
    for x in ('a','b'):
        (root/f'sample-{x}.flac').write_bytes(('synthetic source '+x).encode())
    rows=[{'id':f'sample-{x}','wav':f'sample-{x}.wav','source_audio':f'sample-{x}.flac',
           'transcription':'sample-a.txt' if x=='a' else None,
           'source_audio_sha256':saa.digest((root/f'sample-{x}.flac').read_bytes()),'source_group_sha256':x*64,
           'conversion_evidence_sha256':WAV_PIN} for x in ('a','b')]
    selection={'schema':saa.SELECTION,'rights_acknowledgement':
               'Synthetic fixtures only, private qualification permitted.',
               'items':rows}
    return root,selection


def annotated(root,selection):
    prepared=saa.prepare(root,selection,benchmark='goat-v1')
    doc=saa.template(prepared,ANNOTATION,evidence_class='synthetic')
    doc['items'][0].update(status='annotated',reference='a',start=2*R,end=3*R,
                          annotation_sha256=ANNOTATION)
    doc['items'][1]={k:doc['items'][1][k] for k in ('id','wav_sha256')}
    doc['items'][1].update(status='excluded',reason='unsupported-native-rate',
                           annotation_sha256=ANNOTATION)
    return prepared,doc


def observation(block):
    # Synthetic receipt from a mock observer, not a prediction from real audio.
    word={'start':2*R,'end':3*R,'text':'go','inside_core':True,
          'touches_block_edge':False,'confidence':.95}
    return {'schema':'gobshite.synthesis-acoustic-evidence.v1','session':block.session,
            'native_pcm_sha256':block.pcm_sha256,'rate':block.rate,'channels':block.channels,
            'start':block.start,'end':block.end,'core_start':block.core_start,'core_end':block.core_end,
            'training_eligible':False,'analysis':{'wav_sha256':WAV_PIN},
            'asr':{'flags':[],'words':[word]},
            'diarization':{'intervals':[{'start':block.start,'end':block.end,
                      'activity':'single-cluster-detected','speakers':['local']}]},
            'phones':{'native_pcm_sha256':block.pcm_sha256,'session':block.session,
                      'native_start':block.start,'native_end':block.end,'native_rate':block.rate,
                      'analysis_wav_sha256':WAV_PIN,'provenance':{'model_fingerprint':PIN},
                      'words':[{'start':2*R,'end':3*R,'greedy_phones':['ɡ','o','ː']}]}}


def test_prepare_is_deterministic_and_does_not_invent_labels(reference):
    root,selection=reference
    result=saa.prepare(root,selection,benchmark='goat-v1')
    assert result==saa.prepare(root,selection,benchmark='goat-v1')
    assert result['covered_families']==['goat']
    assert len(result['uncovered_families'])==4
    assert result['items'][0]['status']=='annotation-required'
    assert result['items'][1]['status']=='unsupported-native-rate'
    assert result['items'][1]['transcription_sha256'] is None
    assert all(row['reference_label'] is None and row['native_word_bounds'] is None for row in result['items'])
    assert not result['source_conversion_verified']
    assert not result['training_authorized']


def test_annotation_template_requires_complete_explicit_reference_decisions(reference):
    root,selection=reference
    prepared,doc=annotated(root,selection)
    ready,excluded=saa.annotations(prepared,doc)
    assert len(ready)==1 and excluded=={'unsupported-native-rate':1}
    pending=saa.template(prepared,ANNOTATION,evidence_class='synthetic')
    with pytest.raises(ValueError):
        saa.annotations(prepared,pending)
    doc['items'].pop()
    with pytest.raises(ValueError,match='Every prepared'):
        saa.annotations(prepared,doc)


def test_private_cases_connect_directly_to_existing_qualification(reference):
    root,selection=reference
    prepared,doc=annotated(root,selection)
    cases,summary=saa.run(root,prepared,doc,fingerprint=PIN,labels=LABELS,blank=0,
                          observe_block=observation)
    assert cases['evidence_class']=='synthetic'
    assert len(cases['cases'])==1
    assert cases['cases'][0]['reference']=='a'
    assert summary['exclusions']=={'unsupported-native-rate':1}
    assert summary['cases_sha256']==q.digest(cases)
    result=summary['evaluation']['families']['goat']['methods']
    assert result['exact']['counts']['a']['unsupported']==1
    assert result['segmented']['counts']['a']['a']==1
    assert not summary['evaluation']['qualification_passed']


def test_changed_audio_or_transcription_fails_before_inference(reference):
    root,selection=reference
    prepared,doc=annotated(root,selection)
    called=[]
    def observer(block):
        called.append(block)
        return observation(block)
    (root/'sample-a.txt').write_text('changed',encoding='utf-8')
    with pytest.raises(ValueError,match='transcription changed'):
        saa.run(root,prepared,doc,fingerprint=PIN,labels=LABELS,blank=0,observe_block=observer)
    assert not called
    (root/'sample-a.txt').write_text('synthetic passage annotation',encoding='utf-8')
    make_wav(root/'sample-a.wav',R,4)
    with pytest.raises(ValueError,match='audio changed'):
        saa.run(root,prepared,doc,fingerprint=PIN,labels=LABELS,blank=0,observe_block=observer)
    assert not called
    make_wav(root/'sample-a.wav',R,1)
    (root/'sample-a.flac').write_bytes(b'changed original')
    with pytest.raises(ValueError,match='Original archive audio digest differs'):
        saa.run(root,prepared,doc,fingerprint=PIN,labels=LABELS,blank=0,observe_block=observer)
    assert not called


def test_annotation_binding_and_unmatched_observation(reference):
    root,selection=reference
    prepared,doc=annotated(root,selection)
    bad=copy.deepcopy(doc)
    bad['items'][0]['wav_sha256']='f'*64
    with pytest.raises(ValueError,match='different decoded WAV'):
        saa.annotations(prepared,bad)
    def wrong(block):
        return {**observation(block),'session':'wrong'}
    with pytest.raises(ValueError,match='does not bind'):
        saa.run(root,prepared,doc,fingerprint=PIN,labels=LABELS,blank=0,observe_block=wrong)


def test_root_escape_and_duplicate_pcm_refused(reference):
    root,selection=reference
    bad=copy.deepcopy(selection)
    bad['items'][0]['wav']='../outside.wav'
    with pytest.raises(ValueError,match='below'):
        saa.prepare(root,bad)
    bad=copy.deepcopy(selection)
    bad['items'][1]['wav']='sample-a.wav'
    with pytest.raises(ValueError,match='Repeated decoded PCM'):
        saa.prepare(root,bad)


def test_output_never_overwrites(tmp_path):
    output=tmp_path/'private.json'
    saa.write_new(output,{'synthetic':True})
    before=output.read_bytes()
    with pytest.raises(ValueError,match='new canonical'):
        saa.write_new(output,{'changed':True})
    assert output.read_bytes()==before


def test_passage_defaults_and_complete_task_inventory(reference):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    assert prepared['schema']==saa.PASSAGE_PREPARED
    assert prepared['covered_families']==list(saa.qual.PASSAGE_FAMILIES)
    assert not prepared['uncovered_families']
    doc=saa.template(prepared,ANNOTATION,evidence_class='synthetic')
    assert doc['schema']==saa.PASSAGE_ANNOTATIONS
    assert len(doc['items'])==10
    assert len({(r['id'],r['family']) for r in doc['items']})==10
    assert all(r['status']=='pending' and r['reference'] is None for r in doc['items'])
    with pytest.raises(ValueError):
        saa.annotations(prepared,doc)


def passage_annotations(root,selection):
    prepared=saa.prepare(root,selection)
    doc=saa.template(prepared,ANNOTATION,evidence_class='synthetic')
    i=0
    for index,row in enumerate(doc['items']):
        if row['id']=='sample-a':
            start=R+i*(R//2)
            row.update(status='annotated',reference='a',start=start,end=start+R//4,
                       annotation_sha256=ANNOTATION)
            i+=1
        else:
            doc['items'][index]={k:row[k] for k in ('id','family','wav_sha256')}
            doc['items'][index].update(status='excluded',reason='unsupported-native-rate',
                                       annotation_sha256=ANNOTATION)
    return prepared,doc


def test_five_word_tasks_and_reference_schema(reference):
    root,selection=reference
    prepared,doc=passage_annotations(root,selection)
    ready,exclusions=saa.annotations(prepared,doc)
    assert len(ready)==5 and len(exclusions)==5
    assert all(n==1 for n in exclusions.values())
    # Mock inference returns no target word evidence; absence is not
    # a negative pronunciation label. Independent labels remain unchanged.
    def observer(block):
        return {**observation(block),'asr':{'flags':['fixture-abstention'],'words':[]},'phones':None}
    cases,summary=saa.run(root,prepared,doc,fingerprint=PIN,labels=LABELS,blank=0,
                          observe_block=observer)
    assert cases['schema']==saa.qual.PASSAGE_CASES
    assert len(cases['cases'])==5
    assert set(c['family'] for c in cases['cases'])==set(saa.qual.PASSAGE_FAMILIES)
    assert all(c['reference']=='a' for c in cases['cases'])
    assert all(c['source_group_sha256']=='a'*64 for c in cases['cases'])
    assert summary['evaluation']['benchmark']==saa.qual.PASSAGE_BENCHMARK
    assert all(v=={'scheduled':2,'annotated':1,'excluded':1}
               for v in summary['task_counts'].values())
    assert not summary['evaluation']['qualification_passed']


def test_passage_rejects_overlapping_and_duplicate_tasks(reference):
    root,selection=reference
    prepared,doc=passage_annotations(root,selection)
    bad=copy.deepcopy(doc)
    bad['items'][1]['family']=bad['items'][0]['family']
    with pytest.raises(ValueError,match='duplicate annotation task'):
        saa.annotations(prepared,bad)
    bad=copy.deepcopy(doc)
    bad['items'][1]['start']=bad['items'][0]['start']
    bad['items'][1]['end']=bad['items'][0]['end']
    with pytest.raises(ValueError,match='Overlapping'):
        saa.annotations(prepared,bad)
    bad=copy.deepcopy(doc)
    bad['items'].pop()
    with pytest.raises(ValueError,match='every task'):
        saa.annotations(prepared,bad)
