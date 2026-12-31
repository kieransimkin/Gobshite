"""Bundled source and inventory integration; no network or speech inference."""
import json
from importlib.resources import files

from gobshite.lexicon import bundled_pack, validate_pack
from gobshite.synthesis_target_inventory import compile_inventory, main


def test_bundled_documented_targets(capsys):
    data = files('gobshite.data')
    extra = json.loads(data.joinpath('synthesis-lexical-leads.json').read_text(encoding='utf-8'))
    validate_pack(extra)
    base = bundled_pack()
    validate_pack(base)
    profiles = json.loads(data.joinpath('dialects.json').read_text(encoding='utf-8'))
    regions = sorted({v['region'].lower().replace(' ', '-') for v in profiles.values()
                      if v['kind']=='regional-target'})
    report = compile_inventory([base,extra], profiles, regions)
    for region, token in [('north-east','netty'),('east-midlands','nesh'),('yorkshire','ginnel'),
                          ('west-midlands','bab'),('south-east','twitten')]:
        assert any(t['tokens']==[token] for t in report['linguistic_targets'][region].values())
    assert all(s['rights']=='reference-only' for s in extra['sources'].values())
    assert {tuple(t['tokens']) for t in report['linguistic_targets']['east-anglia'].values()} == {('bor',), ('on','the','huh')}
    assert not report['regions_without_lexical_evidence']
    assert main(['--region','north-east','--targets-only'])==0
    assert json.loads(capsys.readouterr().out)=={'north-east':report['linguistic_targets']['north-east']}
