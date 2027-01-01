"""Host-only acquisition manager contracts; no network or model work."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from gobshite import licensed_acquisition as manager


def inventory(root,items):
    path=root/'sources.json'
    path.write_text(json.dumps({'schema':manager.SCHEMA,'sources':items,
                                'training_eligible':False}))
    return path


def entry(root,kind='vctk',ident='primary'):
    return {'id':ident,'kind':kind,'directory':str(root/kind)}


def test_catalogue_distinguishes_actual_capabilities():
    rows={r['kind']:r for r in manager.catalogue()['sources']}
    assert rows['vctk']['acquisition']=='publisher-download'
    assert rows['common-voice']['acquisition']=='local-provisioning'
    assert rows['librivox']['intake']==rows['slr83']['intake']=='audit'


def test_inventory_rejects_unknown_duplicate_and_overlapping_entries(owned_tmp):
    one=entry(owned_tmp)
    for items in ([{**one,'kind':'unknown'}],
                  [one,{**one,'directory':str(owned_tmp/'other')}],
                  [one,{**one,'id':'other'}],
                  [{**one,'url':'https://example.com/'}],
                  [{**one,'directory':str(owned_tmp)}]):
        with pytest.raises(ValueError):
            manager.load(inventory(owned_tmp,items))


def test_missing_and_partial_status_are_offline_and_private(owned_tmp,monkeypatch):
    path=inventory(owned_tmp,[entry(owned_tmp),entry(owned_tmp,'common-voice','cv')])
    _,entries=manager.load(path)
    monkeypatch.setattr(manager.va,'acquire',lambda *a,**k:pytest.fail('Unexpected download'))
    first=manager.status(entries)
    assert [r['status'] for r in first['sources']]==['not-provisioned','not-provisioned']
    root=entries['primary']['directory']
    root.mkdir()
    (root/'README.txt.part').write_bytes(b'partial')
    second=manager.status(entries)
    assert second['sources'][0]['status']=='partial-acquisition'
    assert second['sources'][0]['partial_bytes']==7
    assert str(owned_tmp) not in json.dumps(second)
    (root/'corpus').mkdir()
    assert manager.status(entries)['sources'][0]['status']=='uncertain-extraction'


def test_acquisition_requires_explicit_authorization_and_supported_adapter(owned_tmp,monkeypatch):
    _,entries=manager.load(inventory(owned_tmp,[entry(owned_tmp),
                                    entry(owned_tmp,'common-voice','cv')]))
    calls=[]
    def acquire(root,*,acknowledge,progress):
        assert acknowledge is True
        calls.append(root)
        root.mkdir()
        (root/'acquisition.json').write_text('{}')
        return {'selected_members':3,'selected_bytes':20}
    monkeypatch.setattr(manager.va,'acquire',acquire)
    with pytest.raises(PermissionError):
        manager.acquire(entries['primary'])
    with pytest.raises(ValueError,match='local provisioning'):
        manager.acquire(entries['cv'],acknowledge=True)
    assert not calls
    assert manager.acquire(entries['primary'],acknowledge=True)['status']=='acquired'
    assert len(calls)==1


def test_receipt_status_does_not_hash_large_archive_but_verify_does(owned_tmp,monkeypatch):
    root=owned_tmp/'vctk';root.mkdir()
    corpus=root/'corpus';corpus.mkdir()
    assets={}
    specs={}
    for name in manager.va.FILES:
        data=name.encode()
        file=root/name
        file.write_bytes(data)
        md5=hashlib.md5(data,usedforsecurity=False).hexdigest()
        specs[name]=('fixture',md5,1024)
        assets[name]={'bytes':len(data),'md5':md5,'sha256':hashlib.sha256(data).hexdigest()}
        if name!='VCTK-Corpus-0.92.zip':
            (corpus/name).write_bytes(data)
    monkeypatch.setattr(manager.va,'FILES',specs)
    monkeypatch.setattr(manager.vctk,'metadata',lambda root:None)
    receipt={'schema':manager.va.SCHEMA,'release':'0.92','source_url':manager.vctk.DOI,
             'attribution':manager.vctk.ATTRIBUTION,
             'license_url':'https://creativecommons.org/licenses/by/4.0/','assets':assets,
             'selected_members':3,'selected_bytes':20,'training_eligible':False}
    (root/'acquisition.json').write_text(json.dumps(receipt))
    _,entries=manager.load(inventory(owned_tmp,[entry(owned_tmp)]))
    item=entries['primary']
    archive=root/'VCTK-Corpus-0.92.zip'
    archive.write_bytes(b'x'*archive.stat().st_size)
    assert manager.local_status(item)['status']=='receipt-present'
    with pytest.raises(ValueError,match='checksum'):
        manager.local_status(item,verify_bytes=True)
    archive.write_bytes(archive.name.encode())
    assert manager.local_status(item,verify_bytes=True)['status']=='publisher-assets-verified'
    (corpus/'README.txt').write_bytes(b'x'*len('README.txt'))
    assert manager.status(entries)['sources'][0]['status']=='invalid-local-evidence'


def test_cohort_verification_dispatches_existing_audit(owned_tmp,monkeypatch):
    root=owned_tmp/'librivox';root.mkdir()
    journal=root/'results.jsonl';journal.write_text('{}')
    row={**entry(owned_tmp,'librivox'),'fingerprint':'a'*64,
         'results_sha256':hashlib.sha256(journal.read_bytes()).hexdigest()}
    _,entries=manager.load(inventory(owned_tmp,[row]))
    calls=[]
    def audit(plan):
        calls.append(plan)
        assert plan['cohorts'][0]['kind']=='librivox'
        return {'totals':{'records':1}}
    monkeypatch.setattr(manager.pending,'inventory',audit)
    assert manager.status(entries)['sources'][0]['status']=='audit-required'
    assert not calls
    assert manager.local_status(entries['primary'],verify_bytes=True)['status']=='cohort-audited'
    assert len(calls)==1


def test_plan_dispatch_reuses_coordinated_cli_and_protects_inputs(owned_tmp,monkeypatch):
    root=owned_tmp/'common-voice';root.mkdir()
    path,entries=manager.load(inventory(owned_tmp,[entry(owned_tmp,'common-voice')]))
    calls=[]
    monkeypatch.setattr(manager.cv,'main',lambda args:calls.append(args))
    args=SimpleNamespace(output=owned_tmp/'plan.json',count=8,workspace=None)
    manager.dispatch_intake(entries['primary'],'plan',args,path,entries)
    assert calls==[['plan',str(root),str(args.output),'--count','8']]
    args.output=root/'plan.json'
    with pytest.raises(ValueError,match='outside inventory'):
        manager.dispatch_intake(entries['primary'],'plan',args,path,entries)


def test_prepare_dispatch_requires_acknowledgement_and_pins(owned_tmp,monkeypatch):
    root=owned_tmp/'common-voice';root.mkdir()
    path,entries=manager.load(inventory(owned_tmp,[entry(owned_tmp,'common-voice')]))
    manifest=owned_tmp/'plan.json';manifest.write_text('{}')
    config=owned_tmp/'speech.json';config.write_text('{}')
    calls=[]
    monkeypatch.setattr(manager.cv,'main',lambda args:calls.append(args))
    args=SimpleNamespace(output=owned_tmp/'cohort',manifest=manifest,speech_config=config,
                         model_fingerprint='a'*64,workspace=owned_tmp/'workspace',
                         acknowledge_source_terms=False)
    with pytest.raises(PermissionError):
        manager.dispatch_intake(entries['primary'],'prepare',args,path,entries)
    assert not calls
    args.acknowledge_source_terms=True
    manager.dispatch_intake(entries['primary'],'prepare',args,path,entries)
    assert calls[0]==['prepare',str(root),str(manifest),str(args.output),
                     '--speech-config',str(config),'--model-fingerprint','a'*64,
                     '--acknowledge-source-terms','--workspace',str(args.workspace)]
