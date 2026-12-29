"""Offline contracts for default evidence-labelled regional discovery targets."""
from gobshite import synthesis_regional_targets as regional
from gobshite import synthesis_linguistic_coverage as lc
from gobshite import synthesis_qualification as q


def test_bundled_inventory_deterministic_and_bounded():
    profiles=regional.bundled('dialects')
    regions={v['region'].lower().replace(' ','-') for v in profiles.values()
             if v['kind']=='regional-target'}
    targets,manifest=regional.build(regions)
    assert regional.build(reversed(sorted(regions)))==(targets,manifest)
    assert lc.targets(targets,regions)==targets
    assert len(regions)==12
    assert sum(map(len,targets.values()))<=128
    assert all(4<=len(rows)<=18 for rows in targets.values())
    assert manifest['targets_sha256']==q.digest(targets)
    assert not manifest['regional_exclusivity_verified']
    assert not manifest['training_authorized']
    assert set(manifest['evidence'])==regions
    assert any(v['tokens']==['twitten'] for v in targets['south-east'].values())
    assert any(v['tokens']==['apples','and','pears'] for v in targets['london'].values())
    assert any(v['tokens']==['howay'] for v in targets['north-east'].values())


def test_evidence_and_source_bindings():
    targets,manifest=regional.build(['london','scotland','north-east'])
    sources=regional.bundled('sources')
    lexicon={q.digest(e):e for e in regional.bundled('lexicon')}
    for region,entries in targets.items():
        for key,target in entries.items():
            basis=manifest['evidence'][region][key]
            if target['kind']=='phrase':
                item=lexicon[basis['entry_sha256']]
                assert item['status']==basis['status']
                assert item['status']!='invented'
                assert 'contemporary' in item['eras']
                assert set(basis['sources'])<=set(sources)
                assert list(regional.surface(item['expression']))==target['tokens']
            else:
                assert basis['status'] in ('shared-acoustic-probe','sourced-acoustic-probe')
    summary=regional.summary(manifest)
    assert 'evidence' not in summary
    assert all(sum(counts.values())==len(targets[r])
               for r,counts in summary['evidence_counts'].items())


def test_budget_at_maximum_region_count_and_unknown_regions():
    targets,manifest=regional.build(['north-east']+[f'other-{i}' for i in range(31)])
    assert sum(map(len,targets.values()))==128
    assert all(len(entries)==4 for entries in targets.values())
    assert all(v['status']=='shared-acoustic-probe'
               for rows in manifest['evidence'].values() for v in rows.values())


def test_surface_and_apostrophes():
    assert regional.surface('Butcher’s hook')==("butcher's",'hook')
    assert regional.surface('on the huh')==('on','the','huh')
    assert regional.surface('') is None
    assert regional.surface('balls-up') is None


def test_sourced_lexical_and_paired_word_bound_probes():
    targets,manifest=regional.build(['north-east','east-midlands','wales','east-anglia'])
    for region in ('north-east','east-midlands'):
        assert targets[region]['pilot-cut-foot']['tokens']==['cut','ʊ']
        assert targets[region]['pilot-cut-strut']['tokens']==['cut','ʌ']
        assert manifest['evidence'][region]['pilot-cut-foot']['sources']==['atlas-2022']
    for region in ('wales','east-anglia'):
        assert 'pilot-cut-foot' not in targets[region]
    for region,word in [('north-east','howay'),('east-midlands','mardy'),
                        ('wales','cwtch'),('east-anglia','bor')]:
        key=next(k for k,v in targets[region].items() if v['tokens']==[word])
        assert manifest['evidence'][region][key]['status']=='referenced'


def test_new_contrast_pairs_are_balanced_and_keep_sourced_vocabulary():
    profiles=regional.bundled('dialects')
    regions={v['region'].lower().replace(' ','-') for v in profiles.values()
             if v['kind']=='regional-target'}
    targets,manifest=regional.build(regions)
    assert sum(map(len,targets.values()))==128
    for family,source,cohorts,pair in regional.CONTRASTS:
        for region in regions:
            for ident,tokens in pair:
                if region in cohorts:
                    assert targets[region][ident]=={
                        'kind':'word-phones-exact','tokens':list(tokens),'min_clips':2}
                    assert manifest['evidence'][region][ident]['sources']==[source]
                else:
                    assert ident not in targets[region]
    summary=regional.summary(manifest)['evidence_counts']
    assert all(v['attested']+v['referenced']>=1 for v in summary.values())
    assert sum(v['sourced-acoustic-probe'] for v in summary.values())==26


def test_pressure_never_allocates_half_a_new_pair():
    for n in range(1,33):
        regions=['north-west','south-east','north-east','south-west'][:n]
        regions += [f'other-{i}' for i in range(n-len(regions))]
        targets,_=regional.build(regions)
        assert sum(map(len,targets.values()))<=128
        for entries in targets.values():
            for _,_,_,pair in regional.CONTRASTS:
                assert sum(ident in entries for ident,_ in pair) in (0,2)
