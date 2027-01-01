from gobshite import licensed_speech_priority as priority


def mapping():
    return priority.aliases({
        'scouse':{'kind':'regional-target','region':'North West','label':'Scouse / Liverpool'},
        'geordie':{'kind':'regional-target','region':'North East','label':'Geordie'},
        'scottish-english':{'kind':'regional-target','region':'Scotland','label':'Scottish Standard English'},
        'fiction':{'kind':'creative','region':'Scotland','label':'Fiction'},
    })


def test_conservative_exact_regional_leads():
    m=mapping()
    assert priority.lead('Geordie',m)=='north-east'
    assert priority.lead('British English; Liverpool',m)=='north-west'
    assert priority.lead('Scouse, Liverpool',m)=='north-west'
    assert priority.lead('Scottish',m)=='scotland'
    for label in ('British English','UK','Midlands','not Scottish','Scouse, Geordie',
                  'Scouse, unknown','Fiction','',None):
        assert priority.lead(label,m) is None


def test_ambiguous_alias_is_not_assigned():
    m=priority.aliases({
        'a':{'kind':'regional-target','region':'North West','label':'Shared'},
        'b':{'kind':'regional-target','region':'North East','label':'Shared'},
    })
    assert priority.lead('Shared',m) is None


def test_round_robin_regions_and_unknown():
    rows=[dict(id=i,group=i,accents=accent) for i,accent in enumerate(
        ['Liverpool','Liverpool','Liverpool','Geordie','Scottish','British English'])]
    result=list(priority.ordered(rows,mapping(),row_key=lambda r:r['id'],
                                 group_key=lambda r:r['group']))
    assert [r['id'] for r in result]==[3,0,4,5,1,2]


def test_conflicting_group_not_assigned_and_unknown_not_inherited():
    rows=[dict(id=i,group=g,accents=a) for i,g,a in (
        (0,'x','Scouse'),(1,'x','Geordie'),(2,'y','Scottish'),
        (3,'y','British English'),(4,'z','Geordie'))]
    result=list(priority.ordered(rows,mapping(),row_key=lambda r:r['id'],
                                 group_key=lambda r:r['group']))
    assert [r['id'] for r in result]==[4,2,0,1,3]


def test_rejected_candidates_do_not_consume_regional_slot():
    rows=[dict(id=i,group=i,accents=a) for i,a in enumerate(
        ['Geordie','Geordie','Liverpool','Liverpool','Scottish'])]
    selected=list(priority.ordered(rows,mapping(),row_key=lambda r:r['id'],
                    group_key=lambda r:r['group'],accept=lambda r:r['id']!=0))
    assert [r['id'] for r in selected]==[1,2,4,3]


def test_weighted_round_preserves_base_slots_and_unknown():
    rows=[dict(id=i,group=i,accents=a) for i,a in enumerate(
        ['Geordie']*5+['Liverpool']*5+['Scottish']*5+['British English']*5)]
    gaps={'north-east':1.,'north-west':.5,'scotland':0.}
    result=list(priority.ordered(rows,mapping(),row_key=lambda r:r['id'],
                    group_key=lambda r:r['group'],gaps=gaps))
    assert [r['id'] for r in result[:8]]==[0,5,10,15,1,6,2,3]
    assert sorted(r['id'] for r in result)==list(range(20))
    assert priority.weights({'north-east','north-west','scotland',None},gaps)=={
        'north-east':4,'north-west':2,'scotland':1,None:1}


def test_weight_validation_and_missing_regions():
    import pytest
    for invalid in ({'north-east':-1},{'north-east':float('nan')},
                    {'north-east':True},{'north-east':1.1}):
        with pytest.raises(ValueError):
            priority.weights({'north-east'},invalid)
    assert priority.weights({'north-east',None},{})=={'north-east':1,None:1}


def test_coverage_not_configured(monkeypatch):
    monkeypatch.delenv('GOBSHITE_SYNTHESIS_COLLECTION_PLAN',raising=False)
    assert priority.coverage_feedback()==({},None,'not-configured')
