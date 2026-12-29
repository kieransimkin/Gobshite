"""Synthetic approved-corpus coverage, no live speech or model qualification."""
import json

import pytest

from gobshite import synthesis_research_coverage as coverage
from gobshite import synthesis_research_worklist as worklist
from gobshite import synthesis_qualification as q
from gobshite.synthesis_corpus import Corpus
from test_synthesis_corpus import prepare, approve, export_args
from test_synthesis_research_corpus import basis_for, grant
from test_synthesis_research_worklist import row
from test_synthesis_linguistic_coverage import fixture, TARGETS, R


TARGET = {'south-east':{
    'phrase-corrected':{'kind':'phrase','tokens':['corrected','example'],'min_clips':2},
    'phrase-asr':{'kind':'phrase','tokens':['inside'],'min_clips':1},
    'rise':{'kind':'pitch-rise','tokens':[],'min_clips':1}}}


def prepared(tmp_path, *, approved=True):
    ordinary, block, obs, review, options = prepare(tmp_path)
    corpus = Corpus(tmp_path/'research.sqlite',research_only=True)
    options['grant_id'] = grant(corpus,block,options,basis_for(block,options))
    keys = corpus.stage(block,obs,review,**options)
    assert len(keys)==1
    if approved:
        approve(corpus,keys[0])
    return corpus, ordinary, keys[0], options


def test_live_approved_coverage_and_revocation(tmp_path):
    corpus, _, key, options = prepared(tmp_path)
    report = coverage.measure(corpus,TARGET,**export_args(options))
    result = report['regions']['south-east']
    assert result['approved_clips']==1 and result['approved_seconds']>0
    assert result['targets']['phrase-corrected']['reviewed_phrase_clips']==1
    assert result['targets']['phrase-corrected']['shortfall_clips']==1
    assert result['targets']['phrase-asr']['reviewed_phrase_clips']==0
    assert result['targets']['rise']['provisional_acoustic_clips']==0
    assert coverage.baseline(report,TARGET)['south-east']['phrase-corrected']==1
    assert key not in json.dumps(report) and 'speaker-fixture' not in json.dumps(report)
    corpus.revoke(options['grant_id'])
    report=coverage.measure(corpus,TARGET,**export_args(options))
    assert report['excluded_revoked_or_expired']==1
    assert report['regions']['south-east']['approved_clips']==0


def test_pending_and_ordinary_excluded(tmp_path):
    corpus, ordinary, _, options = prepared(tmp_path,approved=False)
    assert coverage.measure(corpus,TARGET,**export_args(options))['scanned_approved_rows']==0
    with pytest.raises(PermissionError,match='research'):
        coverage.measure(ordinary,TARGET,**export_args(options))


def test_truncated_and_wrong_inventory_cannot_steer(tmp_path,monkeypatch):
    corpus, _, _, options=prepared(tmp_path)
    report=coverage.measure(corpus,TARGET,**export_args(options))
    with pytest.raises(ValueError,match='complete'):
        coverage.baseline(report,{})
    monkeypatch.setattr(coverage,'MAX_BYTES',1)
    report=coverage.measure(corpus,TARGET,**export_args(options))
    assert report['truncated'] and report['scanned_approved_rows']==0
    with pytest.raises(ValueError,match='complete'):
        coverage.baseline(report,TARGET)


def test_acoustic_matches_remain_provisional():
    obs=fixture()
    record={'source':{'rate':R},'candidate':{'start':0,'end':3*R},
            'observations':{**obs,'scope':[0,3*R]}}
    reviewed,provisional=coverage.clip_hits(record,{'transcript':'Different reviewed words'},TARGETS)
    assert reviewed==set()
    assert provisional=={'phone-a','rise-a'}


def test_existing_corpus_coverage_changes_priority():
    entries={'north':{'rise-a':TARGETS['rise-a'],'fall-a':TARGETS['fall-a']}}
    candidates=[row('1','north',['rise-a'],expiry=1),row('2','north',['fall-a'],expiry=2)]
    assert worklist.rank(candidates,entries)[0]['discovery_id']=='1'
    assert worklist.rank(candidates,entries,approved_counts={'north':{'rise-a':1}})[0]['discovery_id']=='2'


def test_corrupted_approved_pcm_fails_closed(tmp_path):
    corpus, _, key, options=prepared(tmp_path)
    with corpus.tx() as db:
        db.execute('UPDATE clips SET pcm=zeroblob(length(pcm)-1) WHERE id=?',(key,))
    with pytest.raises(ValueError,match='changed'):
        coverage.measure(corpus,TARGET,**export_args(options))
