"""Synthetic contracts for publisher-specific dated and weekday schedules."""
from datetime import datetime, timedelta, timezone

import pytest

from gobshite import synthesis_programme_feed as feed
from gobshite import synthesis_programme_schedule as ps
from gobshite import synthesis_publisher_schedule_pages as pages

NOW=datetime(2026,12,29,12,tzinfo=timezone.utc)
BOLTON=b"""<h1>TUESDAY 29TH DECEMBER</h1><nav>Tuesday(current)</nav>
<div>11am - 1pm</div><h5><a>Fixture interview</a></h5><h6>Presenter</h6>
<p>Example description.</p><div>1pm - 3pm</div><h5>Fixture afternoon</h5>
<div>11am - 1pm</div><h5>Fixture interview</h5>
<div>1pm - 3pm</div><h5>Fixture afternoon</h5>
<h2>UP NEXT</h2><div>11am - 1pm</div><h5>Unrelated</h5>"""


def erewash_html():
    body='<h2>Erewash Sound Schedule</h2><nav>Monday Tuesday Wednesday</nav>'
    for day in pages.DAYS:
        body+=f'<h3>{day}</h3><h3><a>{day} fixture</a></h3><div>11:00 am - 1:00 pm</div>'
        body+='<h3>Evening fixture</h3><p>11:00 pm - 1:00 am</p>'
    return (body+'<h2>Other content</h2>').encode()


def normalize(raw,source,now=NOW):
    return feed.normalize(raw,source,feed.default_binding(source),now)


def test_catalogue_bindings():
    assert feed.default_binding('bolton-fm')['adapter']=='bolton-daily'
    assert feed.default_binding('erewash-sound')['adapter']=='erewash-weekly'
    assert feed.default_binding('florrie-radio') is None


def test_bolton_day_heading_dedup_and_midnight_expiry():
    obj=normalize(BOLTON,'bolton-fm')
    assert obj['schedule_basis']=='publisher-day-heading'
    assert obj['valid_until_utc']=='2026-12-30T00:00:00+00:00'
    assert len(obj['programmes'])==2
    result=ps.match(obj,'bolton-fm',NOW.isoformat(),None)
    assert result['status']=='dated-page-lead'
    assert result['programme']['title']=='Fixture interview'
    assert result['programme']['format'] is None
    assert result['broadcast_identity_verified'] is False


def test_bolton_stale_and_wrong_year_refused():
    with pytest.raises(ValueError,match='not current'):
        normalize(BOLTON.replace(b'29TH',b'22ND'),'bolton-fm')
    with pytest.raises(ValueError,match='not current'):
        normalize(BOLTON.replace(b'DECEMBER',b'DECEMBER 2025'),'bolton-fm')
    with pytest.raises(ValueError,match='not current'):
        normalize(BOLTON,'bolton-fm',NOW+timedelta(days=1))


def test_bolton_conflicting_stream_variants_stay_ambiguous():
    changed=BOLTON.replace(b'<h2>UP NEXT',b'<div>11am - 1pm</div><h5>Different show</h5><h2>UP NEXT')
    obj=normalize(changed,'bolton-fm')
    assert ps.match(obj,'bolton-fm',NOW.isoformat(),None)['status']=='ambiguous'


def test_erewash_weekday_lead_and_overnight():
    obj=normalize(erewash_html(),'erewash-sound')
    assert obj['schedule_basis']=='recurring-weekly-template'
    result=ps.match(obj,'erewash-sound',NOW.isoformat(),None)
    assert result['status']=='weekly-template-lead'
    assert result['programme']['title']=='Tuesday fixture'
    overnight=ps.match(obj,'erewash-sound',(NOW+timedelta(hours=12,minutes=15)).isoformat(),None)
    assert overnight['programme']['title']=='Evening fixture'
    assert overnight['programme']['end_utc']=='2026-12-30T01:00:00+00:00'


def test_erewash_missing_or_repeated_weekday_refused():
    raw=erewash_html()
    with pytest.raises(ValueError,match='weekday'):
        normalize(raw.replace(b'<h3>Sunday</h3>',b'<h3>Other</h3>'),'erewash-sound')
    with pytest.raises(ValueError,match='weekday'):
        normalize(raw.replace(b'<h3>Sunday</h3>',b'<h3>Monday</h3>'),'erewash-sound')


def test_exact_source_binding_and_no_inferred_format():
    with pytest.raises(ValueError,match='exact publisher'):
        feed.normalize(BOLTON,'other',feed.default_binding('bolton-fm'),NOW)
    assert pages.time_range('11-1pm') is None
    assert pages.time_range('11:00 pm – 1:00 am')==(1380,1500)
