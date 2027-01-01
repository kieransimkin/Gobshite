"""Cross-source exact duplicate screening with synthetic receipts."""
import pytest

from gobshite import pending_speech_inventory as inv


def row(kind,cohort,source,pcm,passed=True,frames=16000):
    return dict(kind=kind,cohort=cohort,source=source*64,pcm=pcm*64,
                frames=frames,passed=passed)


def test_duplicate_source_or_pcm_held_without_discarding_records():
    result=inv.aggregate([
        row('common-voice',1,'a','1'),
        row('librivox',2,'b','1'),
        row('slr83',3,'b','2',False),
        row('slr83',3,'c','3',frames=32000),
    ])
    total=result['totals']
    assert total['records']==4 and total['pending']==3
    assert total['duplicate_pending']==2 and total['distinct_pending']==1
    assert total['collision_records']==3 and total['held_acoustic']==1
    assert total['distinct_pending_seconds']==2
    assert result['duplicate_source_hashes']==result['duplicate_pcm_hashes']==1
    assert result['cohorts']==3 and not result['training_eligible']
    assert 'source' not in result['by_kind']['slr83']


def test_no_collision_counts_pending_and_held_separately():
    total=inv.aggregate([row('common-voice',1,'a','1'),
                         row('slr83',2,'b','2',False)])['totals']
    assert total['distinct_pending']==1 and total['held_acoustic']==1
    assert total['duplicate_pending']==0


@pytest.mark.parametrize('change',[{'training_eligible':True},{'accent_confirmed':True},
    {'review':'approved'},{'frames':True},{'pcm_sha256':'bad'}])
def test_invalid_normalized_receipt(change):
    receipt=dict(training_eligible=False,accent_confirmed=False,frames=16000,
        rate=16000,speech_gate_pass=True,review='pending',source_sha256='a'*64,
        pcm_sha256='b'*64)
    with pytest.raises(ValueError):
        inv.normalized({**receipt,**change},'common-voice',1)


def test_reject_wrong_plan():
    with pytest.raises(ValueError):
        inv.inventory(dict(schema=inv.PLAN,cohorts=[],training_eligible=False))


def test_inventory_dispatches_audits_and_binds_journals(tmp_path,monkeypatch):
    import hashlib
    import json

    receipt=dict(training_eligible=False,accent_confirmed=False,frames=16000,
        rate=16000,speech_gate_pass=True,review='pending',source_sha256='a'*64,
        pcm_sha256='b'*64)
    calls=[]
    items=[]
    for kind in inv.KINDS:
        directory=(tmp_path/kind).resolve()
        directory.mkdir()
        raw=(json.dumps(receipt)+'\n').encode()
        (directory/'results.jsonl').write_bytes(raw)
        item=dict(kind=kind,directory=str(directory),fingerprint='c'*64,
                  results_sha256=hashlib.sha256(raw).hexdigest())
        if kind in ('common-voice','vctk'):
            item['source_root']=str(tmp_path.resolve())
        elif kind=='slr83':
            item['combined_index']=str(tmp_path/'index.csv')
        items.append(item)

    def audited(directory):
        return dict(results_sha256=inv.file_sha(directory/'results.jsonl'),
            source_count=1,formal_qualification=False,training_eligible=False,rows=[receipt])

    def cv_audit(root,directory,*,fingerprint):
        calls.append(('common-voice',fingerprint))
        return audited(directory)

    def publisher_audit(directory,kind,*,fingerprint,combined_index):
        calls.append((kind,fingerprint))
        return audited(directory)

    from gobshite import vctk_speech_pending as vctk
    def vctk_audit(root,directory,*,fingerprint):
        calls.append(('vctk',fingerprint))
        return audited(directory)

    monkeypatch.setattr(vctk,'audit',vctk_audit)
    monkeypatch.setattr(inv.cv,'audit',cv_audit)
    monkeypatch.setattr(inv.publisher,'audit',publisher_audit)
    plan=dict(schema=inv.PLAN,cohorts=items,training_eligible=False)
    result=inv.inventory(plan)
    assert calls==[(kind,'c'*64) for kind in inv.KINDS]
    assert result['totals']['duplicate_pending']==len(inv.KINDS)
    assert result['totals']['distinct_pending']==0
    assert result['plan_sha256']==inv.cv.row_hash(plan)
    assert str(tmp_path) not in json.dumps(result)
    with pytest.raises(ValueError,match='Duplicate cohort directory'):
        inv.inventory({**plan,'cohorts':[items[0],items[0]]})
    (tmp_path/'common-voice'/'results.jsonl').write_text('{}')
    with pytest.raises(ValueError,match='Pinned results journal differs'):
        inv.inventory(plan)
