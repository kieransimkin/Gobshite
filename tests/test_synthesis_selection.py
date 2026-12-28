from dataclasses import replace

import pytest

from gobshite.synthesis_selection import Candidate, Quality, Turn, Word, candidates, features, select

RATE=24000

def fixture():
    words=tuple(Word(i*RATE+2400,i*RATE+20000,str(i),.97,('a',str(i)),i==3) for i in range(8))
    turn=Turn(0,8*RATE,'session:speaker-1',words)
    quality=Quality(0,8*RATE,.9,.95,0.,0.,0.,10500,True)
    return turn,quality


def test_proposes_intact_original_clock_candidates():
    turn,q=fixture()
    result=candidates('source',RATE,8*RATE,[turn],[q])
    assert result
    assert all(3<=c.seconds<=20 and c.source=='source' for c in result)
    assert any(c.text=='0 1 2 3 4 5 6 7' for c in result)
    assert all(c.start>=turn.start and c.end<=turn.end for c in result)


@pytest.mark.parametrize('change',[{'music':.2},{'overlap':.2},{'clipped':.01},{'aligned':False},{'bandwidth_hz':7000},{'speech_quality':.4}])
def test_rejects_low_quality(change):
    turn,q=fixture()
    assert not candidates('source',RATE,8*RATE,[turn],[replace(q,**change)])


def test_missing_evidence_and_cross_talk():
    turn,q=fixture()
    assert not candidates('source',RATE,8*RATE,[turn],[replace(q,end=RATE)])
    other=Turn(0,8*RATE,'other',())
    assert not candidates('source',RATE,8*RATE,[turn,other],[q])


def test_unknown_phones_are_not_bridged():
    c=Candidate('s',0,4*RATE,'a','text',('a','','b'),.9,RATE)
    assert features(c)=={('a',),('b',)}


def test_coverage_balance_and_no_overlap():
    a=Candidate('s',0,4*RATE,'a','text',('a','b'),.9,RATE)
    b=replace(a,start=RATE,end=5*RATE,phones=('q','r'))
    c=replace(a,source='t',speaker='b',phones=('x','y'))
    d=replace(a,source='u')
    selected=select([a,b,c,d],max_seconds=8,speaker_cap=4,coverage={f:100 for f in features(a)})
    assert b in selected and c in selected
    assert len(selected)==2


def test_invalid_evidence_fails_closed():
    turn,q=fixture()
    with pytest.raises(ValueError):
        candidates('s',RATE,8*RATE,[turn],[replace(q,speech_quality=float('nan'))])
    with pytest.raises(ValueError):
        candidates('s',RATE,8*RATE,[turn],[q,q])
