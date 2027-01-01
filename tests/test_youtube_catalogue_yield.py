"""Offline scheduling-policy regression fixtures."""
import pytest

from gobshite.youtube_catalogue_yield import DAY, priority, update


def test_score_is_recent_success_weighted():
    assert update(None,100)==(1,100000)
    assert update((1,100000),0)==(2,75000)
    assert update((2,75000),500)==(3,181250)


@pytest.mark.parametrize('count',[-1,501,True,2.5])
def test_invalid_yield_count(count):
    with pytest.raises(ValueError):
        update(None,count)


def test_productive_due_watch_gets_priority():
    now=10*DAY
    assert priority('high',now-DAY,now,now,(3,20000,now-DAY)) < priority(
        'low',now-DAY-10,now-10,now,(3,1000,now-DAY-10))


def test_overdue_precedes_high_yield_and_exploration():
    now=10*DAY
    overdue=priority('overdue',now-2*DAY,now-DAY,now,(3,0,now-2*DAY))
    assert overdue<priority('high',now-DAY,now,now,(3,500000,now-DAY))
    assert overdue<priority('new',None,None,now,None)


def test_exploration_precedes_established_and_stale_feedback():
    now=10*DAY
    high=priority('high',now-DAY,now,now,(3,500000,now-DAY))
    for history in (None,(1,500000,now-DAY),(5,500000,now-8*DAY),
                    (5,500000,now+1)):
        assert priority('explore',now-DAY,now,now,history)<high
    assert priority('new',None,None,now,None)<priority('old',now-DAY,now,now,None)


def test_ties_are_deterministic_and_oldest_due_wins():
    now=10*DAY
    history=(3,1000,now-DAY)
    assert priority('z',now-DAY-1,now-1,now,history)<priority('a',now-DAY,now,now,history)
    assert priority('a',now-DAY,now,now,history)<priority('b',now-DAY,now,now,history)
