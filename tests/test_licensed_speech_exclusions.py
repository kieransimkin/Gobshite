"""Offline tests of pinned, source-audited prior intake exclusions."""
import hashlib
import json

import pytest

from gobshite import licensed_speech_exclusions as ex


def fixture(root):
    cv=root/'cv';cv.mkdir()
    lv=root/'lv';lv.mkdir()
    source=root/'source';source.mkdir()
    plan={'schema':ex.inventory.PLAN,'training_eligible':False,'cohorts':[
        {'kind':'common-voice','directory':str(cv),'source_root':str(source),
         'fingerprint':'a'*64,'results_sha256':'b'*64},
        {'kind':'librivox','directory':str(lv),'fingerprint':'c'*64,'results_sha256':'d'*64}]}
    path=root/'prior.json'
    raw=json.dumps(plan).encode()
    path.write_bytes(raw)
    return {'path':str(path),'sha256':hashlib.sha256(raw).hexdigest()},plan


def test_prior_inventory_pin_and_writer_isolation(owned_tmp):
    binding,plan=fixture(owned_tmp)
    path,actual=ex.load(binding)
    assert actual==plan
    with pytest.raises(ValueError,match='Separate prior evidence'):
        ex.load(binding,writers=(owned_tmp/'cv',))
    path.write_text('{}')
    with pytest.raises(ValueError,match='bytes differ'):
        ex.load(binding)


def test_all_audited_sources_but_only_same_namespace_groups(owned_tmp,monkeypatch):
    binding,plan=fixture(owned_tmp)
    def audit(p,*,on_record):
        assert p==plan
        on_record(None,{'speaker_group_sha256':'3'*64},
                  {'kind':'common-voice','source':'1'*64,'pcm':'2'*64,'passed':False})
        on_record(None,{'speaker_group_sha256':'6'*64},
                  {'kind':'librivox','source':'4'*64,'pcm':'5'*64,'passed':True})
        return {'cohorts':2,'totals':{'records':2}}
    monkeypatch.setattr(ex.inventory,'inventory',audit)
    sources,groups,pcms,report=ex.exclusions(binding)
    assert sources=={'1'*64,'4'*64} and groups=={'3'*64}
    assert pcms=={'2'*64,'5'*64}
    assert report['records']==2 and report['training_eligible'] is False


def test_failed_audit_never_returns_partial_exclusions(owned_tmp,monkeypatch):
    binding,_=fixture(owned_tmp)
    def audit(p,*,on_record):
        on_record(None,{'speaker_group_sha256':'3'*64},
                  {'kind':'common-voice','source':'1'*64,'pcm':'2'*64})
        raise ValueError('second source audit failed')
    monkeypatch.setattr(ex.inventory,'inventory',audit)
    with pytest.raises(ValueError,match='second source audit failed'):
        ex.exclusions(binding)


def test_inventory_change_during_audit_is_rejected(owned_tmp,monkeypatch):
    from pathlib import Path
    binding,_=fixture(owned_tmp)
    def audit(p,*,on_record):
        Path(binding['path']).write_text('{}')
        return {'cohorts':2,'totals':{'records':0}}
    monkeypatch.setattr(ex.inventory,'inventory',audit)
    with pytest.raises(ValueError,match='changed during audit'):
        ex.exclusions(binding)
