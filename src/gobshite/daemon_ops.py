"""Versioned, typed service operations; never accept shell commands or raw argv."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path, PurePosixPath
import re
from dataclasses import asdict

from .workbench import ModelSettings, request

# Deliberately explicit. New CLI operations must opt in to the API contract.
CLI_OPERATIONS = frozenset('''styles seed regional-seed dialects lexicon-sources lexicon-import
regional-plan corpus-sources corpus-seed corpus-plan corpus-teachers corpus-coverage lexicon-audit
prompt validate lexicon prepare generate batch-plan batch-run batch-status batch-export ensemble-plan
review-init review-import review-list review-status review-decide review-prefer review-export
train models hardware-probe train-dpo benchmark-plan benchmark-run benchmark-compare export-adapter
qualify rewrite-batch prosody seed-train seed-reload'''.split())
NATIVE_OPERATIONS = frozenset(('rewrite', 'model-load', 'model-unload', 'queue-for-review', 'geezer-transcribe', 'geezer-propose-pairs', 'geezer-acquire-media', 'geezer-transcribe-turns', 'regional-ingest', 'audio-clip-capture', 'audio-clip-analyse'))
# The raw CLI rewrite is also available (e.g. explicit hosted inference).
ALIASES = {'rewrite-cli': 'rewrite'}
OPERATIONS = CLI_OPERATIONS | NATIVE_OPERATIONS | ALIASES.keys()


def workspace_path(root: Path, value: str, *, internal=False) -> Path:
    """API paths are workspace-relative POSIX spellings, with no links or private state."""
    root = Path(root).resolve()
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise ValueError('Expected a workspace-relative path')
    if internal and Path(value).is_absolute():
        try:
            value = Path(value).relative_to(root).as_posix()
        except ValueError:
            raise ValueError('Path outside workspace') from None
    p = PurePosixPath(value)
    if p.is_absolute() or p.as_posix() != value or value == '.' or '\\' in value or ':' in value:
        raise ValueError('Expected a canonical workspace-relative path')
    current = root
    for part in p.parts:
        if (part in ('.', '..') or part.casefold() == '.gobshite' or part.endswith((' ', '.'))
                or any(ord(c) < 32 or c in '<>"|?*' for c in part)
                or part.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}):
            raise ValueError('Unsafe workspace path')
        current /= part
        if current.is_symlink() or current.is_junction():
            raise ValueError('Workspace links are not supported')
    if not current.resolve().is_relative_to(root):
        raise ValueError('Path outside workspace')
    return current


def model_name(root: Path, value: str, *, internal=False) -> str:
    # Absolute server-generated paths can occur in durable journals. Clients use
    # relative paths, or explicit Hub IDs, never arbitrary absolute paths.
    path = workspace_path(root, value, internal=internal)
    if path.exists():
        if not path.is_dir():
            raise ValueError('Local model must be a directory')
        return str(path)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*(?:/[A-Za-z0-9][A-Za-z0-9_.-]*)?', value):
        raise ValueError('Model must be a Hub ID or an existing workspace directory')
    return value


def _parsers():
    from .cli import build_parser
    parser = build_parser()
    return parser, next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices


def _actions(command):
    _, sub = _parsers()
    return [a for a in sub[command]._actions if a.dest not in ('help', 'stdin')]


def _boolean(a):
    return isinstance(a, (argparse._StoreTrueAction, argparse._StoreFalseAction, argparse.BooleanOptionalAction))


def _multiple(a):
    return isinstance(a, argparse._AppendAction) or a.nargs in ('+', '*')


def describe() -> dict:
    operations = {}
    _, parsers = _parsers()
    for name in sorted(CLI_OPERATIONS | ALIASES.keys()):
        command = ALIASES.get(name, name)
        fields = {}
        for a in parsers[command]._actions:
            if a.dest in ('help', 'stdin'):
                continue
            kind = 'boolean' if _boolean(a) else 'integer' if a.type is int else 'number' if a.type is float else 'string'
            schema = {'type': kind}
            if a.choices is not None:
                schema['enum'] = list(a.choices)
            if a.type is Path or a.dest == 'adapter':
                schema['format'] = 'workspace-path'
            if _multiple(a):
                schema = {'type': 'array', 'items': schema}
            if a.default is not None and a.default != argparse.SUPPRESS:
                schema['default'] = a.default
            schema['required'] = a.required or not a.option_strings
            if a.help:
                schema['description'] = a.help
            fields[a.dest] = schema
        operations[name] = {'kind': 'job', 'parameters': fields}
    fields = {'source': {'type': 'string', 'required': True}, 'style': {'type': 'object'},
              'candidates': {'type': 'integer', 'minimum': 1, 'maximum': 8}, 'lyrics': {'type': 'boolean'},
              'model': {'type': 'object', 'description': 'ModelSettings overrides; local model/adapter paths relative to workspace'}}
    operations.update({'rewrite': {'kind': 'resident-model-job', 'parameters': fields},
                       'model-load': {'kind': 'resident-model-job', 'parameters': {'model': fields['model']}},
                       'model-unload': {'kind': 'resident-model-job', 'parameters': {}},
                       'queue-for-review': {'kind': 'job', 'parameters': {'job_id': {'type': 'string', 'required': True},
                                                                            'journal': {'type': 'string', 'format': 'workspace-path', 'required': True}}}})
    operations['geezer-transcribe'] = {'kind': 'local-asr-job', 'parameters': {
        'item_id': {'type':'string','required':True}, 'audio': {'type':'string','format':'workspace-path','required':True},
        'asr_model': {'type':'string','format':'workspace-path','required':True},
        'start_ms': {'type':'integer','required':True}, 'end_ms': {'type':'integer','required':True},
        'device': {'type':'string','enum':['cpu','cuda'],'default':'cpu'},
        'vad_mode': {'type':'string','enum':['speech','full'],'default':'speech'},
        **{k:{'type':'string','required':True} for k in ('grant_id','dialect','segment_id','era','register','material_kind','attribution_evidence')},
        'speaker_confirmed': {'type':'boolean','required':True}, 'year':{'type':'integer'}, 'context':{'type':'string'},'clip_grant_id':{'type':'string','description':'Optional separate audio retention permission'}}}
    operations['geezer-propose-pairs']={'kind':'local-model-job','parameters':{'samples':{'type':'array','required':True,'description':'1–32 approved sample IDs with exact revisions'},'model':fields['model']}}
    operations['geezer-acquire-media']={'kind':'approved-media-job','parameters':{k:{'type':'string','required':True} for k in ('asset_key','item_id','grant_id')}}
    operations['geezer-transcribe-turns']={'kind':'local-asr-job','parameters':{**{k:{'type':'string','required':True} for k in ('asset_id','asr_model','dialect','era','register','material_kind')},'turns':{'type':'array','required':True,'description':'1–32 ordered explicitly attributed ranges; optional clip_grant_id per turn'},'device':{'enum':['cpu','cuda']},'vad_mode':{'enum':['speech','full']},'year':{'type':'integer'}}}
    operations['audio-clip-capture']={'kind':'reference-audio-job','parameters':{**{k:{'type':'string','required':True} for k in ('grant_id','audio','label','note')},**{k:{'type':'integer','required':True} for k in ('start_ms','end_ms')},'sample_id':{'type':'string'}}}
    operations['audio-clip-analyse']={'kind':'reference-audio-job','parameters':{**{k:{'type':'string','required':True} for k in ('grant_id','audio')},**{k:{'type':'integer','required':True} for k in ('start_ms','end_ms')},'sample_id':{'type':'string'}}}
    operations['regional-ingest']={'kind':'scheduled-intake-job','parameters':{k:{'type':'string','required':True} for k in ('plan_id','fingerprint')}}
    return operations


def _value(a, value, root, params):
    if a.type is int:
        if type(value) is not int:
            raise ValueError(f'{a.dest} must be an integer')
    elif a.type is float:
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f'{a.dest} must be a finite number')
    elif not isinstance(value, str) or '\x00' in value or len(value) > 200_000:
        raise ValueError(f'{a.dest} must be text')
    if a.choices is not None and value not in a.choices:
        raise ValueError(f'Unknown {a.dest} choice')
    if a.type is Path or a.dest == 'adapter':
        return str(workspace_path(root, value))
    if a.dest == 'model' and params.get('backend', 'local') != 'flowproviders':
        return model_name(root, value)
    return str(value)


def policy(params, *, allow_hosted, allow_download):
    if params.get('allow_hosted') and not allow_hosted:
        raise PermissionError('Daemon was not started with hosted calls enabled')
    if params.get('download') and not allow_download:
        raise PermissionError('Daemon was not started with downloads enabled')


def cli_args(root: Path, name: str, params: dict, *, allow_hosted=False, allow_download=False) -> list[str]:
    if name not in CLI_OPERATIONS | ALIASES.keys() or not isinstance(params, dict):
        raise ValueError('Unknown operation or invalid parameters')
    command = ALIASES.get(name, name)
    actions = _actions(command)
    if set(params) - {a.dest for a in actions}:
        raise ValueError('Unknown operation parameter')
    policy(params, allow_hosted=allow_hosted, allow_download=allow_download)
    argv, flags = [command], []
    for a in actions:
        if a.dest not in params:
            if a.required or not a.option_strings:
                raise ValueError(f'Missing required parameter {a.dest}')
            continue
        value = params[a.dest]
        if _boolean(a):
            if type(value) is not bool:
                raise ValueError(f'{a.dest} must be boolean')
            if isinstance(a, argparse.BooleanOptionalAction):
                flags.append(next(o for o in a.option_strings if o.startswith('--no-') != value))
            elif value != a.default:
                flags.append(a.option_strings[0])
            continue
        values = value if _multiple(a) else [value]
        if not isinstance(values, list) or not values or len(values) > 1000:
            raise ValueError(f'Invalid array for {a.dest}')
        for v in values:
            string = _value(a, v, root, params)
            if a.option_strings:
                flags.append(f'{a.option_strings[0]}={string}')
            else:
                if string.startswith('-'):
                    raise ValueError('Positional parameter cannot start with a dash')
                argv.append(string)
    argv += flags
    # Also check mutually exclusive groups and required CLI options. No SystemExit
    # or parser diagnostics should reach the HTTP handler's stderr.
    parser, sub = _parsers()
    def error(_message):
        raise ValueError('Invalid parameter combination for operation')
    for p in [parser, *sub.values()]:
        p.error = error
    parser.parse_args(argv)
    if command in ('generate', 'rewrite') and params.get('backend') == 'flowproviders' and not params.get('allow_hosted'):
        raise PermissionError('Hosted inference requires per-job allow_hosted=true')
    return argv


def check_teacher_paths(root: Path, name: str, params: dict, *, allow_hosted: bool):
    """Validate indirect teacher configuration before dispatch; plans never bill."""
    if name in ('ensemble-plan', 'corpus-teachers'):
        teachers = json.loads(workspace_path(root, params['teachers']).read_text(encoding='utf-8-sig'))
        if not isinstance(teachers, list):
            raise ValueError('Expected teacher array')
    elif name == 'batch-run':
        from .batch import teacher_config
        teachers = [teacher_config(workspace_path(root, params['journal']))]
    else:
        return
    for teacher in teachers:
        if teacher.get('backend', 'local') == 'flowproviders':
            if name == 'batch-run' and not (allow_hosted and params.get('allow_hosted')):
                raise PermissionError('Hosted teacher requires daemon and per-job consent')
        else:
            model_name(root, teacher['model'], internal=True)
            if teacher.get('adapter'):
                workspace_path(root, teacher['adapter'], internal=True)


def model_settings(root: Path, defaults: ModelSettings, overrides: dict, *, allow_download=False, internal=False) -> ModelSettings:
    if not isinstance(overrides, dict) or set(overrides) - set(asdict(defaults)):
        raise ValueError('Invalid model settings')
    options = {**asdict(defaults), **overrides}
    # The default is operator-configured. Per-request paths are confined.
    if 'model' in overrides:
        options['model'] = model_name(root, overrides['model'], internal=internal)
        if options['model'] != defaults.model:
            for key in ('adapter', 'revision'):
                if key not in overrides:
                    options[key] = None
    if overrides.get('adapter') is not None:
        options['adapter'] = str(workspace_path(root, overrides['adapter'], internal=internal))
    policy(options, allow_hosted=False, allow_download=allow_download)
    return ModelSettings(**options)


def native_params(root, name, params, defaults, *, allow_download=False):
    if not isinstance(params, dict):
        raise ValueError('Expected parameter object')
    params = dict(params)
    if name in ('rewrite', 'model-load'):
        settings = model_settings(root, defaults, params.pop('model', {}), allow_download=allow_download)
        if name == 'rewrite':
            request(params)
        elif params:
            raise ValueError('Unexpected model-load parameter')
        params['model'] = asdict(settings)  # freeze effective settings before durable enqueue
    elif name == 'model-unload':
        if params:
            raise ValueError('model-unload takes no parameters')
    elif name == 'queue-for-review':
        if set(params) != {'job_id', 'journal'} or not isinstance(params['job_id'], str) or not re.fullmatch('[0-9a-f]{32}', params['job_id']):
            raise ValueError('Expected completed rewrite job_id and journal')
        workspace_path(root, params['journal'])
    elif name == 'geezer-propose-pairs':
        settings=model_settings(root,defaults,params.pop('model',{}),allow_download=False)
        samples=params.get('samples')
        if set(params)!={'samples'} or not isinstance(samples,list) or not 1<=len(samples)<=32 or any(not isinstance(x,dict) or set(x)!={'id','revision'} or not isinstance(x['id'],str) or not re.fullmatch('[0-9a-f]{32}',x['id']) or type(x['revision']) is not int or x['revision']<0 for x in samples):
            raise ValueError('Expected 1–32 sample IDs and exact revisions')
        params['model']=asdict(settings)
    elif name == 'audio-clip-capture':
        from .audio_clips import capture_params
        params=capture_params(root,params)
    elif name == 'audio-clip-analyse':
        from .audio_clips import acoustic_params
        params=acoustic_params(root,params)
    elif name == 'regional-ingest':
        from .regional_pipeline import job_params
        params=job_params(params)
    elif name == 'geezer-acquire-media':
        from .geezer_media import acquire_params
        params=acquire_params(params)
    elif name == 'geezer-transcribe-turns':
        from .geezer_media import turn_params
        params=turn_params(root,params)
    elif name == 'geezer-transcribe':
        from .geezer_transcribe import params as asr_params
        params = asr_params(root, params)
    else:
        raise ValueError('Unknown native operation')
    return params
