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
