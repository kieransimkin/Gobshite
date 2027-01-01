"""Synthetic HTML catalogue and local WAV/tier mapping fixtures."""
import hashlib

import pytest

from gobshite import synthesis_ivie_catalogue as cat
from gobshite import synthesis_ivie_preflight as pre
from gobshite import synthesis_prominence_benchmark as bench
from gobshite import synthesis_ivie_import as ivie
from test_synthesis_ivie_preflight import native_fixture

SUFFIXES=dict(wav='.wav',orthographic='.ort',prominence='.pms')


def page(rows, count=None):
    # Separate metadata and annotation rows, with nested table and optional links.
    lines=[]
    for ident,region,primary,secondary,style in rows:
        lines.append(f'<tr><td><a href="unused">{ident}</a></td><td></td>'
                     f'<td>{region}</td><td>{primary}</td><td>{secondary}</td>'
                     f'<td>f</td><td>{style}</td><td>n/a</td>'
                     '<td><table><tr><td>pms</td><td>transcript</td></tr></table></td></tr>')
        lines.append('<tr><td>-</td><td>-</td></tr>')
    return (f'<html>Your search has returned <b>{len(rows) if count is None else count}</b>'
            ' matches.<table>'+''.join(lines)+'</table></html>').encode()


def row(ident='sample',primary='Leeds:f:1',secondary='n/a',style='passage'):
    return ident,'Leeds',primary,secondary,style


def mapping(root,raw,**kwargs):
    options=dict(catalogue_sha256=hashlib.sha256(raw).hexdigest(),suffixes=SUFFIXES,
                 rights_evidence='Synthetic fixtures only; no actual archive use.',
                 terms_acknowledged=True)
    return cat.map_local(root,raw,**{**options,**kwargs})


def rename_fixture(root):
    native_fixture(root)
    (root/'words.lab').rename(root/'sample.ort')
    (root/'prom.lab').rename(root/'sample.pms')


def test_catalogue_participant_groups_are_stable_across_searches():
    first=row()
    second=row('paired','Leeds:f:2','Leeds:f:1','map task')
    rows=cat.catalogue(page([first,second]))
    pair,single=rows
    assert pair['style']=='map-task'
    assert single['speaker_group_sha256'] in pair['participant_group_sha256s']
    assert len(pair['participant_group_sha256s'])==2
    assert cat.catalogue(page([first]))==[single]
    assert 'Leeds:f:1' not in repr(rows)


@pytest.mark.parametrize('rows,count,reason',[
    ([row()],2,'count differs'),
    ([row(),row('SAMPLE')],2,'duplicate'),
    ([row(style='unexpected')],1,'metadata'),
    ([row(style='map task')],1,'secondary participant'),
    ([row(primary='London:f:1')],1,'region differs'),
])
def test_catalogue_refuses_unrecognized_or_incomplete_metadata(rows,count,reason):
    with pytest.raises(ValueError,match=reason):
        cat.catalogue(page(rows,count))


def test_exact_local_mapping_feeds_existing_preflight(tmp_path):
    rename_fixture(tmp_path)
    (tmp_path/'sample.ort').rename(tmp_path/'sample.ORT')
    result=mapping(tmp_path,page([row(),row('absent')]))
    assert result['catalogue_recordings']==2
    assert result['status_counts']=={'mapped':1,'missing-assets':1}
    batch,=result['inventory_batches']
    report=pre.audit(tmp_path,batch,inventory_sha256=bench.digest(batch))
    assert report['status_counts']=={'needs-independent-word-review':1}
    assert report['recordings'][0]['clock']['rate']==16000
    assert not result['training_authorized']


def test_ambiguous_files_never_enter_inventory(tmp_path):
    rename_fixture(tmp_path)
    (tmp_path/'duplicate').mkdir()
    (tmp_path/'duplicate'/'sample.WAV').write_bytes(b'duplicate')
    result=mapping(tmp_path,page([row()]))
    assert result['status_counts']=={'ambiguous-assets':1}
    assert result['diagnostics'][0]['ambiguous']==['wav']
    assert result['inventory_batches']==[]


def test_preflight_batches_respect_file_and_byte_bounds(tmp_path,monkeypatch):
    for ident in ('a','b','c'):
        for suffix in SUFFIXES.values():
            (tmp_path/(ident+suffix)).write_bytes(b'123456')
    raw=page([row(i) for i in 'abc'])
    monkeypatch.setattr(ivie,'MAX_TOTAL',36)
    result=mapping(tmp_path,raw)
    assert [len(b['recordings']) for b in result['inventory_batches']]==[2,1]
    monkeypatch.setattr(pre,'MAX_RECORDINGS',1)
    result=mapping(tmp_path,raw)
    assert [len(b['recordings']) for b in result['inventory_batches']]==[1,1,1]


def test_require_pin_terms_and_distinct_suffixes(tmp_path):
    raw=page([row()])
    with pytest.raises(ValueError,match='pin'):
        mapping(tmp_path,raw,catalogue_sha256='a'*64)
    with pytest.raises(ValueError,match='terms'):
        mapping(tmp_path,raw,terms_acknowledged=False)
    with pytest.raises(ValueError,match='suffixes'):
        mapping(tmp_path,raw,suffixes={**SUFFIXES,'prominence':'.ORT'})


def test_symlinks_and_archive_bound(tmp_path,monkeypatch):
    rename_fixture(tmp_path)
    (tmp_path/'sample.ort').rename(tmp_path/'original')
    (tmp_path/'sample.ort').symlink_to(tmp_path/'original')
    result=mapping(tmp_path,page([row()]))
    assert result['diagnostics'][0]['missing']==['orthographic']
    monkeypatch.setattr(cat,'MAX_ENTRIES',1)
    with pytest.raises(ValueError,match='entry limit'):
        mapping(tmp_path,page([row()]))
