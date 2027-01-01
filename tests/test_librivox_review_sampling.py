"""Coverage-aware feedback selection: synthetic chapter identities only."""
import pytest
from gobshite import librivox_review_sampling as sampling
from gobshite import licensed_speech_pending as cv


def chapter(i,reader):
    return {cv.row_hash([i,reader]):reader}


def test_rare_regions_and_mixed_readers_survive_recent_majority():
    rows=[chapter(0,'7315'),chapter(1,'6896'),chapter(2,'2262'),
          chapter(3,'4005'),chapter(4,'6292')]
    rows.extend(chapter(i,'2487') for i in range(5,50))
    indices,report=sampling.select(rows,budget=8)
    assert set(range(5))<=set(indices)
    assert report['selected_region_counts']['mixed-or-unknown']==2
    assert report['selected_region_counts']['wales']==1
    assert report['selected_region_counts']['yorkshire']==1
    assert sampling.select(rows,budget=8)==(indices,report)


def test_approved_shortfall_weights_without_outcome_information():
    rows=[chapter(i,'2487') for i in range(30)]
    rows+= [chapter(i,'7315') for i in range(30,60)]
    _,neutral=sampling.select(rows,budget=20)
    _,weighted=sampling.select(rows,budget=20,gaps={'wales':1})
    assert neutral['selected_region_counts']=={'south-west':10,'wales':10}
    assert weighted['selected_region_counts']['wales']>10
    assert weighted['regional_weights']['wales']==4
    assert weighted['training_authorized'] is False


def test_duplicate_chapters_do_not_displace_distinct_observations():
    shared=chapter(1,'2487')
    rows=[shared,shared.copy(),chapter(2,'2487'),chapter(3,'2487')]
    _,report=sampling.select(rows,budget=3)
    assert report['population_reader_counts']=={'2487':3}
    assert report['selected_reader_counts']=={'2487':3}
    with pytest.raises(ValueError,match='Conflicting sample chapter'):
        sampling.select([shared,{next(iter(shared)):'7315'}],budget=1)
