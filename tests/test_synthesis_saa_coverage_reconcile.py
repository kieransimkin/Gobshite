"""Synthetic acquisition-to-annotation coverage reconciliation."""
import copy
import json

import pytest

from gobshite import synthesis_saa_coverage_reconcile as r
from gobshite import synthesis_saa_coverage_plan as planner
from gobshite import synthesis_saa_osf as osf
from gobshite import synthesis_saa_batch as batch
from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_qualification as q
from test_synthesis_saa_batch import fixture_wav
from test_synthesis_saa_coverage_plan import fixture, select


def inputs(tmp_path, *, fail_all=False, reject_second=False):
    catalogues, reviewed, plan = fixture()
    projection, choice = select(catalogues, reviewed, plan)
    by_id = {row['audio_id']: row['id'] for row in reviewed['items']}
    raw = {row['audio_id']: row['id'].encode() for row in reviewed['items']}
    resolved = {'schema':osf.SCHEMA, 'rights_acknowledgement':plan['rights_acknowledgement'],
                'items':[]}
    for row in choice['items']:
        ident = row['audio_id']
        resolved['items'].append(dict(id=row['id'],source_group_sha256=row['source_group_sha256'],
            audio=dict(format='flac',project='e2j5y',file_id=ident,version=1,
                       size=len(raw[ident]),sha256=saa.digest(raw[ident])),transcription=None))
    def fetch(spec,path):
        if fail_all or by_id[spec['file_id']]=='candidate-3':
            raise osf.Rejected('network-error')
        path.write_bytes(raw[spec['file_id']])
        return {**spec,'url':osf.url(spec)}
    def decode(source,destination,tools):
        value = int(source.read_bytes().decode().split('-')[-1])
        if reject_second and value==2:
            raise batch.Ineligible('unsupported-native-rate')
        fixture_wav(destination,value=value+1)
        return saa.wav(destination.parent,destination.name)[0], {'policy':'synthetic'}
    def prepare(root,doc,destination,*,limit):
        return batch.build(root,doc,destination,limit=limit,tools={},decoder=decode)
    directory = tmp_path/'acquisition'
    report = osf.acquire(resolved,directory,fetch=fetch,prepare=prepare)
    return catalogues,reviewed,plan,resolved,directory,q.digest(report)


def reconcile(inputs, refs=()):
    catalogues,reviewed,plan,resolved,directory,pin=inputs
    return r.reconcile(catalogues,reviewed,plan,resolved,directory,list(refs),
                       plan_pin=q.digest(plan),resolved_pin=q.digest(resolved),
                       acquisition_pin=pin,evidence_class='synthetic')


def reference(inputs):
    directory=inputs[4]
    prepared=json.loads((directory/'reference-bundle/prepared.json').read_text())
    doc=saa.template(prepared,'a'*64,evidence_class='synthetic')
    for item in doc['items']:
        keep={k:item[k] for k in ('id','family','wav_sha256')}
        item.clear()
        item.update(keep,annotation_sha256='b'*64)
        if item['id']=='candidate-0' and item['family']=='goat':
            item.update(status='annotated',reference='a',start=24000,end=36000)
        elif item['id']=='candidate-2' and item['family']=='saa-ask':
            item.update(status='annotated',reference='ambiguous',start=24000,end=36000)
        else:
            item.update(status='excluded',reason='word-absent')
    return prepared,doc,q.digest(doc)


def test_reconcile_actual_coverage_without_crediting_ambiguous_labels(tmp_path):
    args=inputs(tmp_path)
    result=reconcile(args,[reference(args)])
    assert (result['planned_count'],result['acquired_count'],result['prepared_count'])==(3,2,2)
    assert result['reference_complete_count']==2
    assert result['usable_contrast_group_count']==1
    assert result['pronunciation_coverage']['goat']['realised_additions']==1
    ask=result['pronunciation_coverage']['saa-ask']
    assert (ask['planned_additions'],ask['realised_additions'],ask['remaining_deficit'])==(2,0,2)
    assert result['regional_coverage']['south']['realised_additions']==0
    assert result['proposed_next_baselines']['regional_targets']['north']['have']==3
    assert result['credited_source_group_sha256s']==['a'*64]
    assert result['retained_source_group_sha256s']==['a'*64,'b'*64]
    assert not result['training_authorized'] and not result['regional_labels_verified']


def test_no_reference_and_failed_preparation_are_not_credited(tmp_path):
    args=inputs(tmp_path,reject_second=True)
    result=reconcile(args)
    assert result['prepared_count']==1 and result['usable_contrast_group_count']==0
    assert result['reference_complete_count']==0
    outcomes={row['id']:row for row in result['private_outcomes']}
    assert outcomes['candidate-2']['preparation_status']=='unsupported-native-rate'
    assert outcomes['candidate-3']['acquisition_status']=='network-error'
    assert result['pronunciation_coverage']['goat']['remaining_deficit']==1


def test_all_downloads_failed(tmp_path):
    args=inputs(tmp_path,fail_all=True)
    result=reconcile(args)
    assert result['acquired_count']==result['prepared_count']==0
    assert result['reference_complete_count']==0
    assert not result['credited_source_group_sha256s']


def test_tampered_download_or_annotation_is_rejected(tmp_path):
    args=inputs(tmp_path)
    prepared,doc,pin=reference(args)
    doc['items'][0]['annotation_sha256']='c'*64
    with pytest.raises(ValueError,match='frozen evidence'):
        reconcile(args,[(prepared,doc,pin)])
    with pytest.raises(ValueError,match='overlapping'):
        ref=reference(args)
        reconcile(args,[ref,ref])
    path=args[4]/'downloads/candidate-0/original.flac'
    path.write_bytes(b'x'*len(path.read_bytes()))
    with pytest.raises(ValueError,match='publisher pin'):
        reconcile(args)


def test_disjoint_annotation_subsets(tmp_path):
    args=inputs(tmp_path)
    prepared,doc,_=reference(args)
    refs=[]
    for item in prepared['items']:
        subset=copy.deepcopy(prepared)
        subset['items']=[item]
        annotation=copy.deepcopy(doc)
        annotation['prepared_sha256']=q.digest(subset)
        annotation['items']=[row for row in doc['items'] if row['id']==item['id']]
        refs.append((subset,annotation,q.digest(annotation)))
    assert reconcile(args,refs)['reference_complete_count']==2
    assert reconcile(args,refs[:1])['reference_complete_count']==1
