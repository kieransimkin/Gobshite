import json

import pytest

from gobshite.synthesis_target_inventory import compile_inventory

PROFILES={'local':{'kind':'regional-target','region':'North East'},
          'other':{'kind':'regional-target','region':'South East'},
          'creative':{'kind':'creative-voice','region':'South East'}}
SOURCE={'title':'Fixture reference','url':'https://example.invalid','rights':'reference-only','note':'Fixture'}
ENTRY={'expression':'How ay!', 'dialects':['local'], 'status':'referenced', 'eras':['contemporary'],
       'sources':['ref'], 'observations':[{'source':'ref','locator':'entry','kind':'undated-reference','start':None,'end':None}]}


def test_compiles_only_documented_regional_evidence():
    pack={'sources':{'ref':SOURCE},'entries':[ENTRY,{**ENTRY,'status':'illustrative','expression':'made up'},
        {**ENTRY,'dialects':['creative'],'expression':'creative only'}, {**ENTRY,'eras':['tudor'],'expression':'old'}]}
    r=compile_inventory([pack],PROFILES,['north-east','south-east'])
    assert r['regions_without_lexical_evidence']==['south-east']
    assert list(r['linguistic_targets'])==['north-east']
    key,target=next(iter(r['linguistic_targets']['north-east'].items()))
    assert target=={'kind':'phrase','tokens':['how','ay'],'min_clips':5}
    assert r['evidence']['north-east'][key][0]['sources']['ref']==SOURCE
    assert r['training_authorized'] is False
    assert r['hypotheses_only'] is True


def test_stable_ids_and_distinct_evidence():
    p={'sources':{'ref':SOURCE},'entries':[ENTRY,{**ENTRY,'expression':'how ay','meaning':'another sense'}]}
    a=compile_inventory([p],PROFILES,['north-east'])
    key=next(iter(a['linguistic_targets']['north-east']))
    assert len(a['evidence']['north-east'][key])==2
    b=compile_inventory([p],PROFILES,['north-east'],min_clips=3)
    assert list(b['linguistic_targets']['north-east'])==[key]


def test_phone_alternatives_cross_regional(tmp_path):
    p=tmp_path/'phone.json'
    p.write_text(json.dumps({'schema':'gobshite.regional-phone-lexicon.v1',
        'sources':{'s':{'citation':'Fixture','url':'https://example.invalid','scope':'contrast'}},
        'words':{'bath':{'variants':[['b','æ','θ'],['b','ɑː','θ']],'sources':['s'],'lexical_set':'BATH'}}}),encoding='utf-8')
    r=compile_inventory([],PROFILES,['north-east','south-east'],phone_lexicon=p,pitch=True)
    for region in r['linguistic_targets']:
        assert len(r['linguistic_targets'][region])==4
        phone=[v for v in r['evidence'][region].values() if v[0].get('reference_word')]
        assert len(phone)==2 and all(v[0]['regional_assignment']=='cross-regional-comparison' for v in phone)
    with pytest.raises(ValueError,match='Unknown phone'):
        compile_inventory([],PROFILES,['north-east'],phone_lexicon=p,phone_words=['missing'])


def test_no_silent_truncation():
    pack={'sources':{'ref':SOURCE},'entries':[{**ENTRY,'expression':f'word{i}'} for i in range(33)]}
    with pytest.raises(ValueError,match='Bound linguistic'):
        compile_inventory([pack],PROFILES,['north-east'])
    with pytest.raises(ValueError,match='canonical'):
        compile_inventory([],PROFILES,['unknown'])
