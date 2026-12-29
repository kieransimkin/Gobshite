"""Synthetic advisory diversity triage contracts."""
from types import SimpleNamespace

import pytest

from gobshite import synthesis_discovery_priority as priority
from gobshite import synthesis_analysis_queue as analysis
from test_synthesis_pending import configured, queue, sample
from test_synthesis_schedule import setup


def row(key,title=None):
    return (key,key,title)


def detector(reuse=(),unknown=()):
    calls=[]
    def compare(a,b):
        calls.append((a,b))
        pair=frozenset((a,b))
        return {'status':('suspected-reuse' if pair in reuse else
                          'inconclusive' if pair in unknown else 'no-match-detected')}
    return SimpleNamespace(compare=compare,calls=calls)


def test_novelty_and_programme_variety_with_expiry_anchor():
    api=detector(reuse={frozenset(('repeat','reference'))})
    candidates=[row('old','news'),row('repeat','documentary'),
                row('same-title','news'),row('new-title','interview')]
    assert priority.choose(candidates,[row('reference','news')],3,api=api)==[
        'old','new-title','same-title']
    assert len(api.calls)==len(set(api.calls))
    assert priority.choose(candidates,[],1,api=api)==['old']


def test_unknown_not_clear_and_reuse_not_deleted():
    api=detector(reuse={frozenset(('repeat','old'))},
                 unknown={frozenset(('unknown','old'))})
    candidates=[row('old'),row('repeat'),row('unknown'),row('clear')]
    assert priority.choose(candidates,[],4,api=api)==['old','clear','unknown','repeat']
    assert priority.choose(candidates,[],4,api=None)==['old','repeat','unknown','clear']


def test_programme_leads_are_not_verified_identity():
    evidence={'status':'recurrence-template-lead','broadcast_identity_verified':False,
              'programme':{'title':'  Morning   Talk '}}
    record={'capture':{'published_programme':evidence}}
    assert priority.programme(record)=='morning talk'
    for status in ('ambiguous','near-boundary','configured-title-conflict','snapshot-not-current'):
        assert priority.programme({'capture':{'published_programme':{**evidence,'status':status}}}) is None
    assert priority.programme({'capture':{'published_programme':{
        **evidence,'broadcast_identity_verified':True}}}) is None
    assert priority.programme({'capture':{'programme':'Unverified'}}) is None


def test_detector_failure_is_unknown():
    def fail(*a):
        raise RuntimeError('synthetic detector failure')
    assert priority.choose([row('a'),row('b'),row('c')],[],2,
                           api=SimpleNamespace(compare=fail))==['a','b']


def test_live_queue_priority_and_byte_budget(configured,monkeypatch):
    from gobshite import synthesis_qualification as q
    from gobshite.synthesis_audio import Block
    cfg,_,_=configured
    cfg['retention']={**cfg['retention'],'max_clips':6,'max_bytes':8*1024**2}
    spool=queue(cfg)
    for i,title in enumerate(('Talk','Talk','Interview'),1):
        b,r,c,o=sample(cfg,session=str(i))
        b=Block(b.session,b.rate,b.channels,b.start,b.core_start,b.core_end,
                i.to_bytes(2,'little')*b.frames)
        r['source']=q.source(b)
        r['published_programme']={'status':'scheduled-lead',
            'broadcast_identity_verified':False,'programme':{'title':title}}
        c['origin']['capture_receipt_sha256']=q.digest(r)
        o['native_pcm_sha256']=b.pcm_sha256
        assert spool.stage(b,r,c,o,cfg)==1
    original=spool.pending()
    assert len(original)==3
    # Force order by expiry, independently of clock resolution.
    with spool.tx() as db:
        ids=[r[0] for r in db.execute("SELECT id FROM clips ORDER BY json_extract(body,'$.source.session')")]
        first=db.execute('SELECT min(expires) FROM clips').fetchone()[0]
        for i,key in enumerate(ids):
            db.execute('UPDATE clips SET expires=? WHERE id=?',(first+i*.001,key))
    def unavailable():
        raise ImportError('offline fixture')
    assert priority.prioritise(spool,'e'*64,2,api_factory=unavailable)==[ids[0],ids[2]]
    monkeypatch.setattr(priority,'MAX_BYTES',0)
    assert priority.prioritise(spool,'e'*64,2,api_factory=unavailable)==ids[:2]
    assert set(spool.pending())==set(original)


def test_worker_uses_default_priority(configured,monkeypatch):
    cfg,_,_=configured
    spool=queue(cfg)
    cfg['analysis']={'batch_limit':2}
    seen=[]
    monkeypatch.setattr(analysis,'missing',lambda *a:['old','other'])
    def select(queue,pin,limit):
        seen.append(('priority',limit))
        return ['old','novel']
    monkeypatch.setattr(priority,'prioritise',select)
    monkeypatch.setattr(analysis,'store',lambda queue,key,*a:seen.append(key) or True)
    assert analysis.run(spool,cfg,object(),factory=lambda *a:{},
                        analyser=lambda *a,**k:{},verify=lambda *a:None)==2
    assert seen==[('priority',2),'old','novel']
