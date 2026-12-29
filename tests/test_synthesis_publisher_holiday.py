"""Bundled published festive programme evidence, not live identity."""
from datetime import datetime,timezone

from gobshite import synthesis_programme_schedule as ps


def utc(day,hour,minute=0):
    return datetime(2026,12,day,hour,minute,tzinfo=timezone.utc)


def test_gtfm_exact_date_and_programme_lead():
    now=utc(29,10)
    snap=ps.bundled_snapshot('gtfm',now=now)
    result=ps.match(snap,'gtfm',now.isoformat(),None)
    assert result['status']=='recurrence-template-lead'
    assert result['programme']['title']=='Community Link with Chris Blackmore'
    assert result['programme']['format'] is None
    assert not result['broadcast_identity_verified']
    assert ps.bundled_snapshot('all-fm',now=now) is None
    assert ps.bundled_snapshot('radioreverb',now=now) is None


def test_gtfm_new_year_midnight_split_and_unknown_gap():
    now=datetime(2027,1,1,0,30,tzinfo=timezone.utc)
    result=ps.match(ps.bundled_snapshot('gtfm',now=now),'gtfm',now.isoformat(),None)
    assert result['programme']['title']=='The Valleys New Years Party with Gavin'
    now=now.replace(hour=3)
    assert ps.match(ps.bundled_snapshot('gtfm',now=now),'gtfm',now.isoformat(),None)['status']=='no-match'


def test_bundled_schedule_expires_and_cannot_backdate():
    assert ps.bundled_snapshot('gtfm',now=utc(29,0)) is None
    assert ps.bundled_snapshot('gtfm',now=datetime(2027,1,2,tzinfo=timezone.utc)) is None
