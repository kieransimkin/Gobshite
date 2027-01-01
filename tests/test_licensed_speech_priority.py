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
