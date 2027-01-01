"""Synthetic within-clip cue contrasts; no stress or acoustic qualification."""
from gobshite import synthesis_relative_vowel_cues as cues

R=24000


def fixture():
    words=[]
    frames=[]
    for i,(duration,pitch,level) in enumerate(((80,100,-30),(80,100,-30),(160,130,-24))):
        a=i*R
        b=a+duration*R//1000
        words.append(dict(start=a,end=b,token='ʌ',cluster='anonymous'))
        for position in range(a,b,R*16//1000):
            frames.append(dict(frame=position,f0_hz=pitch,loudness_db=level,confidence=.95))
    return dict(rate=R,start=0,end=3*R,pitch={'frames':frames}),words


def test_joint_cues_preserve_separate_flags_and_no_identity():
    obs,words=fixture()
    out=cues.describe(obs,words)
    assert out['cue_counts']==[2,0,0,0,0,0,0,1]
    assert out['words']==3 and out['comparable_groups']==1
    assert cues.valid(out)
    assert 'anonymous' not in repr(out) and 'ʌ' not in repr(out)


def test_relative_cues_invariant_to_gain_and_pitch_scaling():
    obs,words=fixture()
    expected=cues.describe(obs,words)
    for frame in obs['pitch']['frames']:
        frame['f0_hz']*=2
        frame['loudness_db']-=10
    assert cues.describe(obs,words)==expected


def test_comparison_never_crosses_token_or_cluster():
    obs,words=fixture()
    for field,value in (('token','ʊ'),('cluster','other')):
        changed=[dict(w) for w in words]
        changed[-1][field]=value
        assert cues.describe(obs,changed) is None


def test_missing_level_or_unordered_or_sparse_pitch_is_unknown():
    obs,words=fixture()
    frames=obs['pitch']['frames']
    frames[-1]['loudness_db']=None
    # Last edge may still be covered; invalidate all final-word observations.
    for frame in frames:
        if frame['frame']>=2*R:
            frame['loudness_db']=None
    assert cues.describe(obs,words) is None
    obs,words=fixture()
    obs['pitch']['frames'].reverse()
    assert cues.describe(obs,words) is None
    obs,words=fixture()
    obs['pitch']['frames']=obs['pitch']['frames'][::4]
    assert cues.describe(obs,words) is None


def test_pitch_only_cue_is_not_joint_prominence():
    obs,words=fixture()
    words[-1]['end']=words[-1]['start']+80*R//1000
    for frame in obs['pitch']['frames']:
        frame['loudness_db']=-30
    assert cues.describe(obs,words)['cue_counts']==[2,0,1,0,0,0,0,0]


def test_invalid_histogram_and_missing_evidence():
    obs,words=fixture()
    d=cues.describe(obs,words)
    assert not cues.valid({**d,'words':4})
    assert not cues.valid({**d,'comparable_groups':2})
    assert not cues.valid({**d,'cue_counts':[True]+[0]*7})
    assert cues.describe(obs,[]) is None
