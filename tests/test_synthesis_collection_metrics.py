import json
import sqlite3

import pytest

from gobshite.synthesis_collection_metrics import policy, queue_stats, recent_yield, rank, coverage_report


SETTINGS = {'target_pending_seconds': {'north': 60, 'south': 60}, 'max_wait_seconds': 900}


def row(slot, region, started, seconds, yield_=None):
    return {'slot': slot, 'region': region, 'started': started, 'yield': yield_,
            'stats': {'clips': int(seconds > 0), 'seconds': seconds, 'analysed_clips': 0,
                      'analysed_seconds': 0., 'logical_bytes': 0}}


def test_target_deficit_and_yield_rank():
    a = row('a', 'north', 900, 5, .2)
    b = row('b', 'north', 910, 5, .8)
    c = row('c', 'south', 920, 30, 1.)
    assert rank([a,b,c], [a,b,c], SETTINGS, 1000) == [b,a,c]
    # Non-due source material still counts against the target.
    d = row('d', 'north', 930, 60)
    assert rank([a,b,c], [a,b,c,d], SETTINGS, 1000)[0] == c


def test_exploration_and_overdue():
    a = row('a','north',100,0,0.)
    b = row('b','south',900,0,1.)
    c = row('c','south',0,0)
    assert rank([a,b,c],[a,b,c],SETTINGS,1000) == [c,a,b]
    d = row('d','north',0,0)
    # Prefer a never-served region over another unsampled source in a served one.
    assert rank([c,d],[b,c,d],SETTINGS,1000)[0] == d


def test_targets_met_and_report():
    a = row('a','north',900,60,.4)
    b = row('b','south',800,60,None)
    assert rank([a,b],[a,b],SETTINGS,1000)[0] == b
    report=coverage_report([a,b],SETTINGS)
    assert report['regions']['north']['mean_recent_yield']==.4
    assert report['regions']['south']['mean_recent_yield'] is None
    assert report['regions']['south']['shortfall_seconds']==0
    assert not report['training_authorized']
    assert coverage_report([],SETTINGS)['regions']['north']['shortfall_seconds']==60


def test_invalid_policy_and_yield():
    assert policy(SETTINGS,['north','south']) == SETTINGS
    with pytest.raises(ValueError): policy(SETTINGS,['north'])
    with pytest.raises(ValueError): policy({**SETTINGS,'max_wait_seconds':1},['north','south'])
    counts={'screened_seconds':30.,'speech_event_seconds':15.,'retained_clips':5}
    assert recent_yield(counts)==pytest.approx(.5)
    assert recent_yield({**counts,'screened_seconds':0}) is None
    assert recent_yield({**counts,'retained_clips':11}) is None
    assert recent_yield({**counts,'speech_event_seconds':float('nan')}) is None
    assert recent_yield({**counts,'speech_event_seconds':0.,'retained_clips':0})==0.


def test_real_sqlite_aggregate_native_frames():
    with sqlite3.connect(':memory:') as db:
        db.execute('CREATE TABLE clips(id TEXT, body TEXT, pcm BLOB)')
        db.execute('CREATE TABLE analyses(clip_id TEXT, body TEXT)')
        for ident, rate, channels, seconds in [('a',24000,1,3),('b',48000,2,5)]:
            body=json.dumps({'source':{'rate':rate,'channels':channels},'start':10,'end':10+rate*seconds})
            db.execute('INSERT INTO clips VALUES(?,?,?)',(ident,body,bytes(rate*channels*2*seconds)))
        db.execute('INSERT INTO analyses VALUES(?,?)',('b','{}'))
        s=queue_stats(db)
        assert s['clips']==2 and s['seconds']==8
        assert s['analysed_clips']==1 and s['analysed_seconds']==5
        assert s['logical_bytes']>3*24000*2+5*48000*4
        db.execute("UPDATE clips SET pcm=x'00' WHERE id='a'")
        with pytest.raises(ValueError,match='native'): queue_stats(db)


def test_linguistic_shortfall_and_source_match_rate():
    settings = {**SETTINGS, 'linguistic_targets':{'north':{'phrase-a':{
        'kind':'phrase','tokens':['how','ay'],'min_clips':5}}}}
    policy(settings,['north','south'])
    a = row('a','north',900,60,.8)
    b = row('b','north',910,60,.8)
    c = row('c','south',920,60,1.)
    a['stats']['linguistic']={'scanned_clips':4,'truncated':False,'hits':{'phrase-a':0}}
    b['stats']['linguistic']={'scanned_clips':4,'truncated':True,'hits':{'phrase-a':1}}
    assert rank([a,b,c],[a,b,c],settings,1000)==[b,a,c]
    report=coverage_report([a,b,c],settings)['regions']['north']['linguistic']
    assert report['scanned_clips']==8 and report['truncated']
    assert report['targets']['phrase-a']=={'matched_clips':1,'target_clips':5,'shortfall_clips':4}
    # No evidence is not a measured shortfall for scheduling purposes.
    a['stats'].pop('linguistic'); b['stats'].pop('linguistic')
    assert rank([a,b,c],[a,b,c],settings,1000)==[a,b,c]


def test_radio_alias_gap_survives_pending_target_saturation():
    settings={**SETTINGS,'linguistic_targets':{
        r:{'phone':{'kind':'phones','tokens':['a'],'min_clips':2}} for r in ('north','south')}}
    a=row('a','north',950,60,.2)
    b=row('b','south',900,60,1.)
    for x in (a,b):
        x['stats']['linguistic']={'scanned_clips':4,'truncated':False,'hits':{'phone':4}}
    counts={r:{'phone':2} for r in ('north','south')}
    assert rank([a,b],[a,b],settings,1000,approved_counts=counts)==[b,a]
    gaps={'north':{'phone':.5},'south':{'phone':0.}}
    assert rank([a,b],[a,b],settings,1000,approved_counts=counts,alias_gaps=gaps)==[a,b]
    b['started']=50
    assert rank([a,b],[a,b],settings,1000,approved_counts=counts,alias_gaps=gaps)==[b,a]


def test_radio_unresolved_word_bonus_does_not_override_exploration():
    settings={**SETTINGS,'linguistic_targets':{'north':{
        'probe':{'kind':'word-phones','tokens':['cut','ʌ'],'min_clips':2}}}}
    a=row('a','north',900,10,.5)
    b=row('b','north',910,10,.5)
    for x in (a,b):
        x['stats']['linguistic']={'scanned_clips':2,'truncated':False,'hits':{'probe':0}}
    b['stats']['linguistic']['phonetic_opportunities']={'probe':2}
    assert rank([a,b],[a,b],settings,1000)==[b,a]
    a['started']=0
    assert rank([a,b],[a,b],settings,1000)==[a,b]


def test_partial_pitch_bonus_and_report_preserve_match_counts():
    settings={**SETTINGS,'linguistic_targets':{'north':{
        'rise':{'kind':'pitch-rise','tokens':[],'min_clips':2}}}}
    a=row('a','north',900,10,.5)
    b=row('b','north',910,10,.5)
    for x in (a,b):
        x['stats']['linguistic']={'scanned_clips':2,'truncated':False,'hits':{'rise':0}}
    b['stats']['linguistic']['prosodic_opportunities']={'rise':2}
    assert rank([a,b],[a,b],settings,1000)==[b,a]
    out=coverage_report([a,b],settings)['regions']['north']['linguistic']
    assert out['prosodic_opportunities']=={'rise':2}
    assert out['targets']['rise']['matched_clips']==0
    a['started']=0
    assert rank([a,b],[a,b],settings,1000)==[a,b]


def test_regional_word_timing_coverage_has_consistent_denominators():
    settings={**SETTINGS,'linguistic_targets':{'north':{
        'probe':{'kind':'pitch-rise','tokens':[],'min_clips':2}}}}
    a=row('a','north',900,10,.5)
    b=row('b','north',910,10,.5)
    timing={'aligned-word-rate':{'fast':1},'inter-word-gap-share':{'low':1},
            'word-duration-variation':{'medium':1}}
    for x in (a,b):
        x['stats']['linguistic']={'scanned_clips':2,'truncated':False,
                                 'hits':{'probe':0},'word_timing_coverage':timing}
    out=coverage_report([a,b],settings)['regions']['north']['linguistic']
    assert out['word_timing_coverage']=={k:{v:2 for v in bins} for k,bins in timing.items()}
    assert out['targets']['probe']['matched_clips']==0
    b['stats']['linguistic']['word_timing_coverage']={**timing,'aligned-word-rate':{'fast':3}}
    out=coverage_report([a,b],settings)['regions']['north']['linguistic']
    assert out['word_timing_coverage']==timing


def test_approved_timing_bonus_prefers_underrepresented_bins_only_within_eligibility():
    a=row('a','north',900,10,.5)
    b=row('b','north',910,10,.5)
    approved={'aligned-word-rate':{'medium':5},'inter-word-gap-share':{'low':5},
              'word-duration-variation':{'low':5}}
    a['stats']['linguistic']={'scanned_clips':5,'word_timing_coverage':approved}
    b['stats']['linguistic']={'scanned_clips':5,'word_timing_coverage':{
        'aligned-word-rate':{'fast':5},'inter-word-gap-share':{'high':5},
        'word-duration-variation':{'high':5}}}
    assert rank([a,b],[a,b],SETTINGS,1000)==[a,b]
    assert rank([a,b],[a,b],SETTINGS,1000,timing_baseline={'north':approved})==[b,a]
    a['started']=0
    assert rank([a,b],[a,b],SETTINGS,1000,timing_baseline={'north':approved})==[a,b]


def test_regional_vowel_histograms_preserve_measured_denominator():
    settings={**SETTINGS,'linguistic_targets':{'north':{
        'probe':{'kind':'pitch-rise','tokens':[],'min_clips':2}}}}
    a=row('a','north',900,10,.5)
    b=row('b','north',910,10,.5)
    h={'vowel-occupancy-ms':{'medium':1},'vowel-occupancy-share':{'low':1}}
    for x in (a,b):
        x['stats']['linguistic']={'scanned_clips':2,'truncated':False,
                                 'hits':{'probe':0},'vowel_occupancy_coverage':h}
    result=coverage_report([a,b],settings)['regions']['north']['linguistic']
    assert result['vowel_occupancy_coverage']=={k:{v:2 for v in counts} for k,counts in h.items()}
    assert result['targets']['probe']['matched_clips']==0
    b['stats']['linguistic']['vowel_occupancy_coverage']={**h,'vowel-occupancy-ms':{'medium':3}}
    result=coverage_report([a,b],settings)['regions']['north']['linguistic']
    assert result['vowel_occupancy_coverage']==h
