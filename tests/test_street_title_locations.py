"""Synthetic title leads; no media fetching, recording or accent inference."""
import pytest

from gobshite import street_interviews as street
from gobshite import street_interview_worklist as work


@pytest.mark.parametrize('title,expected',[
    ('LEEDS: Interview','Leeds'),
    ('DUNDEE- synthetic','Dundee'),
    ('Stoke-on-Trent - conversation','Stoke-on-Trent'),
    ('Weston-super-Mare | vox pops','Weston-super-Mare'),
    ('Asking friends in Brighton how they met','Brighton'),
    ('Conversations with couples in Brighton','Brighton'), # handled by explicit template
    ('Street interviews in Dunfermline','Dunfermline'),
    ('Vox pops in Merthyr Tydfil today','Merthyr Tydfil'),
    ('Walking around Bury St Edmunds','Bury St Edmunds'),
    ('Walking through Whitechapel high street','Whitechapel'),
    ('Talking to local residents in Penzance about housing','Penzance'),
    ('Fan interviews in West Bromwich town centre','West Bromwich'),
    ('Filming in Enniskillen — interview','Enniskillen'),
    ('Street interviews in King’s Lynn','King\'s Lynn'),
    ('Bristol: street interviews in Bristol','Bristol'),
    ('Street interviews in Leeds and Hull',None),
    ('Street interviews in Leeds, Hull',None),
    ('Street interviews in Leeds / Hull',None),
    ('Street interviews in Leeds & Hull',None),
    ('Street interviews in Leeds, interviews in Hull',None),
    ('Leeds: interviews in Manchester',None),
    ('Manchester United vs Newcastle United',None),
    ('Liverpool 1-2 Newcastle',None),
    ('A visit to Leeds',None),
    ('I was born in Dundee',None),
    ('Talking about Belfast',None),
    ('Interviews in Manchester United',None),
    ('Interviews in Bristol City FC',None),
    ('No interviews in Glasgow',None),
    ('Planning interviews in Norwich',None),
    ('Interviews in Leeds?',None),
    ('Street interviews in Newcastle',None),
    ('Street interviews in Reading a book',None),
    ('Street interviews in Brightonish',None),
    ('x'*501,None),
])
def test_bounded_location_grammar(title,expected):
    assert street.title_place(title)==expected


def test_all_canonical_places_have_one_collection_bucket():
    assert len(street.PLACES)==len(set(street.PLACES))
    assert set(street.PLACES)==set(work.REGIONS)
    assert sum(len(v.split('|')) for v in work.GROUPS.values())==len(street.PLACES)
    assert len(work.GROUPS)==12


def test_expanded_localities_are_context_only():
    claims=street.extract_claims(street.normal("I grew up in Merthyr Tydfil"))
    assert claims==[(street.UPBRINGING,'Merthyr Tydfil','explicit-first-person')]
    assert street.extract_claims(street.normal("My friend grew up in Merthyr Tydfil"))==[]


def test_new_location_leads_use_existing_coverage_order():
    def row(key,title):
        return dict(video_id=key,title=title,published='2026-12-30T12:00:00+00:00',source_id='fixture')
    rows=[row('aaaaaaaaaaa','Conversations with couples in Brighton'),
          row('bbbbbbbbbbb','Street interviews in Merthyr Tydfil'),
          row('ccccccccccc','Bristol City vs Cardiff City'),
          row('ddddddddddd','Walking around Bury St Edmunds')]
    result=work.rank(rows,{'wales':.9,'south-east':.1},existing={'ddddddddddd'})
    assert [r['video_id'] for r in result['rows']]==['bbbbbbbbbbb','aaaaaaaaaaa','ccccccccccc']
    assert result['rows'][0]['candidate_region']=='wales'
    assert result['rows'][2]['candidate_region'] is None
    assert all(not r['accent_verified'] and not r['download_authorized'] and not r['training_authorized'] for r in result['rows'])
    assert result['review_required'] and not result['training_authorized']
