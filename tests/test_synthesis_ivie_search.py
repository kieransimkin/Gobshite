"""Synthetic public search discovery and bounded acquisition, no network."""
import hashlib
import io
import wave

import pytest

from gobshite import synthesis_ivie_search as search

RIGHTS='Synthetic fixtures only; no actual archive use.'


def page():
    return b'''<html>Your search has returned 3 matches.<table>
<tr><td><a href="audio/a.wav">a</a></td><td>Leeds</td><td>Leeds:f:1</td><td>n/a</td><td>f</td><td>sentence</td><td>n/a</td></tr>
<tr><td><a href="labels/a.pms">pms</a><a href="labels/a.transcript">transcript</a><a href="labels/a.f0">f0</a></td></tr>
<tr><td><a href="audio/b.wav">b</a></td><td>Leeds</td><td>Leeds:f:2</td><td>n/a</td><td>f</td><td>passage</td><td>n/a</td></tr>
<tr><td><a href="labels/b.pms">pms</a><a href="https://evil.example/labels/b.transcript">transcript</a></td></tr>
<tr><td><a href="audio/c.wav">c</a></td><td>Leeds</td><td>Leeds:f:3</td><td>n/a</td><td>f</td><td>retold</td><td>n/a</td></tr>
<tr><td><a href="labels/other.pms">pms</a></td></tr></table></html>'''


def audio():
    stream=io.BytesIO()
    with wave.open(stream,'wb') as out:
        out.setparams((1,2,16000,48000,'NONE','not compressed'))
        out.writeframes(bytes(96000))
    return stream.getvalue()


def reader(calls,fail=None):
    def read(url,limit):
        calls.append(url)
        if url==search.SEARCH:
            return page()
        if fail and url.endswith(fail):
            raise OSError('unavailable')
        return audio() if url.endswith('.wav') else b'nfields 1\n#\n0.5 100 P\n'
    return read


def acquire(root,read,**kwargs):
    return search.acquire(root,rights_evidence=RIGHTS,terms_acknowledged=True,
                          read=read,pause=lambda _:None,**kwargs)


def test_discover_only_published_links():
    a,b,c=search.discover(page())
    assert a['style']=='sentences'
    assert set(a['assets'])=={'wav','pms','transcript','f0'}
    assert set(b['assets'])=={'wav','pms'}
    assert set(c['assets'])=={'wav'}


def test_acquire_preserves_native_audio_and_provenance(tmp_path):
    calls=[]
    result=acquire(tmp_path,reader(calls),max_recordings=1)
    assert result['eligible_recordings']==2 and result['next_offset']==1
    row,=result['records']
    assert row['status']=='needs-independent-timed-orthography'
    assert row['assets']['wav']['sha256']==hashlib.sha256(audio()).hexdigest()
    assert row['assets']['wav']['rate']==16000
    assert (tmp_path/'a.wav').read_bytes()==audio()
    assert (tmp_path/'IVIE-TERMS.txt').is_file()
    assert len(list(tmp_path.glob('acquisition-*.json')))==1
    assert not result['training_authorized']
    assert all(url.startswith(search.BASE) for url in calls)
    assert not (tmp_path/'a.ort').exists()


def test_http_failure_stops_before_later_recordings(tmp_path):
    calls=[]
    result=acquire(tmp_path,reader(calls,fail='a.pms'))
    assert result['stopped']=='OSError'
    assert result['next_offset']==0
    assert result['records'][0]['status']=='incomplete'
    assert not any('b.wav' in url for url in calls)
    assert (tmp_path/'a.wav').exists()


def test_resume_requires_pin_and_refuses_changed_catalogue(tmp_path):
    calls=[]
    with pytest.raises(ValueError,match='original catalogue pin'):
        acquire(tmp_path,reader(calls),offset=1)
    assert not calls
    with pytest.raises(ValueError,match='Catalogue changed'):
        acquire(tmp_path,reader(calls),offset=1,catalogue_sha256='0'*64)
    result=acquire(tmp_path,reader(calls),offset=1,
                   catalogue_sha256=hashlib.sha256(page()).hexdigest())
    assert [r['recording_id'] for r in result['records']]==['b']


def test_never_overwrite_local_different_asset(tmp_path):
    (tmp_path/'a.wav').write_bytes(b'original')
    result=acquire(tmp_path,reader([]))
    assert result['stopped']=='ValueError'
    assert (tmp_path/'a.wav').read_bytes()==b'original'


def test_terms_and_scope_require_explicit_acknowledgement(tmp_path):
    calls=[]
    with pytest.raises(ValueError,match='terms'):
        search.acquire(tmp_path,rights_evidence=RIGHTS,terms_acknowledged=False,read=reader(calls))
    assert not calls
    with pytest.raises(ValueError,match='region'):
        acquire(tmp_path,reader(calls),regions=['unknown'])
    assert not calls


@pytest.mark.parametrize('url',[
    'https://evil.example/files/apps/IViE/audio/a.wav',
    'http://www.phon.ox.ac.uk/files/apps/IViE/audio/a.wav',
    search.BASE+'audio/../labels/a.pms',
    search.BASE+'audio/a.wav?token=1',
    search.BASE+'labels/a.php',
])
def test_nonpublished_url_shapes_rejected(url):
    assert search.asset_key(url) is None
    with pytest.raises(ValueError,match='non-IViE'):
        search.fetch(url,100)


def receipt_name(root):
    return next(root.glob('acquisition-*.json')).name


def test_resume_partial_reuses_verified_audio_and_frozen_catalogue(tmp_path):
    acquire(tmp_path,reader([],fail='a.pms'))
    name=receipt_name(tmp_path)
    calls=[]
    result=acquire(tmp_path,reader(calls),resume_receipt=name,max_recordings=1)
    assert search.SEARCH not in calls
    assert not any(url.endswith('.wav') for url in calls)
    assert result['reused_assets']==1
    assert result['next_offset']==1 and result['stopped'] is None
    assert result['records'][0]['assets']['wav']['sha256']==hashlib.sha256(audio()).hexdigest()


def test_resume_completed_batch_starts_at_next_recording(tmp_path):
    acquire(tmp_path,reader([]),max_recordings=1)
    calls=[]
    result=acquire(tmp_path,reader(calls),resume_receipt=receipt_name(tmp_path))
    assert [r['recording_id'] for r in result['records']]==['b']
    assert search.SEARCH not in calls
    assert result['next_offset']==2


def test_resume_refuses_changed_assets(tmp_path):
    acquire(tmp_path,reader([],fail='a.pms'))
    (tmp_path/'a.wav').write_bytes(b'changed')
    calls=[]
    with pytest.raises(ValueError,match='asset missing or changed'):
        acquire(tmp_path,reader(calls),resume_receipt=receipt_name(tmp_path))
    assert not calls


def test_resume_binds_filters_and_frozen_catalogue(tmp_path):
    acquire(tmp_path,reader([]),max_recordings=1,regions=['leeds'])
    name=receipt_name(tmp_path)
    calls=[]
    with pytest.raises(ValueError,match='scope'):
        acquire(tmp_path,reader(calls),resume_receipt=name)
    next(tmp_path.glob('catalogue-*.html')).write_bytes(b'changed')
    with pytest.raises(ValueError,match='catalogue missing or changed'):
        acquire(tmp_path,reader(calls),resume_receipt=name,regions=['leeds'])
    assert not calls


def test_resume_refuses_changed_receipt_and_path_escape(tmp_path):
    acquire(tmp_path,reader([]),max_recordings=1)
    name=receipt_name(tmp_path)
    (tmp_path/name).write_bytes(b'changed')
    calls=[]
    with pytest.raises(ValueError,match='receipt missing or changed'):
        acquire(tmp_path,reader(calls),resume_receipt=name)
    with pytest.raises(ValueError,match='receipt basename'):
        acquire(tmp_path,reader(calls),resume_receipt='../'+name)
    assert not calls
