"""Synthetic recovery amendment integration; no real archive data."""
import copy
import json

import pytest

from gobshite import synthesis_saa_coverage_ledger as ledger
from gobshite import synthesis_saa_recovery_amendment as amend
from gobshite import synthesis_saa_recovery as recovery
from gobshite import synthesis_saa_batch as batch
from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_qualification as q
from test_synthesis_saa_batch import fixture_wav
from test_synthesis_saa_coverage_reconcile import inputs, reconcile
from test_synthesis_saa_coverage_ledger import genesis


@pytest.fixture
def recovered_round(tmp_path):
    args=inputs(tmp_path,reject_second=True)
    catalogues,reviewed,plan,resolved,directory,pin=args
    original_prepared=json.loads((directory/'reference-bundle/prepared.json').read_text())
    def annotate(prepared):
        doc=saa.template(prepared,'a'*64,evidence_class='synthetic')
        for item in doc['items']:
            keep={k:item[k] for k in ('id','family','wav_sha256')}
            item.clear()
            item.update(keep,annotation_sha256='b'*64)
            if item['family']=='saa-ask':
                item.update(status='annotated',reference='a',start=24000,end=36000)
            else:
                item.update(status='excluded',reason='word-absent')
        return doc
    original_doc=annotate(original_prepared)
    original=reconcile(args,[(original_prepared,original_doc,q.digest(original_doc))])
    g=genesis(plan)
    history=ledger.replay(g,[(original,q.digest(original))],genesis_pin=q.digest(g))
    # The fixture has a native-rate exclusion, which is deliberately not
    # recoverable. Use a separately generated original with a transient
    # failure for the end-to-end recovery path below.
    assert original['prepared_count']==1
    return history,original


def test_amendment_replay_promotes_existing_group_once(recovered_round):
    history,original=recovered_round
    old=next(r for r in original['acquired_identities'] if not r['retained'])
    row={k:old[k] for k in ledger.IDENTITIES}
    row.update(pcm_sha256='e'*64,credited_region='south',
               credited_families=['saa-ask'],usable_contrast=True)
    baseline=copy.deepcopy(history['baselines'])
    baseline['regional_targets']['south']['have']+=1
    baseline['pronunciation_targets']['saa-ask']['have']+=1
    amendment={'schema':ledger.AMENDMENT,'original_report_sha256':q.digest(original),
               'recovery_sha256':'1'*64,'annotations_sha256':'2'*64,
               'prepared_sha256':'3'*64,'evidence_class':'synthetic',
               'recovered_identities':[row],'proposed_next_baselines':baseline,
               'training_authorized':False}
    reports=[(original,q.digest(original)),(amendment,q.digest(amendment))]
    updated=ledger.replay(history['genesis'],reports,genesis_pin=history['genesis_sha256'])
    assert updated['baselines']==baseline
    assert updated['seen_identities']['source_group_sha256']==history['seen_identities']['source_group_sha256']
    assert 'e'*64 in updated['seen_identities']['pcm_sha256']
    assert ledger.validate_ledger(updated,q.digest(updated))==updated
    repeated={**amendment,'recovery_sha256':'4'*64}
    with pytest.raises(ValueError,match='already promoted'):
        ledger.replay(history['genesis'],reports+[(repeated,q.digest(repeated))],
                      genesis_pin=history['genesis_sha256'])
    changed=copy.deepcopy(amendment)
    changed['recovered_identities'][0]['pcm_sha256']=history['seen_identities']['pcm_sha256'][0]
    with pytest.raises(ValueError,match='pcm_sha256'):
        ledger.replay(history['genesis'],[reports[0],(changed,q.digest(changed))],
                      genesis_pin=history['genesis_sha256'])


def test_verified_local_recovery_amendment(tmp_path,monkeypatch):
    # Exercise actual acquisition and recovery without changing native policy:
    # inject a transient failure in the original synthetic decoder.
    from gobshite import synthesis_saa_osf as osf
    original_acquire=osf.acquire
    def acquire(doc,destination,*,fetch,prepare):
        def transient_prepare(root,manifest,out,*,limit):
            def decode(source,destination,tools):
                value=int(source.read_bytes().decode().split('-')[-1])
                if value==2:
                    raise batch.Ineligible('decoder-timeout')
                fixture_wav(destination,value=value+1)
                return saa.wav(destination.parent,destination.name)[0],{'policy':'synthetic'}
            return batch.build(root,manifest,out,limit=limit,tools={},decoder=decode)
        return original_acquire(doc,destination,fetch=fetch,prepare=transient_prepare)
    monkeypatch.setattr(osf,'acquire',acquire)
    args=inputs(tmp_path)
    catalogues,reviewed,plan,resolved,directory,pin=args
    prepared=json.loads((directory/'reference-bundle/prepared.json').read_text())
    def annotation(prepared, family):
        doc=saa.template(prepared,'a'*64,evidence_class='synthetic')
        for row in doc['items']:
            keep={k:row[k] for k in ('id','family','wav_sha256')}
            row.clear()
            row.update(keep,annotation_sha256='b'*64)
            if row['family']==family:
                row.update(status='annotated',reference='a',start=24000,end=36000)
            else:
                row.update(status='excluded',reason='word-absent')
        return doc
    doc=annotation(prepared,'goat')
    original=reconcile(args,[(prepared,doc,q.digest(doc))])
    g=genesis(plan)
    history=ledger.replay(g,[(original,q.digest(original))],genesis_pin=q.digest(g))
    pins=dict(acquisition_pin=pin,resolved_pin=q.digest(resolved))
    diagnostics,_,_,_=recovery.diagnose(directory,resolved,**pins)
    def prepare(root,manifest,out,*,limit):
        def decode(source,destination,tools):
            fixture_wav(destination,value=3)
            return saa.wav(destination.parent,destination.name)[0],{'policy':'synthetic'}
        return batch.build(root,manifest,out,limit=limit,tools={},decoder=decode)
    target=tmp_path/'recovery'
    receipt=recovery.recover(directory,resolved,diagnostics,target,
                             diagnostics_pin=q.digest(diagnostics),prepare=prepare,**pins)
    recovered=json.loads((target/'annotation-prepared.json').read_text())
    refs=annotation(recovered,'saa-ask')
    result,updated=amend.build(history,q.digest(original),directory,resolved,reviewed,plan,
                               target,refs,history_pin=q.digest(history),
                               recovery_pin=q.digest(receipt),annotations_pin=q.digest(refs))
    assert result['recovered_identities'][0]['credited_region']=='south'
    assert updated['baselines']['pronunciation_targets']['saa-ask']['have']==1
    assert updated['seen_identities']['source_group_sha256']==history['seen_identities']['source_group_sha256']
    with pytest.raises(ValueError,match='already promoted'):
        amend.build(updated,q.digest(original),directory,resolved,reviewed,plan,target,refs,
                    history_pin=q.digest(updated),recovery_pin=q.digest(receipt),
                    annotations_pin=q.digest(refs))
    (target/'reference-bundle/archive/candidate-2/original.flac').write_bytes(b'changed')
    with pytest.raises(ValueError):
        amend.build(history,q.digest(original),directory,resolved,reviewed,plan,target,refs,
                    history_pin=q.digest(history),recovery_pin=q.digest(receipt),
                    annotations_pin=q.digest(refs))


def test_mixed_recovery_amendment_excludes_overlap(tmp_path,monkeypatch):
    from gobshite import synthesis_saa_osf as osf
    original_acquire=osf.acquire
    def acquire(doc,destination,*,fetch,prepare):
        def complete_fetch(spec,path):
            # Keep the synthetic source bytes pinned by the original fixture.
            row=next(r for r in doc['items'] if r['audio']==spec)
            path.write_bytes(row['id'].encode())
            return {**spec,'url':osf.url(spec)}
        return original_acquire(doc,destination,limit=1,fetch=complete_fetch,prepare=prepare)
    monkeypatch.setattr(osf,'acquire',acquire)
    args=inputs(tmp_path)
    catalogues,reviewed,plan,resolved,directory,pin=args
    prepared=json.loads((directory/'reference-bundle/prepared.json').read_text())
    def annotation(inventory):
        doc=saa.template(inventory,'a'*64,evidence_class='synthetic')
        for item in doc['items']:
            base={k:item[k] for k in ('id','family','wav_sha256')}
            item.clear()
            item.update(base,annotation_sha256='b'*64)
            if item['family']=='goat':
                item.update(status='annotated',reference='a',start=24000,end=36000)
            else:
                item.update(status='excluded',reason='word-absent')
        return doc
    doc=annotation(prepared)
    original=reconcile(args,[(prepared,doc,q.digest(doc))])
    g=genesis(plan)
    history=ledger.replay(g,[(original,q.digest(original))],genesis_pin=q.digest(g))
    pins=dict(acquisition_pin=pin,resolved_pin=q.digest(resolved))
    diagnostics,_,_,_=recovery.diagnose(directory,resolved,**pins)
    def prepare(root,manifest,out,*,limit):
        def decode(source,destination,tools):
            value=int(source.read_bytes().decode().split('-')[-1])
            fixture_wav(destination,value=1 if value==2 else 4)
            return saa.wav(destination.parent,destination.name)[0],{'policy':'synthetic'}
        return batch.build(root,manifest,out,limit=limit,tools={},decoder=decode)
    target=tmp_path/'recovery'
    receipt=recovery.recover(directory,resolved,diagnostics,target,
                             diagnostics_pin=q.digest(diagnostics),prepare=prepare,**pins)
    assert receipt['private_nonoverlapping_ids']==['candidate-3']
    inventory=json.loads((target/'annotation-prepared.json').read_text())
    assert len(inventory['items'])==1
    full=json.loads((target/'reference-bundle/prepared.json').read_text())
    kwargs=dict(history_pin=q.digest(history),recovery_pin=q.digest(receipt))
    refs=annotation(full)
    with pytest.raises(ValueError,match='frozen prepared'):
        amend.build(history,q.digest(original),directory,resolved,reviewed,plan,target,refs,
                    annotations_pin=q.digest(refs),**kwargs)
    refs=annotation(inventory)
    result,updated=amend.build(history,q.digest(original),directory,resolved,reviewed,plan,
                               target,refs,annotations_pin=q.digest(refs),**kwargs)
    assert result['prepared_sha256']==q.digest(inventory)
    assert len(result['recovered_identities'])==1
    assert result['recovered_identities'][0]['source_group_sha256']=='c'*64
    assert updated['baselines']['pronunciation_targets']['goat']['have']==2
    assert updated['seen_identities']['source_group_sha256']==history['seen_identities']['source_group_sha256']
    (target/'annotation-prepared.json').write_text('{}')
    with pytest.raises(ValueError,match='Eligible annotation inventory differs'):
        amend.build(history,q.digest(original),directory,resolved,reviewed,plan,target,refs,
                    annotations_pin=q.digest(refs),**kwargs)
