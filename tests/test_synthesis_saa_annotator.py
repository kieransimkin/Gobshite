"""Offline workbench contracts using synthetic reference fixtures."""
import copy
import json
import pytest

from gobshite import synthesis_saa_annotator as ui
from gobshite import synthesis_saa_reference as saa
from gobshite import synthesis_qualification as q
from test_synthesis_saa_reference import reference, ANNOTATION


def review(prepared):
    data=ui.metadata(prepared,ANNOTATION,'synthetic')
    rows=[]
    for i,t in enumerate(data['tasks']):
        row={k:t[k] for k in ('id','family','wav_sha256')}
        if t['status']=='unsupported-native-rate':
            row.update(status='excluded',reason='unsupported-native-rate')
        else:
            start=t['rate']+i*t['rate']//2
            row.update(status='annotated',reference='ambiguous',start=start,
                       end=start+t['rate']//4)
        rows.append(row)
    return {'schema':ui.REVIEW,**{k:data[k] for k in ('prepared_sha256',
             'annotation_protocol_sha256','evidence_class')},'decisions':rows}


def test_page_minimises_private_metadata_and_escapes_html(reference):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    data=ui.metadata(prepared,ANNOTATION,'synthetic')
    assert len(data['tasks'])==10
    for task in data['tasks']:
        assert set(task)=={'id','family','word','a','b','wav_sha256','filename',
                           'rate','channels','frames','status'}
    changed=copy.deepcopy(prepared)
    changed['items'][0]['wav']='weird</script><script>bad()</script>.wav'
    # Path basename discards directory separators; a literal '<' must
    # still be escaped even if a local basename contains HTML syntax.
    changed['items'][0]['wav']='<img onerror=bad()>.wav'
    html=ui.page(changed,ANNOTATION,'synthetic')
    assert '<img onerror=bad()>' not in html
    assert '\\u003cimg onerror=bad()\\u003e.wav' in html
    assert '__INITIAL_JSON__' not in html
    assert "connect-src 'none'" in html
    assert 'synthetic passage annotation' not in html


def test_complete_review_roundtrip_and_reproducible_evidence(reference):
    root,selection=reference
    for benchmark in (saa.qual.PASSAGE_BENCHMARK,'goat-v1'):
        prepared=saa.prepare(root,selection,benchmark=benchmark)
        doc=review(prepared)
        result=ui.finalise(prepared,doc,ANNOTATION,'synthetic')
        ready,excluded=saa.annotations(prepared,result)
        assert len(ready)==(5 if benchmark==saa.qual.PASSAGE_BENCHMARK else 1)
        assert sum(excluded.values())==len(ready)
        assert result==ui.finalise(prepared,doc,ANNOTATION,'synthetic')
        assert result['items'][0]['annotation_sha256']==ui.decision_digest(doc,doc['decisions'][0])
        assert result['evidence_class']=='synthetic'
        doc['decisions'][0]['reference']='other'
        assert ui.finalise(prepared,doc,ANNOTATION,'synthetic')['items'][0]['annotation_sha256']!=result['items'][0]['annotation_sha256']


def test_incomplete_duplicate_overlap_and_wrong_binding_refused(reference):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    doc=review(prepared)
    for mutate in (
        lambda x:x['decisions'].pop(),
        lambda x:x['decisions'].__setitem__(1,x['decisions'][0]),
        lambda x:x['decisions'][1].update(start=x['decisions'][0]['start'],end=x['decisions'][0]['end']),
        lambda x:x['decisions'][0].update(wav_sha256='f'*64),
        lambda x:x.update(annotation_protocol_sha256='d'*64),
        lambda x:x['decisions'][0].update(prediction='a'),
    ):
        bad=copy.deepcopy(doc)
        mutate(bad)
        with pytest.raises(ValueError):
            ui.finalise(prepared,bad,ANNOTATION,'synthetic')
    with pytest.raises(ValueError,match='different inventory'):
        ui.finalise(prepared,doc,ANNOTATION,'independently-annotated-reported')


def test_output_bound_to_actual_files_and_no_overwrite(reference,tmp_path):
    root,selection=reference
    prepared=saa.prepare(root,selection)
    doc=review(prepared)
    page=tmp_path/'review.html'
    assert ui.write_page(root,prepared,ANNOTATION,'synthetic',page)==page
    before=page.read_bytes()
    with pytest.raises(ValueError,match='new private HTML'):
        ui.write_page(root,prepared,ANNOTATION,'synthetic',page)
    assert page.read_bytes()==before
    out=tmp_path/'annotations.json'
    result=ui.write_annotations(root,prepared,doc,ANNOTATION,'synthetic',out)
    assert json.loads(out.read_text(encoding='utf-8'))==result
    with pytest.raises(ValueError):
        ui.write_annotations(root,prepared,doc,ANNOTATION,'synthetic',out)
    (root/'sample-a.txt').write_text('changed',encoding='utf-8')
    with pytest.raises(ValueError,match='transcription changed'):
        ui.write_annotations(root,prepared,doc,ANNOTATION,'synthetic',tmp_path/'changed.json')
    assert not (tmp_path/'changed.json').exists()


def test_review_rejects_duplicate_json_keys(tmp_path):
    path=tmp_path/'review.json'
    path.write_text('{"schema":"one","schema":"two"}',encoding='utf-8')
    with pytest.raises(ValueError,match='Duplicate review JSON'):
        ui.read_review(path)
