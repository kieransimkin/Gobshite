"""Synthetic alignment timings, not acoustic or accent qualification."""
import copy
import pytest

from gobshite import synthesis_word_timing as timing

R=24000


def fixture(durations=(.3,)*5,gap=.1,offset=.25):
    cursor=round(offset*R)
    words=[]
    for seconds in durations:
        end=cursor+round(seconds*R)
        words.append(dict(start=cursor,end=end,inside_core=True,
                          touches_block_edge=False,confidence=.95,text='private'))
        cursor=end+round(gap*R)
    end=max(3*R,words[-1]['end'])
    return dict(rate=R,start=0,end=end,asr=dict(flags=[],words=words),
        diarization=dict(intervals=[dict(start=0,end=end,activity='single-cluster-detected',
                                        speakers=['anonymous'])]))


def test_aligned_span_excludes_leading_and_trailing_padding():
    d=timing.describe(fixture())
    assert d['span_frames']==45600 and d['word_frames']==36000
    assert d['words']==5 and d['word_duration_variation']==0
    assert timing.bins(d)=={'aligned-word-rate':'medium','inter-word-gap-share':'medium',
                            'word-duration-variation':'low'}
    assert timing.describe(fixture(offset=.5))==d
    assert 'private' not in repr(d) and 'anonymous' not in repr(d)


def test_variable_word_durations():
    d=timing.describe(fixture((.1,.5,.1,.5,.1),gap=.3))
    assert d['word_duration_variation']==pytest.approx(133.3333)
    assert timing.bins(d)['word-duration-variation']=='high'
    assert timing.bins(d)['inter-word-gap-share']=='high'


@pytest.mark.parametrize('change',['few','overlap','flag','edge','confidence','gap','second-cluster','quiet-word'])
def test_unsafe_or_insufficient_evidence_remains_unknown(change):
    obs=fixture()
    words=obs['asr']['words']
    rows=obs['diarization']['intervals']
    if change=='few': words.pop()
    elif change=='overlap': words[1]['start']=words[0]['end']-1
    elif change=='flag': obs['asr']['flags']=['repetition']
    elif change=='edge': words[0]['touches_block_edge']=True
    elif change=='confidence': words[0]['confidence']=.7
    elif change=='gap': rows[0]['start']=1
    elif change=='second-cluster':
        rows[0]['end']=R
        rows.append(dict(start=R,end=obs['end'],activity='single-cluster-detected',speakers=['other']))
    else:
        rows[0]['end']=words[0]['end']
        rows[0]['activity']='no-activity-detected'
        rows[0]['speakers']=[]
        rows.append(dict(start=rows[0]['end'],end=obs['end'],activity='single-cluster-detected',speakers=['anonymous']))
    assert timing.describe(obs) is None


def test_no_activity_between_words_is_allowed_not_assumed_silence():
    obs=fixture()
    a=obs['asr']['words'][0]['end']; b=obs['asr']['words'][1]['start']
    obs['diarization']['intervals']=[dict(start=0,end=a,activity='single-cluster-detected',speakers=['anonymous']),
        dict(start=a,end=b,activity='no-activity-detected',speakers=[]),
        dict(start=b,end=obs['end'],activity='single-cluster-detected',speakers=['anonymous'])]
    assert timing.describe(obs)==timing.describe(fixture())


def test_bins_validate_counts_and_native_clock():
    d=timing.describe(fixture())
    for change in ({'word_frames':d['span_frames']+1},{'words':True},
                   {'word_duration_variation':float('nan')},{'sample_rate':1},
                   {'evidence':'unsupported'}):
        assert timing.bins({**d,**change})=={}
    assert timing.bins(None)=={}


def test_diminishing_region_local_priority():
    d=timing.describe(fixture())
    a={'region':'north','word_timing':d}
    b={'region':'north','word_timing':timing.describe(fixture((.1,.5,.1,.5,.1),gap=.3))}
    p=timing.Priorities()
    assert p.evaluate(a)[0]==1.
    p.select(a)
    assert p.evaluate(a)[0]==.5
    assert p.evaluate(b)[0]>p.evaluate(a)[0]
    assert p.evaluate({**a,'region':'south'})[0]==1.
    assert p.evaluate({'region':'north'})==(0.,[])
