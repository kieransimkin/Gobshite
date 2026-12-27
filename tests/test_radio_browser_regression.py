from gobshite.radio_browser import catalogue_name, discover


def test_catalogue_name_removes_only_archive_suffix():
    assert catalogue_name({'name': 'Florrie Radio VIDEO ARCHIVE'}) == 'Florrie Radio'
    assert catalogue_name({'name': 'Radio Archive FM'}) == 'Radio Archive FM'


def test_confirmed_studio_queries_and_filters(monkeypatch):
    from gobshite import radio_browser
    evidence = {'studio_address': 'Fixture address', 'references': ['fixture']}
    def catalogue(dialect=None, *, confirmed_studios=False):
        assert dialect == 'scouse' and confirmed_studios
        return [{'id': 'fixture', 'name': 'Fixture Radio archive',
                 'candidate_dialects': ['scouse'], 'local_studio': evidence}]
    monkeypatch.setattr(radio_browser, 'stations', catalogue)
    calls = []
    def lookup(params):
        calls.append(params)
        base = {'countrycode': 'GB', 'lastcheckok': 1, 'codec': 'MP3', 'hls': 0,
                'url_resolved': 'https://example.org/live.mp3'}
        return [dict(base, name='Fixture Radio', stationuuid='12345678-1234-1234-1234-123456789abc'),
                dict(base, name='Unmatched Radio', stationuuid='12345678-1234-1234-1234-123456789abd')]
    result = discover(dialect='scouse', confirmed_studios=True, requester=lookup)
    assert [p['name'] for p in calls] == ['Fixture Radio']
    assert result['examined'] == 2
    assert len(result['stations']) == 1
    row = result['stations'][0]
    assert row['catalogue_matches'] == ['fixture']
    assert row['studio_evidence'] == [{'source_id': 'fixture', **evidence}]
    assert row['local_production'] == 'programme-review-required'
    assert row['recording_permission'] == 'unverified'
    assert not row['accent_confirmed'] and not row['training_eligible']


def test_no_confirmed_studios_never_queries_directory(monkeypatch):
    from gobshite import radio_browser
    monkeypatch.setattr(radio_browser, 'stations', lambda *args, **kwargs: [])
    def forbidden(params):
        raise AssertionError('Unexpected directory request')
    result = discover(confirmed_studios=True, requester=forbidden)
    assert result['stations'] == [] and result['queries'] == 0
