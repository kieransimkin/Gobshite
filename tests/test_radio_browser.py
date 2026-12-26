from gobshite.radio_browser import discover

def station(**overrides):
    return {**{'stationuuid':'12345678-1234-1234-1234-123456789abc',
              'name':'RadioReverb','countrycode':'GB','lastcheckok':1,
              'homepage':'https://example.org/','url_resolved':'https://example.org/live.mp3',
              'codec':'MP3','hls':0,'tags':'community,local'},**overrides}

def test_search_is_discovery_only():
    def request(params):
        assert params['countrycode']=='GB' and params['name']=='RadioReverb'
        return [station(),station(stationuuid='bad'),
                station(stationuuid='12345678-1234-1234-1234-123456789abd',lastcheckok=0),
                station(stationuuid='12345678-1234-1234-1234-123456789abe',countrycode='IE'),
                station(stationuuid='12345678-1234-1234-1234-123456789abf',url_resolved='https://example.org/live?token=x')]
    result=discover(name='RadioReverb',requester=request)
    assert len(result['stations'])==1
    row=result['stations'][0]
    assert row['direct_capture_candidate']
    assert 'radioreverb' in row['catalogue_matches']
    assert row['local_production']=='unverified' and row['recording_permission']=='unverified'
    assert not row['accent_confirmed'] and not row['training_eligible']

def test_default_community_search_and_hls():
    def request(params):
        assert params['tag']=='community'
        return [station(hls=1)]
    assert not discover(requester=request)['stations'][0]['direct_capture_candidate']
