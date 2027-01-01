"""Synthetic catalogue indexing benchmark contract, not a latency threshold."""
from gobshite import librivox_review_catalogue as catalogue


def test_cold_and_warm_catalogue_benchmark():
    report=catalogue.benchmark(cohorts=3,excerpts=4,repeats=2)
    assert report['eligible_excerpts']==6
    assert report['cache_bytes']>0 and report['training_authorized'] is False
    cold,*warm=report['measurements']
    assert cold['phase']=='cold' and cold['misses']==3 and cold['hits']==0
    assert all(r['phase']=='warm' and r['hits']==3 and r['misses']==0
               and r['metadata_bytes']==cold['metadata_bytes'] for r in warm)
    assert all(r['elapsed_seconds']>=0 and r['invalid_shards']==0
               for r in report['measurements'])
