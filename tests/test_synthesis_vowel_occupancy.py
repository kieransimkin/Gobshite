"""Synthetic CTC emission occupancy, not vowel duration qualification."""
import pytest

from gobshite import synthesis_vowel_occupancy as vowel

R=24000


def cluster(rows,a,b):
    # Synthetic complete single-cluster track used by this helper test.
    return 'anonymous' if any(r['start']<=a<b<=r['end'] and
        r['activity']=='single-cluster-detected' for r in rows) else None


def fixture(vowel_ms=80):
    words=[]
    rows=[]
    for i in range(3):
        a=R*i+R//10
        b=a+R//2
        seq=['k','ʌ','t']
        v=a+R//10
        intervals=[dict(phone='k',start=a,end=a+R//20),
                   dict(phone='ʌ',start=v,end=v+R*vowel_ms//1000),
                   dict(phone='t',start=b-R//20,end=b)]
        words.append(dict(start=a,end=b,inside_core=True,touches_block_edge=False,
                          confidence=.95,text='private'))
        rows.append(dict(start=a,end=b,status='compared',greedy_phones=seq,
            best_hypothesis=seq,variants=[dict(phones=seq,status='compared',
                mean_path_log_probability=-.3,intervals=intervals)]))
    return dict(rate=R,start=0,end=3*R,asr=dict(flags=[],words=words),
        diarization=dict(intervals=[dict(start=0,end=3*R,activity='single-cluster-detected')]),
        phones=dict(schema='gobshite.synthesis-phones.v1',words=rows))


def test_occupancy_does_not_include_blank_gaps_or_text():
    d=vowel.describe(fixture(),cluster=cluster)
    assert d['words']==3
    assert d['median_occupancy_ms']==80
    assert d['median_word_share']==.16
    assert vowel.bins(d)=={'vowel-occupancy-ms':'medium','vowel-occupancy-share':'low'}
    assert 'private' not in repr(d) and 'ʌ' not in repr(d)


@pytest.mark.parametrize('change',['greedy','tie','unsupported','overlap','confidence','scope','multi-vowel','unsafe'])
def test_incomplete_or_ambiguous_rows_remain_unmeasured(change):
    obs=fixture()
    w=obs['phones']['words'][0]
    if change=='greedy': w['greedy_phones']=['k','ʊ','t']
    elif change=='tie': w['variants'].append(dict(phones=['k','ʊ','t'],status='compared',mean_path_log_probability=-.3))
    elif change=='unsupported': w['variants'].append(dict(phones=['k','ʊ','t'],status='unsupported'))
    elif change=='overlap': w['variants'][0]['intervals'][1]['start']=w['start']
    elif change=='confidence': obs['asr']['words'][0]['confidence']=.7
    elif change=='scope': w['start']+=1
    elif change=='multi-vowel':
        w['greedy_phones']=['ʌ','ʊ']; w['best_hypothesis']=w['greedy_phones']
    else: obs['diarization']['intervals'][0]['activity']='overlap-detected'
    assert vowel.describe(obs,cluster=cluster) is None


def test_bins_and_regional_priority():
    a={'region':'north','vowel_occupancy':vowel.describe(fixture(),cluster=cluster)}
    b={'region':'north','vowel_occupancy':vowel.describe(fixture(200),cluster=cluster)}
    p=vowel.Priorities()
    assert p.evaluate(a)[0]==1.
    p.select(a)
    assert p.evaluate(a)[0]==.5
    assert p.evaluate(b)[0]==1.
    assert p.evaluate({**a,'region':'south'})[0]==1.
    assert vowel.bins({**a['vowel_occupancy'],'median_word_share':1.1})=={}
    assert p.evaluate({'region':'north'})==(0.,[])


def test_unclassified_tokens_do_not_count_as_consonants():
    obs=fixture()
    row=obs['phones']['words'][0]
    row['greedy_phones'][0]='ɐ'
    row['variants'][0]['intervals'][0]['phone']='ɐ'
    assert vowel.describe(obs,cluster=cluster) is None


def test_histogram_requires_consistent_measured_denominator():
    h={'vowel-occupancy-ms':{'medium':3},'vowel-occupancy-share':{'low':3}}
    assert vowel.histogram(h,4)==3
    assert vowel.histogram(h,2) is None
    assert vowel.histogram({**h,'vowel-occupancy-share':{'low':2}},4) is None
    assert vowel.histogram({**h,'vowel-occupancy-ms':{'unknown':3}},4) is None
    assert vowel.histogram({**h,'vowel-occupancy-ms':{'medium':True}},4) is None
