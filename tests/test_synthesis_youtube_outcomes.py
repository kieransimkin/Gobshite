"""Synthetic approved publisher outcomes: no live recordings or review data."""
from gobshite import synthesis_youtube_outcomes as outcomes


CHANNEL='UC'+'a'*22
VIDEO='abcdefghijk'
PIN='b'*64


def record():
    return {'context':{'origin':{'source_id':'youtube-'+VIDEO,
        'source_kind':'interview','publisher':CHANNEL,
        'reference':'https://youtu.be/'+VIDEO,'capture_receipt_sha256':PIN},
        'claims':[{'field':'video-metadata','status':'publisher-reported',
            'interval':None,'evidence':{'sha256':PIN},
            'value':{'id':VIDEO,'channel_id':CHANNEL}}]}}


def test_exact_publisher_provenance():
    assert outcomes.publisher(record())==CHANNEL
    for field,value in [('source_id','youtube-other'),('publisher','UC'+'c'*22),
                        ('reference','https://example.org/'),('source_kind','radio')]:
        r=record()
        r['context']['origin'][field]=value
        assert outcomes.publisher(r) is None
    for field,value in [('status','model-hypothesis'),('interval',[1,2]),
                        ('evidence',{'sha256':'c'*64})]:
        r=record()
        r['context']['claims'][0][field]=value
        assert outcomes.publisher(r) is None


def test_only_aggregate_and_unknown_enrichment():
    a=outcomes.Outcomes()
    a.add({'region':'north','seconds':5.,'youtube_publisher':None})
    a.add({'region':'north','seconds':12.,'youtube_publisher':CHANNEL})
    a.add({'region':'south','seconds':8.,'youtube_publisher':CHANNEL})
    assert a.report()['complete']
    row=a.report()['channels'][CHANNEL]['north']
    assert row=={'approved_clips':1,'approved_seconds':12.,
                 'quality_seconds':0.,'speech_quality_ge_08_seconds':0.}
    a.add({'region':'north','seconds':3.})
    assert not a.report()['complete']
    assert a.report()['unenriched_approved_rows']==1


def test_bounded_channel_limit(monkeypatch):
    monkeypatch.setattr(outcomes,'MAX_CHANNELS',1)
    a=outcomes.Outcomes()
    for channel in (CHANNEL,'UC'+'z'*22):
        a.add({'region':'north','seconds':10.,'youtube_publisher':channel})
    assert a.report()['channel_limit_exceeded']
    assert not a.report()['complete']
    assert a.report()['channels']=={}


def test_scoped_quality_seconds_keep_missing_denominator_separate():
    from gobshite import synthesis_speech_metrics as metrics
    frames=80000
    bins={key:[frames,0,0,0] for key in metrics.BINS}
    bins['speech_quality']=[0,24000,32000,24000]
    summary={'schema':metrics.SCHEMA,'phone_state':'unavailable','phones':None,
             'quality':{'rate':8000,'frames':frames,'bins':bins}}
    a=outcomes.Outcomes()
    a.add({'region':'north','seconds':10.,'youtube_publisher':CHANNEL,'speech_metrics':summary})
    a.add({'region':'north','seconds':5.,'youtube_publisher':CHANNEL})
    assert a.report()['channels'][CHANNEL]['north']=={
        'approved_clips':2,'approved_seconds':15.,'quality_seconds':10.,
        'speech_quality_ge_08_seconds':7.}
