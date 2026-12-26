import copy
import pytest

from gobshite.training_qualification import compare_reports
from gobshite.cli import build_parser
from gobshite.training_cli import run


def report():
    return {'fixture_sha256':'x', 'generation_settings':{'seed':42},
            'model':'google/flan-t5-small', 'revision':'a'*40, 'quantize':False,
            'device':'cpu', 'cases':[{'case_id':'a'}, {'case_id':'b'}],
            'total':2, 'completed':2, 'structural_passes':2, 'changed_passes':1}


def test_gate_is_not_quality_certification():
    reference = report()
    candidate = copy.deepcopy(reference)
    candidate['changed_passes'] = 2
    result = compare_reports(candidate, reference)
    assert result['passes_structural_gate']
    assert result['quality_certified'] is False


@pytest.mark.parametrize('key,value', [('completed',1), ('structural_passes',1), ('changed_passes',0)])
def test_gate_rejects_regressions(key,value):
    reference = report()
    candidate = copy.deepcopy(reference)
    candidate[key] = value
    assert not compare_reports(candidate, reference)['passes_structural_gate']


@pytest.mark.parametrize('key,value', [('fixture_sha256','other'), ('revision','b'*40),
                                      ('generation_settings',{'seed':43}), ('quantize',True)])
def test_incomparable_reports_rejected(key,value):
    candidate = report()
    candidate[key] = value
    with pytest.raises(ValueError):
        compare_reports(candidate, report())


def test_explicit_review_cli(capsys):
    class Client:
        def approve_qualification(self, ident, reviewer, note):
            assert (ident, reviewer, note) == ('a'*64, 'Operator', 'Reviewed quality and rights')
            return {'approved': True}
    args = build_parser().parse_args(['training','approve','a'*64,'--reviewer','Operator',
                                      '--note','Reviewed quality and rights'])
    assert run(args, client=Client()) == 0
    assert '"approved": true' in capsys.readouterr().out
