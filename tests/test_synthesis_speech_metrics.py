"""Synthetic reviewed evidence; never actual speech or participant data."""
import copy
import json

import pytest

from gobshite import synthesis_speech_metrics as speech
from gobshite import panel_corpus_overview as panel
from test_panel_corpus_overview import registry,bind,add,item


def entry(rate=24000):
    a,b=rate,5*rate
    def interval(start,end,score):
        return dict(start=start,end=end,speech_quality=score,clean_background=.9,
                    overlap=0.,music=.01,clipped=.0001,bandwidth_hz=8000,aligned=True)
    return dict(record=dict(source=dict(rate=rate),candidate=dict(start=a,end=b,text='hello there friend'),
        reviewed_candidate_evidence=dict(words=[
            dict(start=a,end=2*rate,text='hello',phones=['h','ə','l','ə']),
            dict(start=2*rate,end=3*rate,text='there',phones=[]),
            dict(start=3*rate,end=b,text='friend',phones=['f','ɹ'])],
            quality_intervals=[interval(0,2*rate,.7),interval(2*rate,6*rate,.95)]),
        observations={'phones':['model-only']}),review={'transcript':'hello there friend'})


def test_reviewed_counts_exclude_model_labels_and_unknown_words():
    m=speech.summarize(entry())
    assert m['phone_state']=='reviewed-sequences'
    assert m['phones']==dict(words=3,words_with_phones=2,tokens={'f':1,'h':1,'l':1,'ə':2,'ɹ':1})
    assert 'model-only' not in json.dumps(m)
    assert 'hello' not in json.dumps(m)


def test_quality_bins_clip_source_span_and_respect_edges():
    m=speech.summarize(entry())
    q=m['quality']
    assert q['frames']==96000 and q['rate']==24000
    assert q['bins']['speech_quality']==[0,24000,0,72000]
    assert q['bins']['bandwidth_hz']==[0,96000,0,0]
    assert q['bins']['music']==[0,96000,0,0]
    assert q['bins']['clipped']==[0,96000,0,0]


def test_changed_text_excludes_phone_counts_but_keeps_quality():
    e=entry()
    e['review']['transcript']='Hello there friend.'
    m=speech.summarize(e)
    assert m['phone_state']=='transcript-changed' and m['phones'] is None
    assert m['quality']['frames']==96000


@pytest.mark.parametrize('change',['gap','overlap','unaligned','nan','bandwidth'])
def test_invalid_quality_is_not_counted(change):
    e=entry()
    rows=e['record']['reviewed_candidate_evidence']['quality_intervals']
    if change=='gap':rows[1]['start']+=1
    elif change=='overlap':rows[1]['start']-=1
    elif change=='unaligned':rows[0]['aligned']=False
    elif change=='nan':rows[0]['music']=float('nan')
    else:rows[0]['bandwidth_hz']=13000
    assert speech.summarize(e)['quality'] is None


@pytest.mark.parametrize('change',['word-bound','wrong-text','symbol','too-many'])
def test_unavailable_phone_evidence_is_not_zero_coverage(change):
    e=entry()
    words=e['record']['reviewed_candidate_evidence']['words']
    if change=='word-bound':words[1]['start']-=1
    elif change=='wrong-text':words[0]['text']='other'
    elif change=='symbol':words[0]['phones']=['bad label']
    else:words[0]['phones']=['ə']*(speech.MAX_TOKENS+1)
    m=speech.summarize(e)
    assert m['phone_state']=='unavailable' and m['phones'] is None


def test_regional_aggregation_counts_clips_and_seconds_across_rates():
    out=speech.Metrics()
    out.add(speech.summarize(entry()),4)
    out.add(speech.summarize(entry(48000)),4)
    changed=entry();changed['review']['transcript']='corrected'
    out.add(speech.summarize(changed),4)
    out.add(None,4)
    r=out.report()
    assert r['clips']==4
    assert r['phone_states']=={'reviewed-sequences':2,'transcript-changed':1,'unavailable':0,'not-indexed':1}
    assert (r['words'],r['words_with_phones'],r['phone_tokens'],r['distinct_symbols'])==(6,4,12,5)
    assert r['symbols'][0]==dict(symbol='ə',tokens=4,clips=2)
    assert r['quality_clips']==3 and r['quality_seconds']==12
    assert r['quality_histograms']['speech_quality']['seconds']==[0.,3.,0.,9.]
    assert r['phone_boundaries_verified'] is r['training_authorized'] is False


def test_bounded_symbol_display_preserves_omission_counts():
    e=entry()
    e['record']['reviewed_candidate_evidence']['words'][0]['phones']=['p'+str(i) for i in range(200)]
    m=speech.Metrics();m.add(speech.summarize(e),4)
    r=m.report()
    assert len(r['symbols'])==128 and r['distinct_symbols']==202
    assert r['omitted_symbols']==r['omitted_tokens']==74
    assert sum(x['tokens'] for x in r['symbols'])+r['omitted_tokens']==r['phone_tokens']


@pytest.mark.parametrize('change',['phone-count','clock','bins','wrong-state'])
def test_invalid_cached_summary_fails_closed(change):
    m=speech.summarize(entry())
    if change=='phone-count':m['phones']['tokens']['h']=0
    elif change=='clock':m['quality']['rate']=48000
    elif change=='bins':m['quality']['bins']['music'][0]=1
    else:m['phone_state']='transcript-changed'
    with pytest.raises(ValueError):speech.Metrics().add(m,4)


def test_read_only_panel_projects_enriched_and_legacy_counted_entries(registry):
    bind(registry)
    add(registry,1,entry={**item(),'speech_metrics':speech.summarize(entry())})
    add(registry,2,entry=item())
    add(registry,3,entry={**item(),'speech_metrics':speech.summarize(entry())},expired=True)
    before=registry.read_bytes()
    c=panel.overview(registry)['coverage']
    assert registry.read_bytes()==before
    row,=c['reviewed_speech_metrics']
    assert row['region']=='north-west' and row['clips']==2
    assert row['phone_states']['not-indexed']==1
    assert row['phone_tokens']==6 and row['quality_seconds']==4
    assert c['categories']['stale']==1
    assert 'hello' not in json.dumps(c)
