import pytest
from gobshite.corpus_index import import_slr83, slr83_rows
from gobshite.dataset import read_jsonl

DATA = b'EN1223,wem_12484_01873501110,"Example, with punctuation."\nEN1223,nom_01523_01471201148,"Example, with punctuation."\n'

def test_import_is_research_only(owned_tmp):
    index=owned_tmp/'index.csv'
    out=owned_tmp/'evidence.jsonl'
    index.write_bytes(DATA)
    with pytest.raises(PermissionError):
        import_slr83(index,out)
    result=import_slr83(index,out,acknowledge_license=True)
    assert result['utterances']==2 and result['distinct_scripts']==1
    assert result['pseudonymous_speakers']==2
    assert result['training_pairs_created']==0
    rows=read_jsonl(out)
    assert all(r['review']=='pending' and not r['training_eligible'] and r['dialect'] is None for r in rows)
    assert rows[0]['provenance']['source_family']==rows[1]['provenance']['source_family']
    assert rows[0]['provenance']['license']=='CC-BY-SA-4.0'
    with pytest.raises(FileExistsError):
        import_slr83(index,out,acknowledge_license=True)

def test_duplicate_and_invalid_records():
    assert len(list(slr83_rows(DATA+DATA)))==2
    with pytest.raises(ValueError,match='Conflicting'):
        list(slr83_rows(DATA+b'EN1223,wem_12484_01873501110,Changed.\n'))
    with pytest.raises(ValueError):
        list(slr83_rows(b'EN1223,unknown,Example.\n'))
