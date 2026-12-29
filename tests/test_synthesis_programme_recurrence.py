"""Offline anchored recurrence and holiday replacement contracts."""
from datetime import datetime, timedelta, timezone
import json
import pytest

from gobshite import synthesis_programme_recurrence as rec
from gobshite import synthesis_programme_schedule as ps
from gobshite import synthesis_qualification as q

NOW=datetime(2026,12,29,12,tzinfo=timezone.utc)


def weekly(title='Ordinary programme',**overrides):
    return {'kind':'weekly','anchor_monday':'2026-12-28','interval_weeks':2,
            'weekdays':[1],'title':title,'start_minute':660,'end_minute':780,
            'format':None,**overrides}


def monthly(**overrides):
    return {'kind':'monthly','ordinal':-1,'weekday':1,'title':'Monthly programme',
            'start_minute':840,'end_minute':960,'format':None,**overrides}


def document(now=NOW, rules=None, exceptions=None):
    return {'schema':rec.SCHEMA,'source_id':'fixture',
            'published_reference':'https://example.invalid/schedule',
            'retrieved_utc':(now-timedelta(hours=1)).isoformat(),
            'valid_until_utc':(now+timedelta(days=2)).isoformat(),
            'valid_from_date':'2026-12-01','valid_through_date':'2027-03-31',
            'rules':[weekly(),monthly()] if rules is None else rules,
            'exceptions':[] if exceptions is None else exceptions}


def at(obj,now=NOW):
    snap=rec.expand(obj,'fixture',now)
    return snap,ps.match(snap,'fixture',now.isoformat(),None)


def test_fortnightly_anchor_and_monthly_last_weekday():
    obj=document()
    snap,lead=at(obj)
    assert lead['status']=='recurrence-template-lead'
    assert lead['programme']['title']=='Ordinary programme'
    assert lead['recurrence_sha256']==q.digest(obj)
    assert lead['broadcast_identity_verified'] is False
    assert any(r['title']=='Monthly programme' for r in snap['programmes'])
    alternate=NOW+timedelta(days=7)
    assert at(document(alternate),alternate)[1]['status']=='no-match'
    repeat=NOW+timedelta(days=14)
    assert at(document(repeat),repeat)[1]['programme']['title']=='Ordinary programme'


def test_monthly_ordinal_and_fifth_weekday():
    first=NOW+timedelta(days=7)
    obj=document(first,rules=[monthly(ordinal=1,start_minute=660,end_minute=780)])
    assert at(obj,first)[1]['programme']['title']=='Monthly programme'
    # December 2026 has a fifth Tuesday, January 2027 does not.
    obj=document(rules=[monthly(ordinal=5,start_minute=660,end_minute=780)])
    assert at(obj)[1]['status']=='recurrence-template-lead'
    jan=NOW+timedelta(days=28)
    obj=document(jan,rules=[monthly(ordinal=5,start_minute=660,end_minute=780)])
    assert at(obj,jan)[1]['status']=='no-match'


def test_dated_holiday_replaces_whole_day_and_overnight():
    overnight=weekly('Prior evening',interval_weeks=1,weekdays=[0],
                     start_minute=1380,end_minute=1500)
    holiday={'date':'2026-12-29','programmes':[
        {'title':'Holiday special','start_minute':660,'end_minute':780,'format':None}]}
    obj=document(rules=[weekly(),monthly(),overnight],exceptions=[holiday])
    snap,lead=at(obj)
    assert lead['programme']['title']=='Holiday special'
    assert all(r['title'] not in ('Ordinary programme','Monthly programme','Prior evening')
               for r in snap['programmes'])
    holiday['programmes']=[]
    assert at(obj)[1]['status']=='no-match'
    early=NOW.replace(hour=0,minute=15)
    obj=document(early,rules=[overnight],exceptions=[holiday])
    assert at(obj,early)[1]['status']=='no-match'


def test_overlapping_rules_are_ambiguous():
    obj=document(rules=[weekly(),weekly('Different programme')])
    assert at(obj)[1]['status']=='ambiguous'


@pytest.mark.parametrize('replacement',[
    {'anchor_monday':'2026-12-29'}, {'interval_weeks':0},
    {'weekdays':[1,1]}, {'end_minute':660},
    {'interval_weeks':True},
])
def test_invalid_anchors_and_intervals(replacement):
    with pytest.raises(ValueError):
        at(document(rules=[weekly(**replacement)]))


def test_missing_anchor_and_conflicting_exceptions_refused():
    row=weekly()
    del row['anchor_monday']
    with pytest.raises(ValueError):
        at(document(rules=[row]))
    ex={'date':'2026-12-29','programmes':[]}
    with pytest.raises(ValueError,match='duplicate'):
        at(document(exceptions=[ex,ex]))


def test_dst_gap_and_fold_do_not_invent_times():
    for day in (datetime(2027,3,28,0,tzinfo=timezone.utc),
                datetime(2026,12,29,12,tzinfo=timezone.utc).replace(year=2026,month=10,day=25,hour=0)):
        obj=document(day,rules=[weekly(anchor_monday=(day.date()-timedelta(days=6)).isoformat(),
                                       interval_weeks=1,weekdays=[6],start_minute=90,end_minute=150)])
        obj['valid_from_date']=(day.date()-timedelta(days=7)).isoformat()
        obj['valid_through_date']=(day.date()+timedelta(days=7)).isoformat()
        assert rec.expand(obj,'fixture',day)['programmes']==[]


def test_expired_and_outside_validity_refused():
    obj=document()
    with pytest.raises(ValueError,match='stale'):
        rec.expand(obj,'fixture',NOW+timedelta(days=3))
    obj['valid_through_date']='2026-12-28'
    with pytest.raises(ValueError,match='validity'):
        at(obj)


def test_pinned_local_input_compiles_without_new_flag(tmp_path):
    obj=document()
    path=tmp_path/'recurrence.json'
    path.write_text(json.dumps(obj),encoding='utf-8')
    snap=ps.load(path,'fixture',q.digest(obj),now=NOW)
    assert snap==at(obj)[0]
    with pytest.raises(ValueError,match='digest'):
        ps.load(path,'fixture','a'*64,now=NOW)
    assert ps.match(snap,'fixture',snap['valid_until_utc'],None)['status']=='snapshot-not-current'
