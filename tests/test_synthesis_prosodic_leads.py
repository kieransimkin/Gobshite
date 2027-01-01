"""Synthetic pitch contours; no real recordings or speaker labels."""
import pytest

from gobshite import synthesis_prosodic_leads as pitch

R=24000
TARGETS={'rise':{'kind':'pitch-rise'},'fall':{'kind':'pitch-fall'},
         'word':{'kind':'word-phones'}}
SPAN=(0,R//2)


def frames(values,start=0):
    return [{'frame':start+i*R//50,'confidence':.95,'f0_hz':v}
            for i,v in enumerate(values)]


@pytest.mark.parametrize('values,expected',[
    ([100+4*i for i in range(25)],{'rise'}),
    ([196-4*i for i in range(25)],{'fall'}),
    ([120]*25,set())])
def test_complete_contours_match_only_their_own_direction(values,expected):
    assert pitch.evidence(TARGETS,[SPAN],frames(values),R)==(expected,{})


def test_partial_contour_never_counts_as_match():
    partial=frames([100+4*i for i in range(12)])
    assert pitch.evidence(TARGETS,[SPAN],partial,R)==(set(),{
        'rise':pitch.PARTIAL,'fall':pitch.PARTIAL})


def test_absent_short_unsafe_or_unordered_evidence_not_rewarded():
    full=frames([100+4*i for i in range(25)])
    for ranges,values in (([SPAN],[]),([SPAN],full[:5]),
                          ([],full),([(0,R//4)],full),
                          ([SPAN],list(reversed(full)))):
        assert pitch.evidence(TARGETS,ranges,values,R)==(set(),{})


def test_gap_and_low_confidence_make_contour_partial():
    full=frames([100+4*i for i in range(25)])
    for i in range(8,15):
        full[i]['confidence']=.5
    assert pitch.evidence(TARGETS,[SPAN],full,R)==(set(),{
        'rise':pitch.PARTIAL,'fall':pitch.PARTIAL})


def test_separate_partial_word_does_not_duplicate_a_hit():
    full=frames([100+4*i for i in range(25)])
    partial=frames([120]*12,R)
    assert pitch.evidence(TARGETS,[SPAN,(R,R+R//2)],full+partial,R)==(
        {'rise'},{'fall':pitch.PARTIAL})


def test_bounded_and_unused_inventory():
    with pytest.raises(ValueError,match='Unbounded'):
        pitch.evidence(TARGETS,[SPAN],[{}]*10001,R)
    assert pitch.evidence({'word':TARGETS['word']},[SPAN],[],R)==(set(),{})
