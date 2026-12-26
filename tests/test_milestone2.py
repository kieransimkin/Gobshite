import json
from collections import Counter
from importlib.resources import files
import pytest

from gobshite.cli import main
from gobshite.dataset import check_record, read_jsonl, write_jsonl
from gobshite.lexicon import audit, bundled_pack, load_pack, merge_packs, retrieve, validate_pack
from gobshite.prompt import messages
from gobshite.regions import coverage, profiles
from gobshite.regional_plan import plan
from gobshite.style import DIALECTS, Style
from gobshite.validate import validate


def test_all_regions_and_priorities():
    p = profiles()
    assert set(p) == set(DIALECTS) and len(p) >= 70
    assert {'Scotland','Wales','Northern Ireland','South East','London','North East','North West','Yorkshire','East Midlands','West Midlands','South West','East Anglia'} <= {x['region'] for x in p.values()}
    assert p['brighton-town-boy']['kind'] == 'creative-voice'
    assert p['east-end-cockney']['priority'] == p['brighton-town-boy']['priority'] == 2
    assert all(x['review'] == 'pending-native-review' for x in p.values())
    assert {r['id'] for r in coverage()} == set(DIALECTS)
    assert all(ref in load_pack()['sources'] for row in p.values() for ref in row['references'])


def test_priority_profiles_and_era_independent():
    for dialect in ('east-end-cockney','brighton-town-boy'):
        s = Style(dialect=dialect,era='2020s',year=2025)
        p = json.loads(messages('The phone broke.',s)[1]['content'])
        assert p['dialect_guidance'][0]['id'] == dialect
        assert p['vocabulary_suggestions']
        assert p['style']['year']==2025
    assert any(x['expression']=='butcher’s hook' for x in retrieve(Style(dialect='east-end-cockney'),limit=100))
    assert any(x['expression']=='having a mare' for x in retrieve(Style(dialect='brighton-town-boy'),limit=100))
    assert not any(x['expression']=='butcher’s hook' for x in retrieve(Style(dialect='brighton-town-boy'),limit=100))
    assert not retrieve(Style(dialect='brighton-town-boy',authenticity='strict'))


def test_strict_dated_not_earliest_or_continuous():
    assert any(x['expression']=='bamboozle' for x in retrieve(Style(era='georgian',year=1811,authenticity='strict'),limit=100))
    assert not retrieve(Style(era='georgian',year=1812,authenticity='strict'))
    assert any(x['expression']=='twitten' for x in retrieve(Style(dialect='sussex',era='victorian',year=1875,authenticity='strict')))
    assert all(x.get('first_attested') is None and x.get('last_attested') is None for x in load_pack()['entries'])
    assert not retrieve(Style(dialect='east-end-cockney',authenticity='strict'))


def test_audit_known_mismatches_and_preserve_source():
    style=Style(era='shakespearean',year=1605,authenticity='strict')
    assert any(x['status']=='possible-anachronism' for x in audit('look','Have a butcher’s hook.',style))
    assert not audit('butcher’s hook','butcher\'s hook',style)
    assert any(x['status']=='documented-match' for x in audit('scoundrel','knave',style))
    assert 'lexical_possible-anachronism:butcher\'s hook' in validate('look','Have a butcher’s hook.',style).warnings
    assert not audit('a notebook','a notebook',style)


def test_import_and_active_pack(owned_tmp,monkeypatch,capsys):
    base=bundled_pack(); validate_pack(base)
    source={'title':'Original test notes','url':'https://example.org/notes','note':'Synthetic fixture','rights':'original'}
    entry={'expression':'test expression','meaning':'test meaning','dialects':['brighton-town-boy'],'eras':['contemporary'],'registers':['street-pub'],'vulgarity':0,'status':'attested','sources':['fixture'],'observations':[{'source':'fixture','locator':'entry 1','kind':'documented-use','start':2025,'end':2025}]}
    ext={'version':1,'sources':{'fixture':source},'entries':[entry]}
    assert len(merge_packs(base,ext)['entries'])==len(base['entries'])+1
    with pytest.raises(ValueError): validate_pack({**ext,'sources':{'fixture':{**source,'rights':'unverified'}}})
    with pytest.raises(ValueError): validate_pack({**ext,'entries':[{**entry,'first_attested':2025}]})
    with pytest.raises(ValueError): validate_pack({**ext,'entries':[{**entry,'observations':[]}]})
    with pytest.raises(ValueError): merge_packs(merge_packs(base,ext),{**ext,'entries':[{**entry,'vulgarity':1}]})
    inp,out=owned_tmp/'custom.json',owned_tmp/'merged.json'; inp.write_text(json.dumps(ext),encoding='utf-8')
    assert main(['lexicon-import',str(inp),str(out)])==0
    assert main(['lexicon-import',str(inp),str(out)])==1
    monkeypatch.setenv('GOBSHITE_LEXICON_PACK',str(out))
    assert any(x['expression']=='test expression' for x in retrieve(Style(dialect='brighton-town-boy',authenticity='strict',year=2025)))


def test_balanced_planning_and_rights(owned_tmp,capsys):
    rows=[{'source':'The phone is broken.','provenance':{'origin':'test','rights':'original'}}]
    result=plan(rows)
    assert len(result)==len(DIALECTS)*3
    assert set(Counter(r['style']['dialect'] for r in result).values())=={3}
    assert len({r['source_id'] for r in result})==1
    neutral=[r for r in result if r['plan']['level']=='neutral']
    assert all(r['style']['stupidity']==r['style']['vulgarity']==0 for r in neutral)
    with pytest.raises(ValueError): plan(rows,max_rows=2)
    with pytest.raises(ValueError): plan([{**rows[0],'provenance':{'origin':'test','rights':'reference-only'}}])
    path,out=owned_tmp/'source.jsonl',owned_tmp/'plan.jsonl';write_jsonl(path,rows)
    assert main(['regional-plan',str(path),str(out),'--dialect','east-end-cockney','--dialect','brighton-town-boy'])==0
    assert len(read_jsonl(out))==6
    assert main(['batch-plan',str(out),str(owned_tmp/'batch.sqlite'),'--limit','1'])==1
    assert not (owned_tmp/'batch.sqlite').exists()


def test_original_regional_examples_are_pending_and_valid():
    rows=[json.loads(line) for line in files('gobshite.data').joinpath('regional-seeds.jsonl').read_text(encoding='utf-8').splitlines()]
    assert len(rows)>=40
    for row in rows:
        s,source,out=check_record(row)
        assert row['review']=='pending' and validate(source,out,s).passed
    for dialect in ['east-end-cockney','brighton-town-boy']:
        assert sum(r['style']['dialect']==dialect for r in rows)>=8
