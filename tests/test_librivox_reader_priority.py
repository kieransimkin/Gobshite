"""Offline replay and diversity ordering for actual acquisition candidates."""
import json

import pytest

from gobshite import librivox_reader_discovery as discovery
from gobshite import librivox_reader_priority as priority
from gobshite import licensed_speech_pending as cv


def page(project, readers):
    tracks = [{'id': str(project*100+i), 'readers': [{'reader_id': ident}],
               'language': 'English', 'file_name': f'chapter-{project}-{i}.mp3'}
              for i, ident in enumerate(readers, 1)]
    return json.dumps({'books': [{'id': str(project), 'language': 'English',
        'url_librivox': f'https://librivox.org/book-{project}/',
        'url_iarchive': f'https://archive.org/details/book-{project}',
        'sections': tracks}]}).encode()


def fixture(owned_tmp, monkeypatch):
    pages = [page(1, ['2487']), page(2, ['2487', '7315']),
             page(3, ['2262']), page(4, [])]
    monkeypatch.setattr(discovery, 'fetch', lambda offset, limit: pages[offset])
    root = owned_tmp/'scan'
    discovery.scan(root, limit=1, pages=4)
    monkeypatch.setattr(discovery, 'fetch', lambda *a: pytest.fail('unexpected network'))
    return root, cv.file_sha(root/'scan.json')


def test_rank_uses_actual_page_candidates_and_marginal_diversity(owned_tmp, monkeypatch):
    root, pin = fixture(owned_tmp, monkeypatch)
    result = priority.rank(root, scan_sha256=pin)
    assert [p['offset'] for p in result['ranked_pages']] == [1, 2, 0]
    assert [p['new_reader_leads'] for p in result['ranked_pages']] == [2, 1, 0]
    assert result['candidate_reader_counts'] == {'2487': 2, '7315': 1, '2262': 1}
    assert result['pages_examined'] == 4 and result['distinct_reader_leads'] == 3
    assert result['training_authorized'] is False
    narrow = priority.rank(root, scan_sha256=pin, count=1)
    assert [p['offset'] for p in narrow['ranked_pages']] == [2, 0, 1]
    assert narrow['distinct_reader_leads'] == 2


def test_manifest_pin_and_mutated_snapshot_fail(owned_tmp, monkeypatch):
    root, pin = fixture(owned_tmp, monkeypatch)
    with pytest.raises(ValueError, match='manifest digest'):
        priority.rank(root, scan_sha256='0'*64)
    (root/'catalogue-0000001.json').write_bytes(page(2, ['7315']))
    with pytest.raises(ValueError, match='manifest or snapshot differs'):
        priority.rank(root, scan_sha256=pin)


def test_repinning_false_summary_does_not_pass_replay(owned_tmp, monkeypatch):
    root, _ = fixture(owned_tmp, monkeypatch)
    path = root/'scan.json'
    manifest = json.loads(path.read_bytes())
    manifest['pages'][0]['reader_lead_counts'] = {'2262': 1}
    path.write_bytes(json.dumps(manifest).encode())
    with pytest.raises(ValueError, match='manifest or snapshot differs'):
        priority.rank(root, scan_sha256=cv.file_sha(path))


def test_cli_counts_only_and_exclusive_output(owned_tmp, monkeypatch, capsys):
    root, pin = fixture(owned_tmp, monkeypatch)
    output = owned_tmp/'priority.json'
    args = [str(root), str(output), '--scan-sha256', pin]
    capsys.readouterr()
    priority.main(args)
    out = capsys.readouterr().out
    assert json.loads(out)['eligible_pages'] == 3
    assert '2487' not in out and 'catalogue-' not in out
    assert json.loads(output.read_bytes())['scan_sha256'] == pin
    with pytest.raises(ValueError, match='fresh canonical output'):
        priority.main(args)
    with pytest.raises(ValueError, match='separate'):
        priority.main([str(root), str(root/'priority.json'), '--scan-sha256', pin])


def test_approved_shortfall_prioritises_only_unambiguous_leads(owned_tmp, monkeypatch):
    root, pin = fixture(owned_tmp, monkeypatch)
    monkeypatch.setattr(priority.coverage, 'coverage_feedback',
                        lambda workspace: ({'south-west': 1, 'scotland': 1}, 'a'*64, 'valid'))
    result = priority.rank(root, scan_sha256=pin, count=1)
    assert [p['offset'] for p in result['ranked_pages']] == [0, 2, 1]
    assert result['regional_lead_weights']['south-west'] == 4
    assert 'scotland' not in result['regional_lead_weights']
    assert result['coverage_sha256'] == 'a'*64
    assert result['distinct_reader_leads'] == 2


def test_historical_receipts_deduplicate_chapter_and_change_order(owned_tmp, monkeypatch):
    root, pin = fixture(owned_tmp, monkeypatch)
    monkeypatch.setattr(priority.coverage, 'coverage_feedback',
                        lambda workspace: ({}, None, 'not-configured'))
    sources = []
    for i in range(2):
        directory = owned_tmp/f'prior-{i}'
        directory.mkdir()
        receipt = directory/'acquisition.json'
        receipt.write_bytes(b'{}')
        sources.append({'directory': str(directory), 'plan_sha256': 'a'*64,
                        'receipt_sha256': cv.file_sha(receipt)})
    monkeypatch.setattr(priority.acquisition, 'recorded_source',
        lambda *a, **k: {'rows': [{'reader_id': '2487', 'actual_sha256': 'b'*64},
                                 {'reader_id': '7315', 'actual_sha256': 'c'*64}]})
    history = owned_tmp/'history.json'
    history.write_bytes(json.dumps({'schema': priority.HISTORY_SCHEMA, 'sources': sources,
                                    'training_authorized': False}).encode())
    result = priority.rank(root, scan_sha256=pin, history_path=history,
                           history_sha256=cv.file_sha(history))
    assert result['historical_reader_counts'] == {'2487': 1, '7315': 1}
    assert result['ranked_pages'][0]['offset'] == 2
    assert result['candidate_reader_counts'] == {'2487': 2, '7315': 1, '2262': 1}
    assert result['ranked_pages'][0]['new_reader_leads'] == 1
    with pytest.raises(ValueError, match='History manifest digest'):
        priority.rank(root, scan_sha256=pin, history_path=history, history_sha256='0'*64)
    (owned_tmp/'prior-0'/'acquisition.json').write_bytes(b'{} ')
    with pytest.raises(ValueError, match='History receipt digest'):
        priority.rank(root, scan_sha256=pin, history_path=history,
                      history_sha256=cv.file_sha(history))


def test_history_requires_paired_digest():
    with pytest.raises(ValueError, match='paired'):
        priority.history(None, 'a'*64)


def test_planning_yield_replays_checked_prefix_and_deduplicates(owned_tmp,monkeypatch):
    import hashlib
    from types import SimpleNamespace
    from gobshite import librivox_reader_acquisition as acquisition
    from gobshite import librivox_acquisition as lv
    raw=page(1,['2487','7315'])
    calls=[]
    def metadata(item,*,authorized):
        calls.append(item)
        name='chapter-1-2.mp3'
        payload=name.encode()
        return json.dumps({'metadata':{'identifier':item},'files':[{
            'name':name,'source':'original','size':str(len(payload)),
            'md5':hashlib.md5(payload,usedforsecurity=False).hexdigest(),
            'sha1':hashlib.sha1(payload,usedforsecurity=False).hexdigest()}]}).encode()
    monkeypatch.setattr(lv,'fetch_metadata',metadata)
    monkeypatch.setattr(acquisition.shutil,'disk_usage',lambda _:SimpleNamespace(free=16*2**30))
    sources=[]
    for i in range(2):
        directory=owned_tmp/f'yield-{i}'
        plan=acquisition.create_plan(directory,raw,count=1,
                             excluded_originals=[],backfill_candidates=True)
        assert plan['checked_leads']==2 and len(plan['source_rows'])==1
        sources.append({'directory':str(directory),'plan_sha256':cv.file_sha(directory/'plan.json')})
    counts=priority.planning_yield(sources)
    assert counts=={'2487':{'checked':1,'accepted':0},'7315':{'checked':1,'accepted':1}}
    assert len(calls)==2
    assert priority.yield_rate('2487',counts)<priority.yield_rate('7315',counts)
    with pytest.raises(ValueError,match='history digest'):
        priority.planning_yield([{**sources[0],'plan_sha256':'0'*64}])


def test_yield_breaks_ties_but_not_diversity_or_coverage(owned_tmp,monkeypatch):
    pages=[page(1,['2487']),page(2,['7315']),page(3,['2262'])]
    monkeypatch.setattr(discovery,'fetch',lambda offset,limit:pages[offset])
    root=owned_tmp/'yield-scan'
    discovery.scan(root,limit=1,pages=3)
    pin=cv.file_sha(root/'scan.json')
    monkeypatch.setattr(priority.coverage,'coverage_feedback',lambda _:({},None,'not-configured'))
    monkeypatch.setattr(priority,'planning_yield',lambda _: {
        '2487':{'checked':8,'accepted':0},'7315':{'checked':8,'accepted':8}})
    ranked=priority.rank(root,scan_sha256=pin,count=1,yield_sources=[])
    assert [p['offset'] for p in ranked['ranked_pages']]==[1,2,0]
    assert ranked['ranked_pages'][0]['estimated_planning_acceptance']=={'numerator':5,'denominator':6}
    monkeypatch.setattr(priority.coverage,'coverage_feedback',
                        lambda _:({'south-west':1},'a'*64,'valid'))
    ranked=priority.rank(root,scan_sha256=pin,count=1,yield_sources=[])
    assert ranked['ranked_pages'][0]['offset']==0
    monkeypatch.setattr(priority.coverage,'coverage_feedback',lambda _:({},None,'not-configured'))
    monkeypatch.setattr(priority,'history_counts',lambda _: {'7315':1})
    ranked=priority.rank(root,scan_sha256=pin,count=1,yield_sources=[],managed_history=[])
    assert ranked['ranked_pages'][-1]['offset']==1


def test_no_planning_history_is_neutral():
    assert priority.planning_yield([])=={}
    assert priority.yield_rate('2487',{})==priority.Fraction(1,2)


def test_acoustic_feedback_is_late_tie_break(owned_tmp,monkeypatch):
    from gobshite import librivox_acoustic_history as acoustic
    pages=[page(1,['2487']),page(2,['7315'])]
    monkeypatch.setattr(discovery,'fetch',lambda offset,limit:pages[offset])
    root=owned_tmp/'acoustic-scan'
    discovery.scan(root,limit=1,pages=2)
    pin=cv.file_sha(root/'scan.json')
    monkeypatch.setattr(acoustic,'feedback',lambda *a:(
        {'2487':{'checked':8,'accepted':0},'7315':{'checked':8,'accepted':8}},'a'*64))
    monkeypatch.setattr(priority.coverage,'coverage_feedback',lambda _:({},None,'not-configured'))
    ranked=priority.rank(root,scan_sha256=pin,count=1)
    assert [p['offset'] for p in ranked['ranked_pages']]==[1,0]
    assert ranked['ranked_pages'][0]['estimated_acoustic_pass']=={'numerator':5,'denominator':6}
    monkeypatch.setattr(priority.coverage,'coverage_feedback',lambda _:({'south-west':1},'b'*64,'valid'))
    assert priority.rank(root,scan_sha256=pin,count=1)['ranked_pages'][0]['offset']==0


def test_acoustic_history_no_implicit_evidence():
    from gobshite import librivox_acoustic_history as acoustic
    assert acoustic.feedback()==({},None)
    with pytest.raises(ValueError,match='paired'):
        acoustic.feedback(None,'a'*64)
