"""Independent, fixed-source comparison fixtures; automatic scores are not humour ratings."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import time
from pathlib import Path

from .dataset import read_jsonl, source_id, write_jsonl
from .encoder_prompts import LEGACY, PROFILES
from .dpo import sha256
from .prompt import messages
from .style import DIALECTS, ERAS, Style
from .validate import validate

SOURCES = (
    ('The lift stopped between floors, but nobody was injured. Engineers are investigating the cause.', ('lift',)),
    ('The parcel should arrive on Thursday, although the supplier has not confirmed the date.', ('Thursday',)),
    ('1. The workshop has 6 spare cables.\n2. Check the blue cabinet before ordering more.', ('blue cabinet',)),
    ('## Update\nThe new pump is quieter.\n\n## Warning\nDo not open the valve while the pump is running.', ()),
    ('Maya said the rehearsal might move to Friday. The venue has not made a final decision.', ('Maya', 'Friday')),
    ('The display works, but the battery does not charge. The repair costs £35.', ('£35',)),
    ('The bridge is shut until the inspection ends.\nWe took the long way home with our friends.', ()),
    ('The library opens at noon. Check https://example.org/library before setting off.', ()),

    ('The allotment committee postponed the vote until the treasurer returns.', ()),
    ('Nadia booked 3 seats, but the confirmation still has not arrived.', ('Nadia',)),
    ('The cafe will reopen on Tuesday if the electrician finishes the work.', ('Tuesday',)),
    ('A small crack appeared in the window. No glass fell onto the pavement.', ()),
    ('The bus driver found a red umbrella beneath the back seat.', ('red umbrella',)),
    ('The new timetable starts on 14 March. The old fares remain unchanged.', ('14 March',)),
    ('The council has not approved the proposed footpath. Consultation closes next month.', ()),
    ('The kettle takes longer to boil since the filter was replaced.', ()),
    ('Ravi left the keys with the receptionist before going upstairs.', ('Ravi',)),
    ('Only 2 of the 9 boxes arrived. The rest may be delayed.', ()),
    ('The museum offers free entry on Sundays but charges for the guided tour.', ('Sundays',)),
    ('The rehearsal was cancelled because the hall was flooded, not because the band withdrew.', ()),
    ('A neighbour offered to water the plants while we were away.', ()),
    ('The invoice is £72.50, including delivery but excluding installation.', ('£72.50',)),
    ('The ferry cannot sail until the harbour authority gives permission.', ()),
    ('The photograph shows the old station before the platform was rebuilt.', ()),
    ('## Notice\nThe printer is working again.\n\n## Request\nPlease leave the paper tray closed.', ()),
    ('- Collect the spare lock.\n- Return the receipt to reception.', ()),
    ('The pond froze overnight. The ducks gathered beside the unfrozen patch.', ()),
    ('We might need a bigger table, although everyone has a seat for now.', ()),
    ('The parcel weighs 4.2 kg and must be stored upright.', ('4.2 kg',)),
    ('The caretaker heard a noise in the corridor but did not see anyone.', ()),
    ('Aisha said the meeting ended before the final item was discussed.', ('Aisha',)),
    ('The shop has sold out of the green paint. Blue is still available.', ()),
    ('The seedlings survived the storm, but several pots were overturned.', ()),
    ('The estimate covers labour only. Materials will be charged separately.', ()),
    ('The alarm was tested at 10:30 and no fault was found.', ('10:30',)),
    ('The choir practised the chorus twice before moving on to the verse.', ()),
    ('The delivery address is unchanged. Please use https://example.org/returns for returns.', ()),
    ('1. Switch off the lamp.\n2. Wait until the bulb is cool.\n3. Remove the shade.', ()),
    ('The wind dropped before sunset, so the organisers kept the outdoor stall open.', ()),
    ('Nobody has confirmed whether the missing folder contains the signed agreement.', ()),
)


def cases() -> list[dict]:
    rows = []
    def add(case_id, i, **kwargs):
        source, terms = SOURCES[i % len(SOURCES)]
        style = Style(protected_terms=terms, **kwargs)
        rows.append({'case_id': case_id, 'source_id': source_id(source), 'source': source, 'style': style.to_dict(),
                     'provenance': {'origin': 'original independent benchmark fixture', 'rights': 'evaluation-only'}})
    # Same neutral and crude source per target, with 40 independent source texts.
    for i, dialect in enumerate(DIALECTS):
        add(f'{dialect}-neutral', i, dialect=dialect, stupidity=0, vulgarity=0, absurdity=0,
            metaphor=0, rhyme=0, alliteration=0, invented_words=0)
        add(f'{dialect}-crude', i, dialect=dialect, stupidity=90, vulgarity=85, absurdity=85)
    for i, era in enumerate(ERAS):
        add(f'era-{era}', i, era=era, register='theatrical' if era == 'shakespearean' else 'general')
    for i, dialect in enumerate(('east-end-cockney', 'brighton-town-boy', 'scouse')):
        add(f'fusion-{dialect}', i, era='shakespearean', year=1600, authenticity='fusion', fusion_era='contemporary', fusion_dialect=dialect, register='theatrical')
    return rows


def load_cases(path: Path) -> list[dict]:
    rows = read_jsonl(path)
    if not rows:
        raise ValueError('Benchmark has no cases')
    ids = set()
    for row in rows:
        cid, source = row['case_id'], row['source']
        if not isinstance(cid, str) or not cid or cid in ids or not isinstance(source, str) or not source.strip() or source_id(source) != row['source_id']:
            raise ValueError('Invalid or duplicate benchmark case')
        Style.from_dict(row['style'])
        ids.add(cid)
    return rows


def check_disjoint(rows, dataset_dir: Path) -> None:
    names = ['train', 'eval']
    dpo_files = [(dataset_dir / f'dpo-{n}.jsonl').is_file() for n in names]
    if any(dpo_files) and not all(dpo_files):
        raise ValueError('Incomplete DPO split')
    if all(dpo_files):
        names += ['dpo-train', 'dpo-eval']
    from .dpo import _source
    training_sources = {}
    for name in names:
        for row in read_jsonl(dataset_dir / f'{name}.jsonl'):
            source, _ = _source(row)
            training_sources[row['source_id']] = source
    from .source_clusters import clusters
    targets = {r['source_id']: r['source'] for r in rows}
    groups = clusters([(k, v, None) for k, v in (training_sources | targets).items()])
    if {groups[k] for k in training_sources} & {groups[k] for k in targets}:
        raise ValueError('Benchmark source overlaps training/evaluation data (exact or lexical near-duplicate)')


def evaluate(rows: list[dict], backend) -> dict:
    results = []
    groups = defaultdict(lambda: {'cases': 0, 'completed': 0, 'structural_passes': 0, 'changed_passes': 0})
    for row in rows:
        style, source = Style.from_dict(row['style']), row['source']
        started = time.monotonic()
        item = {'case_id': row['case_id'], 'source_id': row['source_id'], 'source': source, 'style': row['style']}
        try:
            output = backend.generate(messages(source, style))
            verdict = validate(source, output, style).to_dict()
            item.update(output=output, validation=verdict)
        except (RuntimeError, ValueError, OSError) as exc:
            item['error'] = type(exc).__name__
        item['generation'] = getattr(backend, 'last_generation', None)
        item['encoder_prompt_budget'] = getattr(backend, 'last_prompt_budget', None)
        item['seconds'] = time.monotonic() - started
        results.append(item)
        group = groups[style.dialect]
        group['cases'] += 1
        group['completed'] += int('output' in item)
        group['structural_passes'] += int(item.get('validation', {}).get('passed', False))
        group['changed_passes'] += int(item.get('validation', {}).get('passed', False) and 'unchanged_output' not in item['validation']['warnings'])
    return {'cases': results, 'by_dialect': dict(groups), 'total': len(rows),
            'completed': sum(x['completed'] for x in groups.values()), 'structural_passes': sum(x['structural_passes'] for x in groups.values()),
            'changed_passes': sum(x['changed_passes'] for x in groups.values()),
            'generation_seconds': sum(x['seconds'] for x in results), 'quality_certified': False,
            'distinct_sources': len({r['source_id'] for r in rows}),
            'limitations': 'Structural/protected-token checks only. Meaning, humour, dialect authenticity, originality and prosody require blinded human evaluation. Exact and lexical overlap checks cannot detect all paraphrases.'}


def compare(paths: list[Path]) -> dict:
    if len(paths) < 2:
        raise ValueError('At least two benchmark reports required')
    reports = [json.loads(path.read_text(encoding='utf-8')) for path in paths]
    first = reports[0]
    keys = [r['case_id'] for r in first['cases']]
    if any(r['fixture_sha256'] != first['fixture_sha256'] or r['generation_settings'] != first['generation_settings'] or [x['case_id'] for x in r['cases']] != keys for r in reports[1:]):
        raise ValueError('Compare identical fixture, cases and generation settings')
    # Deterministic blinded alternatives per case; mapping stored separately from output text.
    blinded = []
    mapping = []
    for i, key in enumerate(keys):
        order = sorted(range(len(reports)), key=lambda j: hashlib.sha256(f'{key}:{j}'.encode()).hexdigest())
        choices, labels = [], {}
        for n, j in enumerate(order):
            choice = reports[j]['cases'][i]
            label = f'Option {n+1}'
            choices.append({'label': label, **{k: choice[k] for k in ('output', 'validation', 'error') if k in choice}})
            labels[label] = j
        blinded.append({'case_id': key, 'source': first['cases'][i]['source'], 'style': first['cases'][i]['style'], 'alternatives': choices})
        mapping.append({'case_id': key, 'report_index': labels})
    return {'fixture_sha256': first['fixture_sha256'], 'blinded_cases': blinded, 'unblinding_key': mapping,
            'models': [{'index': i, **{k: r[k] for k in ('model', 'revision', 'stage', 'total', 'completed', 'structural_passes', 'changed_passes', 'generation_seconds', 'cuda_peak_allocated_bytes') if k in r}} for i, r in enumerate(reports)],
            'quality_certified': False, 'limitations': 'No automatic winner. Hide the unblinding key and model summary during human review.'}


def run(fixture: Path, output: Path, *, model: str, revision: str, adapter_run: Path | None = None,
        dataset_dir: Path | None = None, download: bool = False, quantize: bool = False, max_tokens: int = 256, seed: int = 42, device: str = "auto", greedy: bool = False, max_input_tokens: int = 1024,
        encoder_prompt_profile: str = LEGACY) -> dict:
    from .qualify import pinned_revision, save_json
    from .backends import LocalBackend
    from .dpo import fingerprint_adapter
    if encoder_prompt_profile not in PROFILES or (encoder_prompt_profile != LEGACY and adapter_run is not None):
        raise ValueError('Experimental encoder prompt requires an unadapted model')
    rows = load_cases(fixture)
    resolved = pinned_revision(model, revision)
    if output.exists() or max_tokens <= 0:
        raise ValueError('New report path and positive output token budget required')
    if dataset_dir is not None:
        check_disjoint(rows, dataset_dir)
    adapter, stage, parent = None, 'prompted', None
    if adapter_run is not None:
        if dataset_dir is None or resolved is None:
            raise ValueError('Adapter benchmark requires pinned Hub revision and --training-export')
        parent = json.loads((adapter_run / 'run.json').read_text(encoding='utf-8'))
        if parent['model'] != model or parent.get('resolved_revision') != resolved or parent.get('qlora') != quantize:
            raise ValueError('Benchmark base revision or quantization differs from training run')
        stage = parent.get('stage', 'sft')
        if stage not in ('sft', 'dpo') or parent.get('global_step', 0) < 1:
            raise ValueError('Expected completed SFT/DPO run')
        names = ('train', 'eval', 'dpo-train', 'dpo-eval') if stage == 'dpo' else ('train', 'eval')
        for name in names:
            expected = parent['dataset_sha256'][name] if stage == 'dpo' else parent[f'{name}_sha256']
            if sha256(dataset_dir / f'{name}.jsonl') != expected:
                raise ValueError('Benchmark training-export does not match adapter run')
        adapter = adapter_run / 'adapter'
        if parent.get('adapter_sha256') and fingerprint_adapter(adapter) != parent['adapter_sha256']:
            raise ValueError('Adapter hash mismatch')
    import torch
    from .models import resolve_device
    actual = resolve_device(torch, device, quantize)
    cuda = actual == "cuda"
    if cuda:
        torch.cuda.reset_peak_memory_stats()
    before = time.monotonic()
    backend = LocalBackend(model, adapter=str(adapter) if adapter else None, revision=resolved, download=download,
                           quantize=quantize, max_tokens=max_tokens, seed=seed, device=actual, do_sample=not greedy, max_input_tokens=max_input_tokens,
                           **({'encoder_prompt_profile': encoder_prompt_profile} if encoder_prompt_profile != LEGACY else {}))
    if resolved and backend.resolved_revision != resolved:
        raise ValueError('Loaded revision differs from pinned model')
    load_seconds = time.monotonic() - before
    report = evaluate(rows, backend)
    report.update(model=model, revision=backend.resolved_revision, stage=stage, fixture_sha256=sha256(fixture),
                  generation_settings={'max_tokens': max_tokens, 'seed': seed, 'temperature': None if greedy else .8, 'top_p': None if greedy else .9,
                                       'greedy': greedy, 'max_input_tokens': max_input_tokens, 'protocol': 'diagnostic-v2'},
                  exact_training_overlap_checked=dataset_dir is not None, quantize=quantize, load_seconds=load_seconds,
                  device=str(backend.model.device), cuda_peak_allocated_bytes=torch.cuda.max_memory_allocated() if cuda else None,
                  adapter_sha256=fingerprint_adapter(adapter) if adapter else None)
    if encoder_prompt_profile != LEGACY:
        report['generation_settings'].update(protocol='prompt-experiment-v1', encoder_prompt_profile=encoder_prompt_profile)
    output.parent.mkdir(parents=True, exist_ok=True)
    save_json(output, report)
    return {k: v for k, v in report.items() if k not in ('cases', 'by_dialect')}
