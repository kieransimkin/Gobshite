import hashlib
import json

import pytest

from gobshite.cli import build_parser
from gobshite.corpus_discovery import analyse, discover, read_evidence
from gobshite.dataset import read_jsonl, write_jsonl
from gobshite.spontaneous_corpus import CORPUS, RELEASE, URL
from gobshite.training_cli import run


def row(n, speaker, phrase, split='train'):
    return {'schema':'gobshite.corpus-evidence.v1','corpus':CORPUS,
            'utterance_id':str(n),'speaker_id':hashlib.sha256(speaker.encode()).hexdigest(),
            'transcript':phrase,'material_kind':'spontaneous-response',
            'official_split':split,'training_eligible':False,'dialect':None,
            'provenance':{'source_url':URL,'release':RELEASE,
                          'index_sha256':'a'*64,'source_family':CORPUS+':prompt:'+str(n)}}


def examples():
    return [row(1,'a','I couldnae see the muckle puzzle. Aye.'),
            row(2,'b','We couldnae solve the muckle puzzle. Aye.'),
            row(3,'a','They couldnae find the muckle puzzle. Aye.'),
            row(4,'a','A solitary secret expression.'),
            row(5,'a','A solitary secret expression.'),
            row(6,'a','A solitary secret expression.')]


def test_discovery_requires_cross_speaker_recurrence():
    leads,grammar,count=discover(examples(),min_speakers=2,min_clips=3)
    expressions={r['expression']:r for r in leads}
    assert expressions['muckle puzzle']['clips']==3
    assert expressions['muckle puzzle']['speaker_groups']==2
    assert expressions['muckle puzzle']['prompt_groups']==3
    assert 'solitary secret expression' not in expressions and 'aye' not in expressions
    assert 'see the muckle puzzle' not in expressions
    assert {x['pattern'] for x in grammar}=={'modal-negation'}
    assert count>0
    assert all(not r['training_eligible'] and r['dialect'] is None for r in leads+grammar)
    assert 'speaker_id' not in expressions['muckle puzzle']
    assert discover(list(reversed(examples())),min_speakers=2,min_clips=3)==(leads,grammar,count)


def test_analysis_refuses_holdout_and_preserves_original(owned_tmp):
    source=owned_tmp/'evidence.jsonl'
    write_jsonl(source,examples()+[row(7,'b','Holdout.',split='test')])
    with pytest.raises(ValueError,match='train research evidence'):
        analyse(source,owned_tmp/'bad')
    assert not (owned_tmp/'bad').exists()
    write_jsonl(source,examples(),overwrite=True)
    before=source.read_bytes()
    summary=analyse(source,owned_tmp/'analysis')
    assert summary['clips']==6 and summary['training_pairs_created']==0
    assert summary['neutral_generation'].startswith('blocked')
    assert read_jsonl(owned_tmp/'analysis'/'grammar-leads.jsonl')[0]['pattern']=='modal-negation'
    assert source.read_bytes()==before
    with pytest.raises(FileExistsError):
        analyse(source,owned_tmp/'analysis')


def test_conflicting_duplicate_rejected(owned_tmp):
    source=owned_tmp/'evidence.jsonl'
    write_jsonl(source,[row(1,'a','One.'),row(1,'a','Two.')])
    with pytest.raises(ValueError,match='Conflicting'):
        read_evidence(source)


def test_neutral_work_defaults_to_preview_and_submits_only_explicitly(capsys):
    class Client:
        def __init__(self):
            self.submitted=[]
        def geezer_request(self,method,path,query):
            assert method=='GET' and path=='/intake/pair-queue'
            return {'samples':[{'id':'a'*32,'revision':3,'dialect':'scouse'}],'next_after':None}
        def submit(self,operation,params,*,idempotency_key):
            assert operation=='geezer-propose-pairs'
            assert params=={'samples':[{'id':'a'*32,'revision':3}]}
            assert idempotency_key.startswith('regional-pair:')
            self.submitted.append(params)
            return {'id':'job'}
    client=Client()
    assert run(build_parser().parse_args(['training','neutral-work']),client=client)==0
    assert not client.submitted
    assert json.loads(capsys.readouterr().out)['samples']
    assert run(build_parser().parse_args(['training','neutral-work','--submit']),client=client)==0
    assert len(client.submitted)==1
    assert json.loads(capsys.readouterr().out)['submitted']['id']=='job'
