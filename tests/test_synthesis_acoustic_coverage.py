"""Synthetic acoustic coverage checks, not empirical dialect evidence."""
import sqlite3

import pytest

from gobshite import synthesis_acoustic_coverage as ac
from gobshite import synthesis_linguistic_coverage as lc
from gobshite import synthesis_collection_metrics as metrics
from test_synthesis_linguistic_coverage import fixture, populate, PIN, GRANT, R
from test_synthesis_collection_metrics import row, SETTINGS


def test_block_local_activity_and_pitch_bins():
    obs=fixture()
    record={'start':0,'end':3*R}
    labels=ac.classify(record,obs)
    assert labels['activity']=='one-cluster'
    assert labels['pitch-range'] in ac.BINS['pitch-range']
    assert 'word-rate' not in labels  # two words are insufficient
    obs['diarization']['intervals']=[
        {'start':0,'end':R,'speakers':['a'],'activity':'single-cluster-detected'},
        {'start':R,'end':3*R,'speakers':['b'],'activity':'single-cluster-detected'}]
    assert ac.classify(record,obs)['activity']=='multiple-clusters'
    obs['diarization']['intervals'][1].update(speakers=['a','b'],activity='overlap-detected')
    assert ac.classify(record,obs)['activity']=='overlap'
    obs['diarization']['intervals'][1]['start']+=1
    assert 'activity' not in ac.classify(record,obs)


def test_missing_and_conflicting_context_are_not_labels():
    obs=fixture()
    obs['diarization']=None
    obs['pitch']=None
    obs['asr']=None
    record={'start':0,'end':3*R}
    assert ac.classify(record,obs)=={}
    claim={'field':'conversation-context','value':'interview','status':'publisher-reported','interval':None}
    record['context']={'claims':[claim]}
    assert ac.classify(record,obs)=={'programme-context':'interview'}
    record['context']['claims'].append({**claim,'value':'discussion'})
    assert ac.classify(record,obs)=={}


def histogram(labels):
    report=ac.empty()
    for label in labels:
        ac.add(report,label)
    return report


def test_positive_credit_for_underrepresented_observed_material():
    rare=histogram([{'activity':'multiple-clusters'}]*3)
    common=histogram([{'activity':'one-cluster'}]*8)
    unknown=histogram([{}]*3)
    regional=ac.merge([rare,common,unknown])
    assert regional['scanned_clips']==14
    assert regional['dimensions']['activity']['unknown_clips']==3
    assert ac.bonus(rare,regional)==pytest.approx(.1)
    assert ac.bonus(common,regional)==0
    assert ac.bonus(unknown,regional)==0
    assert ac.bonus(histogram([{'activity':'overlap'}]),regional)==0
    a=row('a','north',900,5,.5)
    b=row('b','north',910,5,.5)
    a['stats']['acoustic']=common
    b['stats']['acoustic']=rare
    assert metrics.rank([a,b],[a,b],SETTINGS,1000)==[b,a]
    a['started']=0
    assert metrics.rank([a,b],[a,b],SETTINGS,1000)==[a,b]


def test_scan_metadata_bindings_and_missingness():
    with sqlite3.connect(':memory:') as db:
        populate(db)
        result=lc.scan(db,{},PIN,GRANT,include_acoustic=True)
        assert result['scanned_clips']==1
        report=result['acoustic']
        assert report['dimensions']['activity']['bins']['one-cluster']==1
        assert report['dimensions']['word-rate']['unknown_clips']==1
        assert not report['truncated']
        assert report['hypotheses_only']
        db.execute("UPDATE analyses SET sha256='invalid'")
        with pytest.raises(ValueError,match='binding'):
            lc.scan(db,{},PIN,GRANT,include_acoustic=True)


def test_merge_rejects_inconsistent_counts():
    report=histogram([{}])
    report['dimensions']['activity']['known_clips']=1
    with pytest.raises(ValueError,match='counts'):
        ac.merge([report])
