"""Network-free diagnostics and local recovery integration."""
import json

import pytest

from gobshite import synthesis_saa_recovery as recovery
from gobshite import synthesis_saa_batch as batch
from gobshite import synthesis_saa_osf as osf
from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_qualification as q
from test_synthesis_saa_batch import fixture_wav


def acquisition(tmp_path):
    rows=[]
    for i in range(5):
        raw=bytes([i+1])*20
        rows.append({'id':f'candidate-{i}','source_group_sha256':str(i+1)*64,
                     'audio':{'format':'flac','project':'e2j5y','file_id':str(i+1)*24,
                              'version':1,'size':len(raw),'sha256':saa.digest(raw)},
                     'transcription':None})
    resolved={'schema':osf.SCHEMA,'rights_acknowledgement':'Synthetic private research only.',
              'items':rows}
    def fetch(spec,path):
        value=int(spec['file_id'][0])
        if value==4:
            raise osf.Rejected('network-error')
        if value==5:
            raise osf.Rejected('sha256-mismatch')
        path.write_bytes(bytes([value])*20)
        return {**spec,'url':osf.url(spec)}
    def decode(source,destination,tools):
        value=source.read_bytes()[0]
        if value==2:
            raise batch.Ineligible('decoder-timeout')
        if value==3:
            raise batch.Ineligible('unsupported-native-rate')
        fixture_wav(destination,value=value)
        return saa.wav(destination.parent,destination.name)[0],{'policy':'synthetic'}
    def prepare(root,doc,destination,*,limit):
        return batch.build(root,doc,destination,limit=limit,tools={},decoder=decode)
    directory=tmp_path/'acquisition'
    report=osf.acquire(resolved,directory,fetch=fetch,prepare=prepare)
    return directory,resolved,{'acquisition_pin':q.digest(report),'resolved_pin':q.digest(resolved)}


def test_diagnostics_distinguish_recovery_paths(tmp_path):
    directory,resolved,pins=acquisition(tmp_path)
    output=tmp_path/'diagnostics'
    report=recovery.build_diagnostics(directory,resolved,output,**pins)
    assert report['action_counts']=={'already-prepared':1,'reprocess-local':1,
        'outside-native-policy':1,'retry-pinned-download':1,'review-integrity':1}
    local=json.loads((output/'local-candidates.json').read_text())
    retry=json.loads((output/'retry-selection.json').read_text())
    assert [row['id'] for row in local['items']]==['candidate-1']
    assert retry['items']==[resolved['items'][3]]
    assert report['retry_selection_sha256']==q.digest(retry)
    assert report['requires_explicit_retry_authorization']
    assert not report['training_authorized']


@pytest.mark.parametrize('duplicate',[False,True])
def test_recover_local_and_detect_previous_pcm_overlap(tmp_path,duplicate):
    directory,resolved,pins=acquisition(tmp_path)
    report,_,_,_=recovery.diagnose(directory,resolved,**pins)
    def decode(source,destination,tools):
        fixture_wav(destination,value=1 if duplicate else 2)
        return saa.wav(destination.parent,destination.name)[0],{'policy':'synthetic'}
    def prepare(root,doc,destination,*,limit):
        assert root==directory/'downloads'
        assert [r['id'] for r in doc['items']]==['candidate-1']
        return batch.build(root,doc,destination,limit=limit,tools={},decoder=decode)
    output=tmp_path/'recovery'
    result=recovery.recover(directory,resolved,report,output,
                            diagnostics_pin=q.digest(report),prepare=prepare,**pins)
    assert result['prepared_count']==1
    assert result['nonoverlapping_candidate_count']==(0 if duplicate else 1)
    assert result['private_overlaps']==([{'id':'candidate-1','identities':['pcm_sha256']}]
                                        if duplicate else [])
    inventory=output/'annotation-prepared.json'
    assert inventory.exists() is (not duplicate)
    if not duplicate:
        doc=json.loads(inventory.read_text())
        assert result['annotation_prepared_sha256']==q.digest(doc)
        assert [r['id'] for r in doc['items']]==['candidate-1']
    else:
        assert result['annotation_prepared_sha256'] is None
    assert not result['ledger_credit_authorized']
    assert result['requires_reference_review']
    assert (directory/'downloads/candidate-1/original.flac').read_bytes()==bytes([2])*20


def test_changed_diagnostics_or_original_rejected(tmp_path):
    directory,resolved,pins=acquisition(tmp_path)
    report,_,_,_=recovery.diagnose(directory,resolved,**pins)
    report['local_candidate_count']=2
    with pytest.raises(ValueError,match='Diagnostics differ'):
        recovery.recover(directory,resolved,report,tmp_path/'recovery',
                         diagnostics_pin=q.digest(report),**pins)
    assert not (tmp_path/'recovery').exists()
    (directory/'downloads/candidate-1/original.flac').write_bytes(b'x'*20)
    with pytest.raises(ValueError,match='publisher pin'):
        recovery.diagnose(directory,resolved,**pins)


@pytest.mark.parametrize('a,p,expected',[
    ('http-error',None,'review-acquisition'),
    ('acquired','not-examined-batch-full','reprocess-local'),
    ('acquired','duplicate-original','review-duplicate'),
    ('acquired','native-format-changed','review-integrity'),
    ('acquired','unsupported-channels','outside-native-policy'),
    ('unknown',None,'review-acquisition'),
])
def test_conservative_classification(a,p,expected):
    assert recovery.classify(a,p)==expected


def test_reopening_rejects_contradictory_receipt_even_if_repinned(tmp_path):
    directory,resolved,pins=acquisition(tmp_path)
    path=directory/'report.json'
    report=json.loads(path.read_text())
    acquired=next(r for r in report['private_outcomes'] if r['status']=='acquired')
    acquired['files'][0]['sha256']='0'*64
    path.write_text(json.dumps(report))
    pins['acquisition_pin']=q.digest(report)
    with pytest.raises(ValueError,match='receipt-mismatch'):
        recovery.diagnose(directory,resolved,**pins)
    assert recovery.classify('receipt-mismatch',None)=='review-integrity'
    assert recovery.classify('acquired','transcription-changed')=='review-integrity'


def test_mixed_overlap_inventory_requires_only_eligible_annotations(tmp_path):
    """A deferred alternate PCM encoding must never create a review task."""
    import copy
    rows=[]
    for i in range(3):
        raw=bytes([i+1])*20
        rows.append({'id':f'candidate-{i}','source_group_sha256':str(i+1)*64,
                     'audio':{'format':'flac','project':'e2j5y','file_id':str(i+1)*24,
                              'version':1,'size':len(raw),'sha256':saa.digest(raw)},
                     'transcription':None})
    resolved={'schema':osf.SCHEMA,'rights_acknowledgement':'Synthetic private research only.',
              'items':rows}
    def fetch(spec,path):
        path.write_bytes(bytes([int(spec['file_id'][0])])*20)
        return {**spec,'url':osf.url(spec)}
    def decode(source,destination,tools):
        value=source.read_bytes()[0]
        fixture_wav(destination,value=1 if value<3 else 3)
        return saa.wav(destination.parent,destination.name)[0],{'policy':'synthetic'}
    def prepare(root,doc,destination,*,limit):
        return batch.build(root,doc,destination,limit=limit,tools={},decoder=decode)
    directory=tmp_path/'acquisition'
    report=osf.acquire(resolved,directory,limit=1,fetch=fetch,prepare=prepare)
    pins=dict(acquisition_pin=q.digest(report),resolved_pin=q.digest(resolved))
    diagnostics,_,_,_=recovery.diagnose(directory,resolved,**pins)
    output=tmp_path/'recovery'
    result=recovery.recover(directory,resolved,diagnostics,output,
                            diagnostics_pin=q.digest(diagnostics),prepare=prepare,**pins)
    bundle=output/'reference-bundle'
    prepared=json.loads((bundle/'prepared.json').read_text())
    selection=json.loads((bundle/'selection.json').read_text())
    inventory=json.loads((output/'annotation-prepared.json').read_text())
    assert result['prepared_count']==2
    assert result['private_nonoverlapping_ids']==['candidate-2']
    assert result['private_overlaps']==[{'id':'candidate-1','identities':['pcm_sha256']}]
    assert result['annotation_prepared_sha256']==q.digest(inventory)
    assert inventory['items']==[prepared['items'][1]]
    assert inventory['selection_sha256']==q.digest({**selection,'items':[selection['items'][1]]})
    doc=saa.template(inventory,'a'*64,evidence_class='synthetic')
    assert len(doc['items'])==5
    for item in doc['items']:
        base={k:item[k] for k in ('id','family','wav_sha256')}
        item.clear()
        item.update(base,annotation_sha256='b'*64,status='excluded',reason='word-absent')
    assert saa.annotations(inventory,doc)[0]==[]
    with pytest.raises(ValueError,match='frozen prepared'):
        saa.annotations(prepared,doc)
    doc['items'].pop()
    with pytest.raises(ValueError,match='Every prepared item'):
        saa.annotations(inventory,doc)
    for ids in ([],['candidate-2','candidate-2'],['unknown']):
        with pytest.raises(ValueError):
            recovery.annotation_inventory(bundle/'archive',selection,prepared,ids)
    changed=copy.deepcopy(prepared)
    changed['items'][1]['pcm_sha256']='0'*64
    with pytest.raises(ValueError,match='differs'):
        recovery.annotation_inventory(bundle/'archive',selection,changed,['candidate-2'])
