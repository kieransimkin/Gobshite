"""Synthetic diversity coverage and scheduling tests."""
import json
import pytest

from gobshite import synthesis_diversity as diversity
from gobshite import synthesis_coverage_index as index
from gobshite import synthesis_collection_metrics as metrics
from test_synthesis_research_coverage import prepared, TARGET
from test_synthesis_corpus import export_args
from test_synthesis_collection_metrics import row, SETTINGS


def claim(field,value,status='human-reviewed',interval=None):
    return {'field':field,'value':value,'status':status,'interval':interval}


def item(speaker,source,labels=None):
    return {'speaker':diversity.q.digest({'speaker':speaker}),
            'source':diversity.source_key(source),'source_kind':'radio',
            'labels':labels or dict.fromkeys(diversity.LABELS,'unknown')}


def test_duration_weighted_concentration():
    d=diversity.Diversity(['north'])
    d.add('north',9,item('a','one'))
    d.add('north',1,item('b','two'))
    result=d.report()['north']
    assert result['reviewed_speaker_aliases']['distinct']==2
    assert result['reviewed_speaker_aliases']['largest_duration_share']==pytest.approx(.9)
    assert result['reviewed_speaker_aliases']['effective_count']==pytest.approx(1/.82)
    assert result['source_ids']['largest_duration_share']==pytest.approx(.9)
    assert result['reviewed_context_seconds']['delivery']['unknown']==10
    assert not d.source_shares({'s':{'region':'north','source_key':diversity.source_key('one')}})


def test_reviewed_labels_only():
    rows=[claim('delivery','conversational'),claim('delivery','animated','model-hypothesis'),
          claim('delivery','read',interval=[2,3])]
    assert diversity.reviewed_label(rows,'delivery',[0,5])=='conversational'
    rows.append(claim('delivery','formal'))
    assert diversity.reviewed_label(rows,'delivery',[0,5])=='conflicting'
    assert diversity.reviewed_label(rows,'recording-conditions',[0,5])=='unknown'


def test_source_balance_adjustment_and_minimum_evidence():
    d=diversity.Diversity(['north'])
    for _ in range(5):
        d.add('north',8,item('a','one'))
    sources={'a':{'region':'north','source_key':diversity.source_key('one')},
             'b':{'region':'north','source_key':diversity.source_key('two')}}
    assert d.source_shares(sources)=={'a':1.,'b':0.}
    a=row('a','north',900,0,.6)
    b=row('b','north',910,0,.55)
    a['approved_source_share']=1.
    b['approved_source_share']=0.
    assert metrics.rank([a,b],[a,b],SETTINGS,1000)[0]==b
    a['started']=0
    assert metrics.rank([a,b],[a,b],SETTINGS,1000)[0]==a


def test_index_reviewed_diversity_and_revocation(tmp_path):
    corpus,_,_,options=prepared(tmp_path)
    opts=export_args(options)
    report=index.current(corpus,TARGET,**opts)
    assert sum(r['approved_clips'] for r in report['diversity'].values())==1
    region=next(r for r in report['diversity'].values() if r['approved_clips'])
    assert region['reviewed_speaker_aliases']['distinct']==1
    assert region['source_ids']['distinct']==1
    assert 'speaker' not in json.dumps(region['source_kind_seconds'])
    corpus.revoke(options['grant_id'])
    assert sum(r['approved_clips'] for r in index.current(corpus,TARGET,**opts)['diversity'].values())==0


def test_automatic_v2_upgrade(tmp_path):
    corpus,_,_,options=prepared(tmp_path)
    opts=export_args(options)
    index.current(corpus,TARGET,**opts)
    with corpus.tx() as db:
        p=json.loads(db.execute('SELECT body FROM coverage_policy').fetchone()[0])
        p['schema']='gobshite.synthesis-coverage-index.v2'
        db.execute('UPDATE coverage_policy SET body=?',(json.dumps(p),))
    report=index.current(corpus,TARGET,**opts)
    assert not report['truncated']
    assert report['refresh']['processed']==1
    assert sum(r['approved_clips'] for r in report['diversity'].values())==1
