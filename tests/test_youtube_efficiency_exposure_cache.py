"""Synthetic files only; incremental hash accounting and invalidation."""
import hashlib
import os

import pytest

from gobshite import youtube_efficiency_exposure_cache as hashes


def block(root,index,data):
    directory=root/'abcdefghijk'/f'analysis-{index:06d}'
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/f'block-{index*480000}.json'
    path.write_bytes(data)
    return path,hashlib.sha256(data).hexdigest()


def test_budget_resume_and_cache_hits(tmp_path):
    a,pin_a=block(tmp_path,0,b'1234')
    b,pin_b=block(tmp_path,1,b'5678')
    first=hashes.Cache(tmp_path,hashes.empty(),budget=4,now=100.)
    assert first.verify(a,pin_a)
    with pytest.raises(hashes.BudgetExhausted):
        first.verify(b,pin_b)
    second=hashes.Cache(tmp_path,first.report(),budget=4,now=101.)
    assert second.verify(a,pin_a) and second.verify(b,pin_b)
    assert (second.used,second.hits,second.checked)==(4,1,1)
    third=hashes.Cache(tmp_path,second.report(),budget=0,now=102.)
    assert third.verify(a,pin_a) and third.verify(b,pin_b)
    assert (third.used,third.hits,third.checked)==(0,2,0)


def test_same_size_replacement_and_changed_pin(tmp_path):
    path,pin=block(tmp_path,0,b'1234')
    first=hashes.Cache(tmp_path,hashes.empty(),budget=4,now=100.)
    assert first.verify(path,pin)
    replacement=path.with_suffix('.tmp')
    replacement.write_bytes(b'4321')
    old=path.stat()
    os.utime(replacement,ns=(old.st_atime_ns,old.st_mtime_ns))
    os.replace(replacement,path)
    second=hashes.Cache(tmp_path,first.report(),budget=4,now=101.)
    assert not second.verify(path,pin)
    assert not second.entries
    assert second.used==4
    third=hashes.Cache(tmp_path,first.report(),budget=4,now=102.)
    assert third.verify(path,hashlib.sha256(b'4321').hexdigest())
    assert third.hits==0


def test_expiry_future_timestamp_and_prune(tmp_path):
    path,pin=block(tmp_path,0,b'1234')
    first=hashes.Cache(tmp_path,hashes.empty(),budget=4,now=100.)
    assert first.verify(path,pin)
    for now in (99.,100.+hashes.MAX_AGE):
        other=hashes.Cache(tmp_path,first.report(),budget=4,now=now)
        assert other.verify(path,pin) and other.checked==1
    first.prune(['zzzzzzzzzzz'])
    assert not first.entries


def test_changed_asset_during_hash_not_cached(tmp_path):
    path,pin=block(tmp_path,0,b'1234')
    def change(path):
        path.write_bytes(b'longer')
        return pin
    cache=hashes.Cache(tmp_path,hashes.empty(),budget=4,now=100.,hash_file=change)
    with pytest.raises(ValueError,match='changed during hashing'):
        cache.verify(path,pin)
    assert not cache.entries


def test_invalid_cache_shape(tmp_path):
    old=hashes.empty()
    old['entries']['../wrong']={}
    with pytest.raises(ValueError,match='Invalid cached'):
        hashes.Cache(tmp_path,old,budget=4)
