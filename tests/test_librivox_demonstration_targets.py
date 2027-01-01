"""Offline exact demonstration target selection and metadata-only reuse hints."""
import hashlib
import json

import pytest

from gobshite import librivox_acquisition as lv
from gobshite import librivox_demonstration_acquisition as demo
from gobshite import librivox_demonstration_targets as targets
from gobshite import librivox_reader_discovery as discovery
from gobshite import librivox_narrator_attribution as attribution
from gobshite import librivox_narrator_exploration as exploration


def test_exact_targets_ranked_and_fixed_receipts_replayed(owned_tmp,monkeypatch):
    reader,item,name=demo.FILES[0]
    other,other_item,other_name=demo.FILES[3]
    def page(project,reader,item,name):
        return json.dumps({'books':[{'id':str(project),'language':'English',
            'url_librivox':lv.WORKS[item][0],'url_iarchive':'https://archive.org/details/'+item,
            'sections':[{'id':str(project*10),'language':'English',
                         'readers':[{'reader_id':reader}],'file_name':name},
                        {'id':str(project*10+1),'language':'English',
                         'readers':[{'reader_id':reader}],'file_name':'unrelated.mp3'}]}]}).encode()
    pages=[page(1,reader,item,name),page(2,other,other_item,other_name)]
    monkeypatch.setattr(discovery,'fetch',lambda offset,limit:pages[offset])
    scan=owned_tmp/'scan'
    discovery.scan(scan,offset=0,limit=1,pages=2)
    pin=lv.cv.file_sha(scan/'scan.json')
    novel=exploration.explore(scan,scan_sha256=pin)
    attributed=attribution.report(novel,gaps={'north-west':1})
    source=owned_tmp/'fixed'
    source.mkdir()
    snapshots={}
    for key in lv.WORKS:
        files=[]
        if key==item:
            raw=name.encode()
            files=[{'name':name,'source':'original','size':str(len(raw)),
                    'md5':hashlib.md5(raw,usedforsecurity=False).hexdigest(),
                    'sha1':hashlib.sha1(raw,usedforsecurity=False).hexdigest()}]
        snapshots[key]=json.dumps({'metadata':{'identifier':key},'files':files}).encode()
        lv.snapshot_path(source,key).write_bytes(snapshots[key])
    fixed=lv.discover(snapshots)
    (source/'discovery.json').write_text(json.dumps(fixed))
    receipt={'schema':lv.SCHEMA,'discovery_sha256':lv.cv.file_sha(source/'discovery.json'),
             'rows':[{**row,'actual_sha256':hashlib.sha256(name.encode()).hexdigest()}
                     for row in fixed['source_rows']],'training_eligible':False}
    (source/'acquisition.json').write_text(json.dumps(receipt))
    # No audio file exists: receipt metadata is not a live-byte verification.
    entries={'fixed':{'kind':'librivox-source','directory':source},
             'unprovisioned':{'kind':'librivox-source','directory':owned_tmp/'not-yet'}}
    from gobshite import licensed_acquisition as manager
    inventory=owned_tmp/'inventory.json'
    inventory.write_text(json.dumps({'schema':manager.SCHEMA,'training_eligible':False,
        'sources':[{'id':ident,**entry,'directory':str(entry['directory'])}
                   for ident,entry in entries.items()]}))
    inventory_pin=lv.cv.file_sha(inventory)
    options={'scan_sha256':pin,'attributed':attributed,'entries':entries,
             'inventory_sha256':inventory_pin}
    monkeypatch.setattr(discovery,'fetch',lambda *a:pytest.fail('Unexpected catalogue fetch'))
    monkeypatch.setattr(lv,'fetch_metadata',lambda *a,**kw:pytest.fail('Unexpected metadata fetch'))
    monkeypatch.setattr(lv,'fetch_original',lambda *a,**kw:pytest.fail('Unexpected audio transfer'))
    result=targets.report(scan,**options)
    assert result==targets.report(scan,**options)
    assert result['exact_matches']==result['unregistered_matches']==2
    assert result['unregistered_with_fixed_receipt']==1
    assert result['fixed_sources_without_receipt']==['unprovisioned']
    assert not result['audio_verified'] and not result['training_authorized']
    by_id={row['reader_id']:row for row in result['targets']}
    assert by_id[reader]['snapshot']=='catalogue-0000000.json'
    assert by_id[reader]['fixed_receipt_candidates'][0]['receipt_sha256']==lv.cv.file_sha(source/'acquisition.json')
    assert by_id[other]['fixed_receipt_candidates']==[]
    assert result['targets'][0]['reader_id']==other
    assert result['targets'][0]['regional_weight']>result['targets'][1]['regional_weight']
    # Build a full offline v4 plan using the retained archive snapshot only.
    from types import SimpleNamespace
    from gobshite import librivox_demonstration_proposals as proposals
    from gobshite import librivox_reader_acquisition as acquisition
    monkeypatch.setattr(proposals.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))
    output=owned_tmp/'demonstration-plans'
    opts={'count':10,'new_scan':True}
    built=proposals.reconcile(output,scan,result,entries,[],publish=True,**opts)
    assert built==proposals.reconcile(output,scan,result,entries,[],**opts)
    assert [r['status'] for r in built['decisions']]==['no-common-fixed-receipt','proposed']
    proposal=built['proposals'][0]
    assert proposal['fixed_source_id']=='fixed'
    assert proposal['fixed_receipt_sha256']==lv.cv.file_sha(source/'acquisition.json')
    plan=acquisition.read_plan(proposal['directory'])
    assert plan['schema']==acquisition.DEMONSTRATION_PLAN
    assert plan['source_rows'][0]['reader_id']==reader
    assert plan['audio_downloaded'] is False and plan['training_authorized'] is False
    assert not (output/proposal['id']/name).exists()
    assert proposals.expected(scan,result,entries,[plan],**opts)[0][-1]['status']=='duplicate-reader-original'
    assert proposals.expected(scan,result,entries,[],count=10,new_scan=False)[1]==[]
    saved=output/proposal['id']/acquisition.snapshot_name(item)
    original_snapshot=saved.read_bytes()
    saved.write_bytes(original_snapshot+b' ')
    with pytest.raises(ValueError):
        proposals.reconcile(output,scan,result,entries,[],**opts)
    saved.write_bytes(original_snapshot)
    from gobshite import licensed_acquisition_schedule as scheduler
    legacy=owned_tmp/'plans'
    batch=manager.plan_reader_pages(inventory,scan,legacy,inventory_sha256=inventory_pin,
                                   scan_sha256=pin,count=10,max_pages=1)
    assert batch['proposed_sources']==0
    state=owned_tmp/'workspace'/'.gobshite'
    state.mkdir(parents=True)
    registration=owned_tmp/'registration'
    proposal_pin=lv.cv.file_sha(output/'proposals.json')
    registration_options={'inventory_sha256':inventory_pin,'batch_sha256':batch['batch_sha256'],
                          'state':state,'acknowledge':True}
    with pytest.raises(ValueError,match='proposal digest differs'):
        manager.register_reader_plans(inventory,legacy,registration,**registration_options,
                                      demonstration_proposals_sha256='0'*64)
    report=manager.register_reader_plans(inventory,legacy,registration,**registration_options,
                                         demonstration_proposals_sha256=proposal_pin)
    assert report['registered_sources']==1 and report['schedule_activated'] is False
    cfg=scheduler.load(registration/'acquisition-schedule.json',state)
    assert cfg['sources']==[proposal['id']]
    entry=cfg['entries'][proposal['id']]
    assert entry['fixed_source_directory']==str(source)
    assert entry['fixed_receipt_sha256']==proposal['fixed_receipt_sha256']
    with pytest.raises(PermissionError):
        manager.acquire(entry)
    (source/name).write_bytes(name.encode())
    acquired=manager.acquire(entry,acknowledge=True)
    assert acquired['original_files']==1 and acquired['training_eligible'] is False
    assert scheduler.result_pin(entry,acquired)==acquired['receipt_sha256']
    assert (entry['directory']/name).read_bytes()==name.encode()
    # A registered exact demonstration is retained in the report but ranked last.
    from gobshite import licensed_acquisition as manager
    monkeypatch.setattr(manager,'reader_plan',lambda entry:{'source_rows':[by_id[other]]})
    entries['registered']={'kind':'librivox-reader-source'}
    updated=targets.report(scan,**options)
    assert updated['unregistered_matches']==1
    assert updated['targets'][-1]['reader_id']==other and updated['targets'][-1]['already_registered']
    (scan/'catalogue-0000000.json').write_bytes(pages[0]+b' ')
    with pytest.raises(ValueError):
        targets.report(scan,**options)
