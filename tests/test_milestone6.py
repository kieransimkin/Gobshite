import json
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from gobshite import corpus, review, batch, benchmark
from gobshite.cli import main
from gobshite.dataset import check_record, prepare, read_jsonl, source_id, write_jsonl
from gobshite.lexicon import load_lexicon, retrieve
from gobshite.source_clusters import clusters, require_disjoint
from gobshite.style import Style, DIALECTS, ERAS
from gobshite.validate import validate


def fixture_options():
    return dict(per_dialect=1, per_era=1, priority_extra=1, per_fusion=1, per_technique=1, max_rows=400)


def deck():
    return corpus.bundled('corpus-sources.jsonl')


def test_corpus_deck_and_contrasts_are_separate_from_approved_training():
    sources = deck()
    assert len(sources) == 120 and set(Counter(r['category'] for r in sources).values()) == {10}
    assert len({r['source_id'] for r in sources}) == 120
    lookup = {r['source_id']: r for r in sources}
    candidates = corpus.bundled('corpus-contrasts.jsonl')
    assert len(candidates) == 144
    assert len({r['style']['dialect'] for r in candidates}) == 23
    for row in candidates:
        style, source, output = check_record(row)
        assert source == lookup[row['source_id']]['source']
        assert validate(source, output, style).passed
        assert row['review'] == 'pending' and row['provenance']['rights'] == 'unverified'
        assert row['provenance']['source_provenance']['source_family'] == lookup[row['source_id']]['provenance']['source_family']
    for dialect in corpus.PRIORITY:
        assert sum(r['style']['dialect'] == dialect for r in candidates) == 24
    with pytest.raises(ValueError, match='independent source'):
        prepare(candidates)


def test_default_plan_counts_and_independent_controls():
    rows = corpus.plan_rows(deck())
    assert len(rows) == 4880 and corpus.plan_rows(deck()) == rows
    report = corpus.coverage(rows)
    assert report['independent_sources'] == 120
    assert set(report['by_dialect']) == set(DIALECTS)
    assert set(report['by_era']) == set(ERAS)
    assert len(report['by_category']) == 12
    assert len({r['plan']['request_id'] for r in rows}) == len(rows)
    for dialect in DIALECTS:
        selected = [r for r in rows if r['style']['dialect'] == dialect and r['plan']['axis'] in ('dialect', 'priority')]
        assert len(selected) == (120 if dialect in corpus.PRIORITY else 48)
        assert set(Counter(r['source_id'] for r in selected).values()) == {3}
        assert len({r['plan']['category'] for r in selected}) == 12
    technique = defaultdict(list)
    for row in rows:
        if row['plan']['axis'] == 'technique':
            technique[(row['source_id'], row['plan']['target'])].append(row['style'])
    assert len(technique) == 64
    for (_, target), pair in technique.items():
        assert len(pair) == 2
        assert {k for k in pair[0] if pair[0][k] != pair[1][k]} == {target}
        assert {p[target] for p in pair} == {0, 95}


def test_deck_rejects_unlicensed_duplicate_and_benchmark_sources():
    rows = deck()
    with pytest.raises(ValueError, match='max-rows'):
        corpus.plan_rows(rows, max_rows=1)
    with pytest.raises(ValueError, match='source training rights'):
        corpus.plan_rows([{**rows[0], 'provenance': {'rights': 'reference-only', 'origin': 'test'}}] + rows[1:])
    with pytest.raises(ValueError, match='rights_note'):
        corpus.plan_rows([{**rows[0], 'provenance': {'rights': 'public-domain', 'origin': 'test'}}] + rows[1:])
    with pytest.raises(ValueError, match='Duplicate'):
        corpus.plan_rows(rows + [rows[0]])
    src = benchmark.SOURCES[0][0].replace('between floors,', 'between floors —')
    with pytest.raises(ValueError, match='benchmark'):
        corpus.plan_rows(rows + [{'source': src, 'category': 'other', 'provenance': {'origin': 'test', 'rights': 'original'}}])
    other = rows[0]['source'].replace('faint hum', 'quiet hum')
    with pytest.raises(ValueError, match='related sources'):
        corpus.plan_rows(rows + [{'source': other, 'category': 'other', 'provenance': {'origin': 'test', 'rights': 'original'}}])


def test_shards_hash_budget_prompt_environment_and_no_model_calls(owned_tmp, monkeypatch):
    plan_dir = owned_tmp / 'plan dir'
    manifest = corpus.write_plan(plan_dir, deck(), shard_size=100, **fixture_options())
    assert manifest['rows'] == 334 and len(manifest['shards']) == 4
    assert manifest == corpus.load_plan(plan_dir)[0]
    teachers = [{'model':'test-fixture-a','backend':'local'}, {'model':'test-fixture-b','backend':'local'}]
    output = owned_tmp / 'journals'
    with pytest.raises(ValueError, match='global cap'):
        corpus.teacher_journals(plan_dir, teachers, output, candidates=1, max_jobs=667)
    assert not output.exists()
    with monkeypatch.context() as patch:
        patch.setattr(corpus, 'prompt_environment', lambda: {'changed': True})
        with pytest.raises(ValueError, match='Prompt environment changed'):
            corpus.teacher_journals(plan_dir, teachers, output, candidates=1, max_jobs=668)
    assert not output.exists()
    # The only invoked operation is creation of real SQLite jobs, not inference.
    result = corpus.teacher_journals(plan_dir, teachers, output, candidates=1, max_jobs=668)
    assert result['planned'] == 668 and not result['inference_performed']
    assert batch.status(output/'shard-0001'/'teacher-01.sqlite')['planned'] == 100
    assert batch.status(output/'shard-0001'/'teacher-01.sqlite')['completed'] == 0
    with pytest.raises(FileExistsError):
        corpus.teacher_journals(plan_dir, teachers, output, candidates=1, max_jobs=668)
    first = plan_dir / manifest['shards'][0]['file']
    with first.open('a', encoding='utf-8') as stream:
        stream.write('\n')
    with pytest.raises(ValueError, match='hash mismatch'):
        corpus.load_plan(plan_dir)


def test_review_coverage_counts_groups_not_alternatives(owned_tmp):
    path = owned_tmp/'plan'
    corpus.write_plan(path, deck(), **fixture_options())
    manifest, shards = corpus.load_plan(path)
    r = next(r for r in shards[0] if r['plan']['category'] == 'everyday')
    source, style = r['source'], r['style']
    def candidate(text):
        return {'source': source, 'source_id': r['source_id'], 'style': style, 'output': text,
                'review': 'pending', 'provenance': {'origin':'test fixture','rights':'original'}}
    journal = owned_tmp/'review.sqlite'
    review.init(journal)
    assert corpus.review_coverage(path, journal)['imported_request_groups'] == 0
    review.import_rows(journal, [candidate(source + ' What a palaver.'), candidate(source + ' Bit of a faff.')])
    current = review.entries(journal)[0]
    review.decide(journal,current['id'],status='approved',reviewer='test',rights='original',rights_note='test only',checks=review.CHECKS,expected_revision=None)
    result = corpus.review_coverage(path, journal)
    assert result['planned'] == manifest['rows']
    assert result['matched_candidates'] == {'approved':1,'pending':1}
    assert result['imported_request_groups'] == result['approved_request_groups'] == 1
    assert result['breakdown']['dialect'][style['dialect']]['approved'] == 1


def test_lexical_cluster_transitivity_and_family_assignment():
    a = 'The clock above the station stopped suddenly during the busy morning rush.'
    b = 'The clock above the station stopped suddenly during the morning rush.'
    c = 'The clock above the station stopped during the morning rush.'
    d = 'An unrelated fictional baker placed a tray of buns in the window.'
    e = 'The hourpiece had ceased working.'
    inputs = [(source_id(t), t, 'fiction:clock' if t in (c,e) else None) for t in (a,b,c,d,e)]
    groups = clusters(inputs)
    assert groups == clusters(list(reversed(inputs)))
    assert len({groups[source_id(t)] for t in (a,b,c,e)}) == 1
    assert groups[source_id(d)] != groups[source_id(a)]
    assert len(set(clusters([('a','A short phrase!',None),('b','A short phrase?',None)]).values())) == 1
    def approved(t):
        return {'source': t,'source_id':source_id(t),'style':Style().to_dict(),'output':t+' What a faff.',
                'review':'approved','provenance':{'origin':'test','rights':'original',**({'source_family':'fiction:clock'} if t in (c,e) else {})}}
    train, evaluation = prepare([approved(t) for t in (a,b,c,d,e)])
    assert len({r['source_cluster'] for r in train} & {r['source_cluster'] for r in evaluation}) == 0
    assert sorted([len(train),len(evaluation)]) == [1,4]
    with pytest.raises(ValueError, match='Source leakage'):
        require_disjoint([{'source_id':source_id(a)}],[{'source_id':source_id(b)}],{source_id(a):a,source_id(b):b})


def test_all_profiles_suggestions_historical_evidence_and_strict_separation():
    es = load_lexicon()
    assert len(es) == 192
    assert {d for e in es for d in e['dialects']} == set(DIALECTS)
    assert len({d for e in es if e.get('observations') for d in e['dialects']}) == 23
    assert any(x['expression']=='betwattled' for x in retrieve(Style(era='georgian',year=1811,authenticity='strict'),limit=100))
    assert any(x['expression']=='barnet fair' for x in retrieve(Style(era='victorian',dialect='cockney',year=1860,authenticity='strict'),limit=100))
    assert not retrieve(Style(era='victorian',dialect='east-end-cockney',year=1860,authenticity='strict'))
    assert not retrieve(Style(dialect='brighton-town-boy',authenticity='strict'))


def test_corpus_cli(owned_tmp, capsys):
    out = owned_tmp/'plan'
    assert main(['corpus-plan',str(out),'--per-dialect','1','--per-era','1','--priority-extra','1','--per-fusion','1','--per-technique','1','--max-rows','400']) == 0
    assert json.loads(capsys.readouterr().out)['rows'] == 334
    assert main(['corpus-sources']) == 0
    assert len(capsys.readouterr().out.splitlines()) == 120
