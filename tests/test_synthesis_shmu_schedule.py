"""Weekly publisher timetable adapter and automatic default feed contract."""
from datetime import datetime, timezone

import pytest

from gobshite import synthesis_programme_feed as feed
from gobshite import synthesis_programme_schedule as ps
from gobshite import synthesis_shmu_schedule as shmu
from gobshite import synthesis_schedule as schedule
from test_synthesis_schedule import setup, receiver_result


NOW=datetime(2026,12,29,12,tzinfo=timezone.utc)
HTML=b"""<html><table><tr><th>Time</th><th>Monday</th><th>Tuesday</th>
<th>Wednesday</th><th>Thursday</th><th>Friday</th><th>Saturday</th><th>Sunday</th></tr>
<tr><td>7am 8am</td><td><a>10pm-1am Evening</a></td>
<td><a>7-9am Morning</a><br><a>11-1pm <span>Community chat</span></a>
<a>1-2pm Afternoon</a></td><td><a>7-9am Next day</a></td>
<td></td><td></td><td></td><td></td></tr></table></html>"""


def test_catalogue_defaults_are_exact_source_only():
    binding=feed.default_binding('shmu-fm')
    assert binding=={'url':'https://www.shmu.org.uk/fm/schedule',
                     'channel':'shmu-fm','adapter':'shmu-weekly'}
    assert feed.default_binding('florrie-radio') is None
    assert feed.default_binding('unknown') is None


def test_weekly_template_never_claims_dated_broadcast():
    binding=feed.default_binding('shmu-fm')
    snapshot=feed.normalize(HTML,'shmu-fm',binding,NOW)
    assert snapshot['schedule_basis']=='recurring-weekly-template'
    lead=ps.match(snapshot,'shmu-fm',NOW.isoformat(),None)
    assert lead['status']=='weekly-template-lead'
    assert lead['programme']['title']=='Community chat'
    assert lead['programme']['start_utc']=='2026-12-29T11:00:00+00:00'
    assert lead['programme']['end_utc']=='2026-12-29T13:00:00+00:00'
    assert lead['programme']['format'] is None
    assert lead['broadcast_identity_verified'] is False
    assert ps.match(snapshot,'shmu-fm',NOW.isoformat(),'Different')['status']=='configured-title-conflict'


def test_changed_layout_and_wrong_binding_fail_closed():
    binding=feed.default_binding('shmu-fm')
    with pytest.raises(ValueError,match='timetable'):
        feed.normalize(HTML.replace(b'Tuesday',b'Another'), 'shmu-fm',binding,NOW)
    with pytest.raises(ValueError,match='exact publisher'):
        feed.normalize(HTML,'other',binding,NOW)
    assert shmu.interval('11-1pm A show')==(660,780,'A show')
    assert shmu.interval('10pm-1am A show')==(1320,1500,'A show')
    assert shmu.interval('11-1 A show') is None


def test_dst_boundaries_are_not_guessed():
    from datetime import date
    from zoneinfo import ZoneInfo
    zone=ZoneInfo('Europe/London')
    assert shmu.local_utc(date(2026,3,29),90,zone) is None
    assert shmu.local_utc(date(2026,10,25),90,zone) is None
    assert shmu.local_utc(date(2026,7,1),660,zone).hour==10


def test_discovery_uses_default_feed_without_extra_flag(setup,monkeypatch):
    state,path,cfg,_,_=setup
    loaded=schedule.load(path,state)
    assert 'programme_schedule' not in loaded
    binding=feed.default_binding('shmu-fm')
    monkeypatch.setattr(feed,'default_binding',lambda source:binding)
    obj=feed.normalize(HTML,'shmu-fm',binding,NOW)
    calls=[]
    def refresh(root,source,selected,*,guard):
        guard()
        calls.append((source,selected))
        return obj
    monkeypatch.setattr(feed,'refresh',refresh)
    def receiver(source,url,**kw):
        assert kw['programme_schedule']==obj
        return receiver_result(windows=0)
    schedule.discover(loaded,receiver=receiver,provider_factory=lambda *a,**k:object(),
                      observer=lambda *a,**k:None)
    assert calls==[('fixture',binding)]
