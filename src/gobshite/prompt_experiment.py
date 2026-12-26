"""Paired offline base-model prompt experiment, deliberately not qualification."""
from __future__ import annotations

import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

from .benchmark import check_disjoint
from .dataset import source_id, write_jsonl
from .diagnostic_replay import smoke_cases, summarize
from .dpo import sha256
from .encoder_prompts import LEGACY, NATURAL, PROFILES
from .qualify import pinned_revision, save_json
from .style import Style


def development_cases():
    fixtures = [
        ('The gardener found a nest behind the shed and left it undisturbed.', Style(dialect='brighton-town-boy')),
        ('Our order was £18.40, including the service charge.', Style(dialect='east-end-cockney', protected_terms=('£18.40',))),
        ('Nobody knows whether the rain will stop before the match.', Style(dialect='scouse')),
        ('The keys are not in the drawer. Please check the coat pocket.', Style(dialect='geordie')),
        ('## News\nThe fountain is closed.\n\n## Reminder\nKeep the gate locked.', Style(dialect='brummie')),
        ('Ivy collected 4 notebooks from the office.', Style(dialect='mancunian', protected_terms=('Ivy',))),
        ('The landlord promised to repair the stairs but gave no date.', Style(era='victorian', authenticity='strict')),
        ('The baker has run out of flour, but the mill opens at dawn.', Style(era='tudor', authenticity='strict')),
        ('The bell rang twice before anyone answered the door.', Style(era='shakespearean', authenticity='fusion', fusion_era='contemporary', fusion_dialect='scouse')),
        ('- Wash the cup.\n- Put it on the shelf.', Style(dialect='glaswegian', vulgarity=0, absurdity=0)),
        ('The lamp is bright, the night is long,\nThe children sing a quiet song.', Style(dialect='bristolian', preserve_rhyme_scheme=True, preserve_syllables=True)),
        ('The map is available at https://example.org/maps. The route may change.', Style(dialect='norfolk')),
    ]
    extra = [{'case_id':f'prompt-dev-{i+1}', 'source_id':source_id(source), 'source':source,
              'style':style.to_dict(), 'provenance':{'origin':'original prompt-development fixture','rights':'evaluation-only'}}
             for i,(source,style) in enumerate(fixtures)]
    return smoke_cases() + extra


def compare_profiles(legacy, natural):
    if [r['case_id'] for r in legacy['cases']] != [r['case_id'] for r in natural['cases']]:
        raise ValueError('Prompt experiment cases differ')
    for key in ('fixture_sha256','model','revision','device','quantize','total'):
        if legacy[key] != natural[key]:
            raise ValueError('Prompt experiment reports are not comparable')
    def settings(report):
        return {k:v for k,v in report['generation_settings'].items()
                if k not in ('protocol','encoder_prompt_profile')}
    if settings(legacy) != settings(natural):
        raise ValueError('Decoding settings differ')
    if (legacy['generation_settings'].get('protocol') != 'diagnostic-v2'
            or natural['generation_settings'].get('protocol') != 'prompt-experiment-v1'
            or natural['generation_settings'].get('encoder_prompt_profile') != NATURAL
            or any(r.get('adapter_sha256') is not None or r.get('stage') != 'prompted' for r in (legacy,natural))):
        raise ValueError('Expected explicit unadapted legacy and natural reports')
    pairs = []
    for a,b in zip(legacy['cases'],natural['cases']):
        if any(a[k] != b[k] for k in ('source_id','source','style')):
            raise ValueError('Prompt experiment case inputs differ')
        p,q = a.get('encoder_prompt_budget') or {},b.get('encoder_prompt_budget') or {}
        if type(p.get('input_tokens')) is int and type(q.get('input_tokens')) is int:
            pairs.append({'case_id':a['case_id'],'legacy_tokens':p['input_tokens'],
                          'natural_tokens':q['input_tokens'],
                          'saved_tokens':p['input_tokens']-q['input_tokens']})
    return {'legacy':summarize(legacy),'natural':summarize(natural),
            'delta':{k:natural[k]-legacy[k] for k in ('completed','structural_passes','changed_passes')},
            'paired_input_tokens':pairs,
            'median_tokens_saved':statistics.median(p['saved_tokens'] for p in pairs) if pairs else None,
            'promotion_authorized':False,'quality_certified':False,
            'limitations':'Development-only comparison; token savings may reflect different retained hints. No adapter compatibility or held-out quality claim.'}


def experiment(output: Path, dataset: Path, *, model, revision, device='cuda', max_tokens=256,
               max_input_tokens=1024, seed=42, sampled=False, timeout=3600):
    if (device not in ('cpu','cuda') or not 1 <= max_tokens <= 4096
            or not 1 <= max_input_tokens <= 32768 or not 0 <= seed < 2**32
            or not 1 <= timeout <= 86400):
        raise ValueError('Invalid experiment runtime parameters')
    revision = pinned_revision(model,revision)
    if not revision:
        raise ValueError('Require a cached immutable Hub revision')
    output, dataset = output.resolve(), dataset.resolve(strict=True)
    if output.is_relative_to(dataset) or dataset.is_relative_to(output):
        raise ValueError('Use a fresh output directory outside the original dataset')
    rows = development_cases()
    check_disjoint(rows,dataset)
    output.mkdir(parents=True,exist_ok=False)
    fixture = output/'development.jsonl'
    write_jsonl(fixture,rows)
    receipt = {'schema':'gobshite.prompt-experiment.v1','status':'running','model':model,
               'revision':revision,'device':device,'stages':[], 'promotion_authorized':False,
               'quality_certified':False,'fixture_sha256':sha256(fixture)}
    path = output/'experiment.json'
    save_json(path,receipt)
    env = {**os.environ,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','PYTHONIOENCODING':'utf-8'}
    env.pop('GOBSHITE_API_TOKEN',None)
    reports = {}
    try:
        for profile in PROFILES:
            result = output/(profile+'.json')
            log = output/(profile+'.log')
            cmd = [sys.executable,'-m','gobshite','benchmark-run',str(fixture),str(result),
                   '--model',model,'--revision',revision,'--device',device,
                   '--training-export',str(dataset),'--max-tokens',str(max_tokens),
                   '--max-input-tokens',str(max_input_tokens),'--seed',str(seed),
                   '--encoder-prompt-profile',profile]
            if not sampled:
                cmd.append('--greedy')
            stage = {'profile':profile,'log':log.name,'report':result.name}
            start = time.monotonic()
            with log.open('xb') as stream:
                try:
                    proc = subprocess.run(cmd,stdout=stream,stderr=subprocess.STDOUT,env=env,
                                          timeout=timeout,check=False)
                    stage['returncode'] = proc.returncode
                except subprocess.TimeoutExpired:
                    stage.update(returncode=None,failure='timeout')
            stage['elapsed_seconds'] = time.monotonic()-start
            if stage['returncode'] == 0:
                try:
                    report = json.loads(result.read_text(encoding='utf-8'))
                    expected = {'max_tokens':max_tokens,'max_input_tokens':max_input_tokens,'seed':seed,
                                'greedy':not sampled,'temperature':.8 if sampled else None,
                                'top_p':.9 if sampled else None}
                    observed = {k:report['generation_settings'][k] for k in expected}
                    if (observed != expected or report['fixture_sha256'] != receipt['fixture_sha256']
                            or report['model'] != model or report['revision'] != revision
                            or report['device'].split(':')[0] != device or report['quantize']
                            or not report['exact_training_overlap_checked']
                            or [r['case_id'] for r in report['cases']] != [r['case_id'] for r in rows]):
                        raise ValueError('Experiment worker report mismatch')
                    reports[profile]=report
                    stage['sha256']=sha256(result)
                except (OSError,ValueError,KeyError,TypeError) as exc:
                    stage['failure']='invalid-report:'+type(exc).__name__
            receipt['stages'].append(stage)
            save_json(path,receipt)
        if len(reports)==2:
            receipt['comparison']=compare_profiles(reports[LEGACY],reports[NATURAL])
            receipt['status']='development-comparison-complete'
        else:
            receipt['status']='incomplete'
    except KeyboardInterrupt:
        receipt['status']='interrupted'
        raise
    except Exception as exc:
        receipt.update(status='failed',failure=type(exc).__name__)
        raise
    finally:
        save_json(path,receipt)
    print(path)
    return 0 if receipt['status']=='development-comparison-complete' else 2
