import json
import pytest

from gobshite.corpus_contrast import compare, counts, contrast, reference_rows
from gobshite.corpus_index import import_slr83
from gobshite.dataset import read_jsonl, write_jsonl
from test_corpus_discovery import row


def reference(root):
    source = root / 'slr83.csv'
    source.write_text(
        'EN1,nom_01523_01471201148,The puzzle is difficult.\n'
        'EN1,wem_12484_01873501110,The puzzle is difficult.\n'
        'EN2,nom_01523_01471201149,The puzzle is difficult.\n'
        'EN3,nom_01523_01471201150,We could not solve the puzzle.\n',
        encoding='utf-8')
    path = root / 'reference.jsonl'
    import_slr83(source, path, acknowledge_license=True)
    return path


def test_reference_collapses_repeat_scripts_and_text(owned_tmp):
    path = reference(owned_tmp)
    texts, meta = reference_rows(path)
    assert meta['inventory_utterances'] == 4
    assert meta['script_ids'] == 3
    assert meta['distinct_normalized_texts'] == 2
    assert len(texts) == 2
    before = set(texts)
    write_jsonl(path, reversed(read_jsonl(path)), overwrite=True)
    assert set(reference_rows(path)[0]) == before


def test_order_specific_exposure_and_no_cross_sentence_matching():
    a,p,n = counts(['Muckle puzzle. Muckle puzzle.'], {('muckle','puzzle'), ('puzzle','muckle')})
    assert a[('muckle','puzzle')] == 2
    assert a[('puzzle','muckle')] == 0
    assert n[1] == 4 and n[2] == 2 and n[3] == 0
    result = contrast(2,0,2,20)
    assert result['target_per_million'] == 1000000
    assert result['reference_count'] == 0 and result['absent_in_reference']
    assert result['smoothed_log2_rate_ratio'] > 0
    assert contrast(0,0,0,1) is None


def test_contrast_is_research_only_and_preserves_inputs(owned_tmp):
    ref = reference(owned_tmp)
    target = owned_tmp / 'scots.jsonl'
    write_jsonl(target, [row(i,s,'I couldnae solve the muckle puzzle. Aye.')
                         for i,s in [(1,'a'),(2,'b'),(3,'c')]])
    originals = (ref.read_bytes(),target.read_bytes())
    out = owned_tmp/'comparison'
    summary = compare(target,ref,out)
    assert summary['target_clips']==3
    assert summary['reference']['distinct_normalized_texts']==2
    assert summary['training_pairs_created']==0
    leads={r['expression']:r for r in read_jsonl(out/'contrastive-expressions.jsonl')}
    assert leads['muckle puzzle']['target_count']==3
    assert leads['muckle puzzle']['reference_count']==0
    assert leads['muckle puzzle']['training_eligible'] is False
    assert leads['muckle puzzle']['dialect'] is None
    assert read_jsonl(out/'grammar-contrast.jsonl')[0]['pattern']=='modal-negation'
    assert (ref.read_bytes(),target.read_bytes())==originals
    with pytest.raises(FileExistsError):
        compare(target,ref,out)


def test_holdout_and_conflicting_reference_rejected(owned_tmp):
    ref = reference(owned_tmp)
    target = owned_tmp/'scots.jsonl'
    write_jsonl(target,[row(1,'a','Holdout.',split='test')])
    with pytest.raises(ValueError,match='train research evidence'):
        compare(target,ref,owned_tmp/'bad')
    rows=read_jsonl(ref)
    write_jsonl(ref,rows+[{**rows[0],'transcript':'Different.'}],overwrite=True)
    with pytest.raises(ValueError,match='Conflicting'):
        reference_rows(ref)
