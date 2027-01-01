"""Publisher recording-label evidence is advisory and exact-ID bound."""
from gobshite import librivox_narrator_attribution as attribution
from gobshite import librivox_narrator_exploration as exploration


def test_attribution_matches_exact_ids_and_prioritises_coverage():
    novel={'schema':exploration.SCHEMA,'scan_sha256':'a'*64,'training_authorized':False,
           'candidates':[{'reader_id':'3470','projects_observed':5,'example':{'section_id':'99'}},
                         {'reader_id':'999','projects_observed':10,'example':{'section_id':'100'}}]}
    report=attribution.report(novel,gaps={'northern-ireland':1},coverage_sha256='b'*64,
                              coverage_status='verified')
    assert report['leads'][0]['reader_id']=='1790'
    assert report['matched_shortlist_ids']==1 and report['unmatched_shortlist_ids']==1
    rows={r['reader_id']:r for r in report['leads']}
    assert rows['3470']['regional_lead']=='north-west'
    assert rows['3470']['example']=={'section_id':'99'}
    assert rows['3470']['section_ordinal']==8
    assert rows['2588']['regional_lead'] is None and rows['8691']['regional_lead'] is None
    assert all(r['accent_confirmed'] is False and r['training_eligible'] is False
               and r['original_verified'] is False for r in rows.values())
    assert report==attribution.report(novel,gaps=report['regional_gaps'],
               coverage_sha256=report['coverage_sha256'],coverage_status=report['coverage_status'])
    assert report['training_authorized'] is False
