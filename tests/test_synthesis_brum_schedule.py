"""Regression contracts for Brum's complete static weekly rendering."""
from datetime import datetime,timezone

import pytest

from gobshite import synthesis_programme_feed as feed
from gobshite import synthesis_programme_schedule as ps
from gobshite import synthesis_publisher_schedule_pages as pages

NOW=datetime(2026,12,29,12,tzinfo=timezone.utc)


def html():
    start='<h4>On air:</h4><p>11:00 - 13:00</p><h4>Unrelated widget</h4>'
    start+='<h1>This week on Brum Radio&gt;&gt;&gt;</h1>'
    start+=''.join(f'<h2>{day}</h2>' for day in pages.BRUM_DAYS)
    rows=''.join(f'<div>00:00 - 11:00</div><h4>Early {day}</h4>'
                 f'<div>11:00 - 13:00</div><h4>Middle {day}</h4>'
                 f'<div>13:00 - 00:00</div><h4>Late {day}</h4>'
                 for day in pages.BRUM_DAYS)
    return (start+rows+'<p>All times are UK time</p>').encode()


def normalize(raw,source='brum-radio'):
    return feed.normalize(raw,source,feed.default_binding('brum-radio'),NOW)


def test_complete_brum_template_exact_day_and_source():
    obj=normalize(html())
    assert obj['schedule_basis']=='recurring-weekly-template'
    result=ps.match(obj,'brum-radio',NOW.isoformat(),None)
    assert result['status']=='weekly-template-lead'
    assert result['programme']['title']=='Middle Tue'
    assert result['programme']['format'] is None
    assert not result['broadcast_identity_verified']
    assert all(r['title']!='Unrelated widget' for r in obj['programmes'])
    with pytest.raises(ValueError,match='exact publisher'):
        normalize(html(),'other')


def test_empty_dynamic_shell_fails_closed():
    raw=html()
    start=raw.index(b'<div>00:00 - 11:00')
    end=raw.index(b'<p>All times are UK time')
    with pytest.raises(ValueError,match='Incomplete Brum'):
        normalize(raw[:start]+raw[end:])


@pytest.mark.parametrize('old,new',[
    (b'<h2>Sun</h2>',b'<h2>Sat</h2>'),
    (b'11:00 - 13:00</div><h4>Middle Tue',b'12:00 - 13:00</div><h4>Middle Tue'),
    (b'13:00 - 00:00</div><h4>Late Sun</h4>',b''),
    (b'<p>All times are UK time</p>',b''),
])
def test_missing_or_ambiguous_layout_refused(old,new):
    with pytest.raises(ValueError):
        normalize(html().replace(old,new))


def test_24_hour_boundaries():
    assert pages.range24('13:00 - 00:00')==(780,1440)
    assert pages.range24('13:00 - 24:00')==(780,1440)
    assert pages.range24('00:00 - 01:00')==(0,60)
    with pytest.raises(ValueError):
        pages.range24('24:01 - 00:00')
    with pytest.raises(ValueError):
        pages.range24('23:00 - 01:00')


def test_unqualified_station_pages_not_automatically_fetched():
    for source in ('florrie-radio','cvfm','source-fm','radioreverb','gtfm','all-fm'):
        assert feed.default_binding(source) is None
