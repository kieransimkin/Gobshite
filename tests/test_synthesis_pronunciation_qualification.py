"""Synthetic validation of checkpoint and annotation qualification contracts."""
import copy
import pytest

from gobshite import synthesis_pronunciation_qualification as qual
from gobshite import synthesis_qualification as q

PIN='a'*64
PCM='b'*64
WAV='c'*64
GROUP='d'*64
ANNOTATION='e'*64
R=24000
# Deliberately split diphthongs and length marks; no phonetic aliases.
LABELS=('<pad>','k','ʊ','t','ʌ','b','a','θ','ɑ','ː','d','e','ɪ','ɡ','o','ə','h','ɹ')


def test_vocabulary_audit_distinguishes_segmentation_from_unsupported():
    report=qual.audit(LABELS,0,PIN)
    assert report['probes']['foot-strut']['exact_pair_supported']
    assert not report['probes']['face']['exact_pair_supported']
    assert report['probes']['face']['segmented_pair_supported']
    assert report['probes']['face']['variants']['a']['example_tokenisations']==[['d','e','ː']]
    labels=tuple(p for p in LABELS if p!='ɹ')
    assert not qual.audit(labels,0,PIN)['probes']['non-prevocalic-r']['segmented_pair_supported']
    assert qual.paths(('ɹ',),('r','<pad>'),1)==[]


def test_unicode_equivalence_and_special_tokens():
    assert qual.surface(['a','\u0303'])==qual.surface(['ã'])
    assert qual.paths(('ã',),('<pad>','a','\u0303'),0)==[['a','\u0303']]
    assert qual.surface(['<unk>']) is None
    assert qual.surface(['a b']) is None
    assert len(qual.paths(('aaaaaaaa',),('<pad>','a','aa','aaa','aaaa'),0))<=qual.MAX_PATHS


def document(tokens=None, *, ref='b', word='day'):
    obs={'schema':'gobshite.synthesis-acoustic-evidence.v1','session':'fixture',
         'start':0,'end':3*R,'rate':R,'native_pcm_sha256':PCM,
         'analysis':{'wav_sha256':WAV},
         'asr':{'flags':[],'words':[{'start':R,'end':2*R,'text':word,'confidence':.95,
                                     'inside_core':True,'touches_block_edge':False}]},
         'diarization':{'intervals':[{'start':0,'end':3*R,'activity':'single-cluster-detected',
                                      'speakers':['local']}]},
         'phones':{'native_pcm_sha256':PCM,'session':'fixture','native_start':0,'native_end':3*R,
                   'native_rate':R,'analysis_wav_sha256':WAV,'provenance':{'model_fingerprint':PIN},
                   'words':[{'start':R,'end':2*R,'greedy_phones':tokens if tokens is not None else ['d','e','ɪ']}]}}
    case={'family':'face','reference':ref,'source_group_sha256':GROUP,'annotation_sha256':ANNOTATION,
          'start':R+100,'end':2*R-100,'observation':obs,'observation_sha256':q.digest(obs)}
    return {'schema':qual.CASES,'evidence_class':'synthetic','annotation_protocol_sha256':ANNOTATION,
            'model_fingerprint':PIN,'vocabulary_sha256':q.digest(list(LABELS)),'cases':[case]}


def refresh(doc):
    c=doc['cases'][0]
    c['observation_sha256']=q.digest(c['observation'])
    return doc


def test_annotated_receipt_comparison_preserves_unsupported_and_abstentions():
    report=qual.evaluate(document(),LABELS,0,PIN)
    result=report['families']['face']
    assert result['source_groups']==1
    assert result['methods']['exact']['counts']['b']['unsupported']==1
    assert result['methods']['segmented']['counts']['b']['b']==1
    assert result['methods']['segmented']['a_or_b_recall_including_abstentions']==1
    assert not report['qualification_passed']
    assert not report['independent_annotation_verified']
    assert not report['training_authorized']
    assert qual.evaluate(document([]),LABELS,0,PIN)['families']['face']['methods']['segmented']['counts']['b']['no-phone-evidence']==1
    assert qual.evaluate(document(word='date'),LABELS,0,PIN)['families']['face']['methods']['segmented']['counts']['b']['no-safe-word']==1


def test_other_and_ambiguous_reference_labels_are_separate():
    result=qual.evaluate(document(ref='other'),LABELS,0,PIN)['families']['face']['methods']['segmented']
    assert result['counts']['other']['b']==1
    assert result['positive_prediction_precision_on_nonambiguous_references']==0
    result=qual.evaluate(document(ref='ambiguous'),LABELS,0,PIN)['families']['face']['methods']['segmented']
    assert result['counts']['ambiguous']['b']==1
    assert result['positive_prediction_precision_on_nonambiguous_references'] is None


def test_receipt_integrity_and_model_binding():
    doc=document()
    doc['cases'][0]['observation']['phones']['provenance']['model_fingerprint']='f'*64
    with pytest.raises(ValueError,match='digest'):
        qual.evaluate(doc,LABELS,0,PIN)
    with pytest.raises(ValueError,match='bound'):
        qual.evaluate(refresh(doc),LABELS,0,PIN)
    doc=document()
    doc['cases'].append(copy.deepcopy(doc['cases'][0]))
    with pytest.raises(ValueError,match='Duplicate'):
        qual.evaluate(doc,LABELS,0,PIN)


def test_reject_low_confidence_and_nonoverlap():
    doc=document()
    doc['cases'][0]['observation']['asr']['words'][0]['confidence']=.7
    result=qual.evaluate(refresh(doc),LABELS,0,PIN)['families']['face']['methods']['segmented']
    assert result['counts']['b']['no-safe-word']==1
    doc=document()
    doc['cases'][0]['start']=0
    doc['cases'][0]['end']=R//2
    result=qual.evaluate(doc,LABELS,0,PIN)['families']['face']['methods']['segmented']
    assert result['counts']['b']['no-safe-word']==1


def test_passage_probe_schema_separates_alternative_words():
    old=qual.audit(LABELS,0,PIN)
    new=qual.audit(LABELS,0,PIN,benchmark=qual.PASSAGE_BENCHMARK)
    assert old['probes']['face']['word']=='day'
    assert new['probes']['saa-snake']['word']=='snake'
    assert new['probes']['goat']==old['probes']['goat']
    assert set(new['probes']) & set(old['probes'])=={'goat'}
    doc=document(tokens=['d','e','ɪ'])
    doc['schema']=qual.PASSAGE_CASES
    with pytest.raises(ValueError,match='Unknown contrast'):
        qual.evaluate(doc,LABELS,0,PIN)
    doc['cases'][0]['family']='saa-snake'
    # day is not the reference word snake; no successful prediction.
    result=qual.evaluate(doc,LABELS,0,PIN)['families']['saa-snake']['methods']['segmented']
    assert result['correct_a_or_b']==0
    assert result['cases']==1

    # Same alternative definition with vocabulary support and an actual
    # matching word: segmented prediction must succeed.
    labels=tuple(dict.fromkeys((*LABELS,'s','n','k')))
    doc=document(tokens=['s','n','e','ɪ','k'],word='snake')
    doc['schema']=qual.PASSAGE_CASES
    doc['vocabulary_sha256']=q.digest(list(labels))
    doc['cases'][0]['family']='saa-snake'
    report=qual.evaluate(doc,labels,0,PIN)
    assert report['families']['saa-snake']['methods']['segmented']['counts']['b']['b']==1
    assert report['families']['saa-snake']['methods']['exact']['counts']['b']['unsupported']==1
