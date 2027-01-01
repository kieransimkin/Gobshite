"""Automatic audit cadence and cancellation with an injected local audit."""
import json
from gobshite import youtube_efficiency_feedback as feedback
from gobshite import youtube_efficiency_policy as policy


def test_bound_cache_and_retry(tmp_path,monkeypatch):
    state=tmp_path/'workspace'/'.gobshite'
    state.mkdir(parents=True)
    inventory=tmp_path/'youtube.json'
    doc={'schema':'gobshite.youtube-collection.v1','videos':[]}
    inventory.write_text(json.dumps(doc),encoding='utf-8')
    monkeypatch.setenv('GOBSHITE_YOUTUBE_COLLECTION',str(inventory))
    research={'registry':tmp_path/'research.sqlite','qualification_sha256':'b'*64}
    pin='a'*64
    calls=[]
    def audit(*args,**kwargs):
        calls.append(args)
        assert not kwargs['cancelled']()
        return {'schema':policy.AUDIT,'complete':True,'training_authorized':False,
                'cohort':'current-inventory-committed-receipts','channels':{}}
    def refresh(old,now,fn=audit):
        return feedback.refresh(state,pin,research,old,now,lambda:False,audit=fn)
    initial=refresh(None,100000.)
    assert initial['status']=='ready' and len(calls)==1
    assert refresh(initial,100001.)==initial and len(calls)==1
    assert refresh(initial,100000.+policy.INTERVAL)['as_of_epoch']==100000.+policy.INTERVAL
    doc['videos']=['changed']
    inventory.write_text(json.dumps(doc),encoding='utf-8')
    changed=refresh(initial,100001.)
    assert changed['inventory_sha256']!=initial['inventory_sha256'] and len(calls)==3
    def fail(*args,**kwargs):
        raise OSError('fixture')
    failed=refresh(changed,100001.+policy.INTERVAL,fail)
    assert failed['status']=='unavailable' and 'audit' not in failed
    assert refresh(failed,100002.+policy.INTERVAL)==failed
    assert feedback.refresh(state,pin,research,None,100000.,lambda:True,audit=audit) is None
    monkeypatch.delenv('GOBSHITE_YOUTUBE_COLLECTION')
    assert refresh(initial,100001.) is None
