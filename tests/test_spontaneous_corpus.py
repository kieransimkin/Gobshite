import csv
import pytest
from gobshite.spontaneous_corpus import import_scots, load_index
from gobshite.dataset import read_jsonl

FIELDS = ['client_id','audio_id','duration_ms','prompt_id','transcription','votes','language','split','quality_tags','age','gender']
def row(id, split, transcript, speaker='fixture-a', votes=2):
    return [speaker,id,10000,1,transcript,votes,'Scots',split,'','unused','unused']
def write_index(path, rows):
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.writer(f,delimiter='\t')
        w.writerow(FIELDS)
        w.writerows(rows)

def test_only_train_and_no_raw_identity(owned_tmp):
    index=owned_tmp/'source.tsv'
    write_index(index,[row(1,'train','Aye, aye, the weans are wee.'),row(2,'train','Aye, no bother.', 'fixture-b'),
                       row(3,'dev','Dreich secret fixture'),row(4,'test','Dinna secret fixture'),
                       row(5,'',''),row(6,'train','Ken.',votes=0)])
    output=owned_tmp/'local'
    with pytest.raises(PermissionError):
        import_scots(index,output)
    report=import_scots(index,output,acknowledge_license=True)
    assert report['imported_train_clips']==2 and report['training_pairs_created']==0
    rows=read_jsonl(output/'evidence.jsonl')
    assert all(r['official_split']=='train' and r['dialect'] is None and not r['training_eligible'] for r in rows)
    assert 'secret fixture' not in (output/'evidence.jsonl').read_text()
    assert 'fixture-a' not in (output/'evidence.jsonl').read_text()
    leads={r['expression']:r for r in read_jsonl(output/'expression-leads.jsonl')}
    assert leads['aye']['occurrences']==3 and leads['aye']['speakers']==2
    assert 'dreich' not in leads and 'ken' not in leads
    assert leads['no bother']['occurrences']==1
    assert 'transcript' not in leads['aye']
    with pytest.raises(FileExistsError):
        import_scots(index,output,acknowledge_license=True)

def test_conflicting_split_is_rejected(owned_tmp):
    index=owned_tmp/'source.tsv'
    write_index(index,[row(1,'train','Aye.'),row(1,'test','Aye.')])
    with pytest.raises(ValueError,match='Conflicting'):
        load_index(index)
