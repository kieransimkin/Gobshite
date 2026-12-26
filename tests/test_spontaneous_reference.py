import pytest

from gobshite.corpus_contrast import balanced_rates, compare
from gobshite.corpus_discovery import read_evidence
from gobshite.dataset import read_jsonl, write_jsonl
from gobshite.spontaneous_corpus import import_english, load_index, ENGLISH_CORPUS
from test_spontaneous_corpus import row as tsv_row, write_index
from test_corpus_discovery import row


def english_row(*args, **kwargs):
    r=tsv_row(*args, **kwargs)
    r[6]='English'
    return r


def test_english_reference_excludes_holdouts_and_namespaces_speakers(owned_tmp):
    index=owned_tmp/'english.tsv'
    write_index(index,[english_row(1,'train','A small puzzle.'),
                       english_row(2,'dev','Holdout text.'),
                       english_row(3,'test','Another holdout.'),
                       english_row(4,'train','Unvalidated.',votes=0)])
    out=owned_tmp/'english'
    with pytest.raises(PermissionError):
        import_english(index,out)
    report=import_english(index,out,acknowledge_license=True)
    assert report['imported_train_clips']==1
    assert report['holdout_transcripts_exported']==0
    rows,_=read_evidence(out/'evidence.jsonl',language='english')
    assert rows[0]['corpus']==ENGLISH_CORPUS
    assert rows[0]['dialect'] is None and not rows[0]['training_eligible']
    assert 'Holdout text' not in (out/'evidence.jsonl').read_text()
    with pytest.raises(ValueError):
        read_evidence(out/'evidence.jsonl')
    scots=owned_tmp/'scots.tsv'
    write_index(scots,[tsv_row(1,'train','Aye.')])
    assert load_index(scots)[0][0]['speaker_id']!=rows[0]['speaker_id']


def test_balancing_counts_zero_matches_and_ignores_zero_exposure():
    rows=[row(1,'a','Aye aye aye aye.'),row(2,'b','No.')]
    phrases,_,groups=balanced_rates(rows,{('aye',),('aye','aye')})
    assert phrases[('aye',)]==500000
    assert phrases[('aye','aye')]==1000000
    assert groups[1]==2 and groups[2]==1


def test_spontaneous_contrast(owned_tmp):
    index=owned_tmp/'english.tsv'
    write_index(index,[english_row(1,'train','This is a small puzzle.'),
                       english_row(2,'train','We like puzzles.',speaker='b')])
    ref=owned_tmp/'reference'
    import_english(index,ref,acknowledge_license=True)
    target=owned_tmp/'scots.jsonl'
    write_jsonl(target,[row(i,s,'I couldnae solve the muckle puzzle. Aye.')
                         for i,s in [(1,'a'),(2,'b'),(3,'c')]])
    out=owned_tmp/'contrast'
    report=compare(target,ref/'evidence.jsonl',out,reference_kind='spontaneous')
    assert report['reference_kind']=='spontaneous'
    assert report['reference']['reference_clips']==2
    assert report['balanced_group_exposure']['speaker']['reference'][1]==2
    leads={r['expression']:r for r in read_jsonl(out/'contrastive-expressions.jsonl')}
    assert leads['muckle puzzle']['speaker_balanced_reference_per_million']==0
    assert leads['muckle puzzle']['prompt_balanced_target_per_million']>0
    assert not leads['muckle puzzle']['training_eligible']
    with pytest.raises(ValueError):
        compare(target,target,owned_tmp/'wrong',reference_kind='spontaneous')
