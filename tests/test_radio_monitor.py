import pytest
from gobshite.radio_capture import stations
from gobshite.radio_monitor import validate_score
from gobshite.radio_browser import discover

def test_documented_studios_are_separate_from_catalogue_leads():
    rows=stations(confirmed_studios=True)
    assert len(rows)==15
    assert all(r['local_studio']['studio_address'] and r['local_studio']['references'] for r in rows)
    assert all(r['training_rights']=='unverified' for r in rows)
    ids={r['id'] for r in stations('scouse',confirmed_studios=True)}
    assert {'florrie-radio','liverpool-community-radio'}<=ids
    assert 'radioreverb' not in {r['id'] for r in rows}

def test_directory_studio_filter():
    def lookup(p):
        return [{'stationuuid':'12345678-1234-1234-1234-123456789abc',
                 'name':'Florrie Radio','countrycode':'GB','lastcheckok':1,
                 'url_resolved':'https://example.org/stream','codec':'MP3','hls':0}]
    out=discover(name='Florrie Radio',confirmed_studios=True,requester=lookup)
    row=out['stations'][0]
    assert row['studio_evidence'][0]['source_id']=='florrie-radio'
    assert row['local_production']=='programme-review-required'
    assert not row['accent_confirmed'] and not row['training_eligible']

def test_classifier_requires_target_and_finite_scores():
    record={'dialect':'scouse','speech_score':.95,'accent_score':.91,
            'model_id':'fixture','model_revision':'fixture-revision'}
    assert validate_score(record,'scouse')==record
    for changed in ({'accent_score':float('nan')},{'speech_score':True},
                    {'dialect':'geordie'},{'model_revision':''}):
        with pytest.raises(ValueError):
            validate_score({**record,**changed},'scouse')
