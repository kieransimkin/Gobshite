import json

import pytest

from gobshite.backends import LocalBackend
from gobshite.benchmark import cases, run
from gobshite.encoder_prompts import NATURAL, fit_natural, natural_parts
from gobshite.models import EncoderBudgetError
from gobshite.prompt import messages
from gobshite.prompt_experiment import compare_profiles, development_cases
from gobshite.style import Style, TECHNIQUES


class CharacterTokenizer:
    def __call__(self, text, **kwargs):
        assert kwargs['truncation'] is False
        return {'input_ids': list(text)}


def test_all_controls_and_exact_source_are_preserved():
    source = '  Keep 12 files.\nDo not delete the original.\n'
    style = Style(era='shakespearean', year=1600, authenticity='fusion',
                  fusion_era='contemporary', fusion_dialect='east-end-cockney',
                  dialect='scouse', vulgarity=0, preserve_lines=False,
                  protected_terms=('12 files',))
    msg = messages(source, style, vocabulary=False)
    original = json.dumps(msg, sort_keys=True)
    prompt, budget = fit_natural(CharacterTokenizer(), msg, 20000)
    assert prompt.endswith(source)
    assert 'Dialect: scouse; era: shakespearean' in prompt
    assert 'Year: 1600.' in prompt
    assert 'Blend with dialect east-end-cockney.' in prompt
    assert 'Blend with era contemporary.' in prompt
    assert 'line layout not required' in prompt
    assert 'Keep these terms verbatim: ["12 files"]' in prompt
    for name in TECHNIQUES:
        assert f'{name.replace("_"," ")} {getattr(style,name)}' in prompt
    assert budget['profile'] == NATURAL
    assert budget['input_tokens'] == len(prompt)
    assert json.dumps(msg,sort_keys=True) == original


def test_only_whole_optional_evidence_is_removed():
    msg = messages('Do not open the door.', Style(), vocabulary=False)
    data = json.loads(msg[1]['content'])
    data['vocabulary_suggestions'] = [{'expression':'example','observations':[{'note':'x'*400}]}]
    msg[1]['content'] = json.dumps(data)
    mandatory, _, source = natural_parts(msg)
    limit = len(mandatory+'\nSource text follows:\n\n'+source)
    prompt, budget = fit_natural(CharacterTokenizer(),msg,limit)
    assert prompt.endswith(source)
    assert budget['hints_kept'] == 0 and budget['hints_total'] == 1
    with pytest.raises(EncoderBudgetError) as error:
        fit_natural(CharacterTokenizer(),msg,limit-1)
    assert error.value.diagnostic['profile'] == 'mandatory-natural-v1'
    assert error.value.diagnostic['input_tokens'] == limit


def test_experimental_format_refuses_adapters_before_loading(owned_tmp):
    with pytest.raises(ValueError,match='unadapted'):
        LocalBackend('google/flan-t5-small',adapter='not-a-real-adapter',encoder_prompt_profile=NATURAL)
    with pytest.raises(ValueError,match='unadapted'):
        run(owned_tmp/'fixture',owned_tmp/'result',model='google/flan-t5-small',
            revision='a'*40,adapter_run=owned_tmp/'adapter',encoder_prompt_profile=NATURAL)


def test_development_fixture_does_not_reuse_promotion_holdout():
    development = development_cases()
    assert len(development) == 17
    assert not {r['source_id'] for r in development} & {r['source_id'] for r in cases()}
    assert all(r['provenance']['rights'] == 'evaluation-only' for r in development)


def report(profile,tokens):
    natural = profile == NATURAL
    settings = {'max_tokens':256,'seed':42,'greedy':True,'temperature':None,'top_p':None,
                'max_input_tokens':1024,'protocol':'prompt-experiment-v1' if natural else 'diagnostic-v2'}
    if natural:
        settings['encoder_prompt_profile'] = NATURAL
    return {'fixture_sha256':'x','model':'google/flan-t5-small','revision':'a'*40,
            'device':'cpu','quantize':False,'stage':'prompted','adapter_sha256':None,
            'generation_settings':settings,'total':1,'distinct_sources':1,'completed':1,
            'structural_passes':1,'changed_passes':1,'generation_seconds':.1,
            'cases':[{'case_id':'x','source_id':'s','source':'A sentence.',
                      'style':{},'output':'Another sentence.','validation':{'passed':True,'errors':[],'warnings':[]},
                      'encoder_prompt_budget':{'profile':profile,'input_tokens':tokens}}]}


def test_experiment_comparison_is_not_qualification():
    legacy,natural = report('legacy-v1',450),report(NATURAL,300)
    result = compare_profiles(legacy,natural)
    assert result['median_tokens_saved'] == 150
    assert result['delta']['structural_passes'] == 0
    assert not result['promotion_authorized']
    natural['generation_settings']['seed'] = 43
    with pytest.raises(ValueError,match='settings differ'):
        compare_profiles(legacy,natural)
