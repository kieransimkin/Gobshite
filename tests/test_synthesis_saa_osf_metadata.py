"""Metadata API fixtures only: no live archive or participant records."""
import copy
import io
import json

import pytest

from gobshite import synthesis_saa_osf_metadata as m
from gobshite import synthesis_saa_osf as osf
from gobshite import synthesis_qualification as q


def request():
    return {'schema': m.REQUEST,
            'rights_acknowledgement': 'Synthetic fixture; no permission to train or publish.',
            'items': [{'id': 'fixture-a', 'source_group_sha256': 'a'*64,
                       'audio': {'format': 'flac', 'file_id': '1'*24, 'name': 'fixture.flac'},
                       'transcription': {'format': 'txt', 'file_id': '2'*24, 'name': 'fixture.txt'}},
                      {'id': 'fixture-b', 'source_group_sha256': 'b'*64,
                       'audio': {'format': 'mp3', 'file_id': '3'*24, 'name': 'fixture-b.mp3'},
                       'transcription': None}]}


def response(spec, **kwargs):
    ident = spec['file_id']
    return {'data': {'type': 'files', 'id': ident,
                     'attributes': {'kind': 'file', 'provider': 'osfstorage',
                                    'path': '/' + ident, 'name': spec['name'],
                                    'current_version': 2, 'size': 100,
                                    'extra': {'hashes': {'sha256': 'd'*64}}},
                     'links': {'download': 'https://files.osf.io/v1/resources/'
                               + osf.PROJECTS[spec['format']] + '/providers/osfstorage/' + ident}}}


def test_resolve_acquisition_contract(tmp_path):
    doc = request()
    out = tmp_path / 'metadata'
    result = m.build(doc, out, request_pin=q.digest(doc), lookup=response)
    assert result['selection_ready']
    assert result['resolved_count'] == 2
    selection = json.loads((out/'selection.json').read_text())
    assert result['selection_sha256'] == q.digest(selection)
    assert len(osf.validate(selection)) == 2
    assert selection['items'][0]['audio']['version'] == 2
    assert selection['items'][0]['audio']['sha256'] == 'd'*64
    assert selection['items'][0]['audio']['project'] == 'e2j5y'
    assert selection['items'][1]['audio']['project'] == 'yh23d'
    assert selection['items'][1]['transcription'] is None
    assert not result['rights_verified'] and not result['training_authorized']
    with pytest.raises(ValueError, match='new private'):
        m.build(doc, out, request_pin=q.digest(doc), lookup=response)


@pytest.mark.parametrize('change', [
    lambda d: d['data']['links'].update(download='https://other.example/file'),
    lambda d: d['data']['attributes'].update(current_version=True),
    lambda d: d['data']['attributes'].update(name='unrequested.flac'),
    lambda d: d['data']['attributes']['extra']['hashes'].pop('sha256'),
    lambda d: d['data']['attributes'].update(kind='folder'),
    lambda d: d['data'].update(id='0'*24),
])
def test_metadata_identity_or_pin_mismatch(change):
    spec = request()['items'][0]['audio']
    doc = response(spec)
    change(doc)
    with pytest.raises(osf.Rejected, match='identity-or-pin'):
        m.resolve(spec, doc)


def test_no_partial_selection(tmp_path):
    doc = request()
    def lookup(spec, **kwargs):
        if spec['format'] == 'txt':
            raise osf.Rejected('metadata-network-error')
        return response(spec)
    out = tmp_path/'incomplete'
    report = m.build(doc, out, request_pin=q.digest(doc), lookup=lookup)
    assert report['resolved_count'] == 1
    assert not report['selection_ready']
    assert not (out/'selection.json').exists()
    assert report['status_counts'] == {'metadata-network-error': 1, 'resolved': 1}


def test_bad_request_rejected_before_lookup(tmp_path):
    doc = request()
    def lookup(*args, **kwargs):
        pytest.fail('Network lookup must not occur')
    with pytest.raises(ValueError, match='pinned'):
        m.build(doc, tmp_path/'out', request_pin='0'*64, lookup=lookup)
    doc['items'][1]['audio']['file_id'] = doc['items'][0]['audio']['file_id']
    with pytest.raises(ValueError, match='Repeated storage'):
        m.build(doc, tmp_path/'out', request_pin=q.digest(doc), lookup=lookup)


class Response(io.BytesIO):
    status = 200
    def __init__(self, raw, url, content_type):
        super().__init__(raw)
        self.url = url
        self.headers = {'Content-Type': content_type}
    def geturl(self):
        return self.url


class Opener:
    def __init__(self, raw, content_type='application/vnd.api+json', redirected=False):
        self.raw, self.content_type, self.redirected = raw, content_type, redirected
    def open(self, req, timeout):
        assert req.get_method() == 'GET'
        assert req.full_url.startswith('https://api.osf.io/v2/files/')
        return Response(self.raw, 'https://elsewhere.example/' if self.redirected else req.full_url,
                        self.content_type)


def test_metadata_transport_accepts_json_only():
    spec = request()['items'][0]['audio']
    raw = json.dumps(response(spec)).encode()
    assert m.fetch(spec, opener=Opener(raw)) == response(spec)
    for opener, reason in (
        (Opener(raw, content_type='audio/flac'), 'unexpected-metadata'),
        (Opener(raw, redirected=True), 'unexpected-metadata'),
        (Opener(b'x'*(m.MAX_RESPONSE+1)), 'metadata-byte-budget'),
        (Opener(b'{"data":{},"data":{}}'), 'invalid-metadata-json'),
    ):
        with pytest.raises(osf.Rejected, match=reason):
            m.fetch(spec, opener=opener)
