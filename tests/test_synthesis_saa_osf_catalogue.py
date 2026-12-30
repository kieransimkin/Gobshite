"""Synthetic listing fixtures, no publisher or participant data."""
import pytest

from gobshite import synthesis_saa_osf_catalogue as cat
from gobshite import synthesis_saa_osf_metadata as meta
from gobshite import synthesis_qualification as q
from gobshite import synthesis_saa_osf as osf


def file(ident, name, project='e2j5y'):
    return {'id': ident, 'type': 'files',
            'attributes': {'kind':'file', 'provider':'osfstorage', 'path':'/'+ident,
                           'name':name},
            'links': {'download':'https://files.osf.io/v1/resources/'+project+
                      '/providers/osfstorage/'+ident}}


def folder(ident):
    return {'id':ident, 'type':'files', 'attributes':{
        'kind':'folder', 'provider':'osfstorage', 'path':'/'+ident+'/'}}


def page(rows, next_link=None):
    return {'data':rows, 'links':{'next':next_link}}


def test_pagination_and_folder_traversal(tmp_path):
    root = cat.listing('e2j5y')
    child = cat.listing('e2j5y', 'f'*24)
    responses = {
        root:page([file('1'*24,'first.flac'), folder('f'*24)], root+'?page=2'),
        root+'?page=2':page([file('2'*24,'second.flac'), file('3'*24,'notes.pdf')]),
        child:page([file('4'*24,'third.flac')])}
    calls = []
    def lookup(url, **kwargs):
        calls.append(url)
        return responses[url]
    result = cat.build('e2j5y', tmp_path/'catalogue', lookup=lookup)
    assert calls == [root, root+'?page=2', child]
    assert result['traversal_complete']
    assert result['candidate_count'] == 3
    assert result['excluded_counts']['other-format'] == 1
    assert {r['file_id'] for r in result['candidates']} == {'1'*24,'2'*24,'4'*24}
    assert not result['training_authorized']
    assert (tmp_path/'catalogue/catalogue.json').is_file()


@pytest.mark.parametrize('link', [
    'https://other.example/v2/nodes/e2j5y/files/osfstorage/?page=2',
    'https://api.osf.io/v2/nodes/yh23d/files/osfstorage/?page=2',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?page=1',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?page=2&token=secret',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?page=2&page=2',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?page=2&format=html',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?page=2&format=',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?page=02',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?page=3',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?format=json',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?page=2&format=json&format=jsonapi',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?page=2&page%5Bsize%5D=100',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?page=2#fragment',
    'https://api.osf.io/v2/nodes/e2j5y/files/osfstorage/?page=2\n',
])
def test_reject_untrusted_pagination(link):
    calls = []
    def lookup(url, **kwargs):
        calls.append(url)
        return page([], link)
    result = cat.catalogue('e2j5y', lookup=lookup)
    assert calls == [cat.listing('e2j5y')]
    assert result['stop_reason'] == 'invalid-pagination'
    assert not result['traversal_complete']


def test_budget_duplicates_and_wrong_project():
    root = cat.listing('e2j5y')
    def lookup(url, **kwargs):
        return page([file('1'*24,'a.flac'), file('1'*24,'a.flac'),
                     file('2'*24,'b.flac','yh23d'), folder('f'*24)], root+'?page=2')
    result = cat.catalogue('e2j5y', pages=1, depth=0, lookup=lookup)
    assert result['candidate_count'] == 1
    assert result['stop_reason'] == 'page-budget'
    assert result['excluded_counts']['invalid-entry'] == 1
    assert result['excluded_counts']['repeated-file'] == 1
    assert result['excluded_counts']['folder-depth-limit'] == 1
    assert not result['traversal_complete']


def test_network_failure_keeps_completed_pages():
    root = cat.listing('e2j5y')
    def lookup(url, **kwargs):
        if url == root:
            return page([file('1'*24,'a.flac')], root+'?page=2')
        raise osf.Rejected('metadata-network-error')
    result = cat.catalogue('e2j5y', lookup=lookup)
    assert result['candidate_count'] == 1
    assert result['stop_reason'] == 'metadata-network-error'
    assert not result['traversal_complete']


def test_choice_requires_explicit_group_and_partial_acknowledgement():
    a = cat.catalogue('e2j5y', lookup=lambda *args, **kw:page([file('1'*24,'a.flac')]))
    b = cat.catalogue('yh23d', depth=0, lookup=lambda *args, **kw:page([
        file('2'*24,'a.txt','yh23d'), folder('f'*24)]))
    choice = {'schema':cat.CHOICE, 'catalogue_sha256s':[q.digest(a),q.digest(b)],
              'accept_partial_catalogues':False,
              'rights_acknowledgement':'Synthetic metadata fixture; no training permission.',
              'items':[{'id':'fixture-a','source_group_sha256':'a'*64,
                        'audio_id':'1'*24,'transcription_id':'2'*24}]}
    with pytest.raises(ValueError, match='partial catalogue'):
        cat.selection([a,b], choice, choice_pin=q.digest(choice))
    choice['accept_partial_catalogues'] = True
    request = cat.selection([a,b], choice, choice_pin=q.digest(choice))
    assert request['schema'] == meta.REQUEST
    assert request['items'][0]['audio']['name'] == 'a.flac'
    assert request['items'][0]['transcription']['name'] == 'a.txt'
    choice['items'][0]['audio_id'] = '3'*24
    with pytest.raises(ValueError, match='absent'):
        cat.selection([a,b], choice, choice_pin=q.digest(choice))


@pytest.mark.parametrize('representation', ['json', 'jsonapi'])
def test_documented_json_pagination_selector(representation):
    root = cat.listing('e2j5y')
    link = root + '?format=' + representation + '&page=2'
    canonical = root + '?page=2&format=' + representation
    calls = []
    def lookup(url, **kwargs):
        calls.append(url)
        if url == root:
            return page([file('1'*24,'first.flac')], link)
        assert url == canonical
        return page([file('2'*24,'second.flac')])
    result = cat.catalogue('e2j5y', lookup=lookup)
    assert calls == [root, canonical]
    assert result['traversal_complete']
    assert result['candidate_count'] == 2
