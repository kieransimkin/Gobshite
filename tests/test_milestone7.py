"""CPU device selection and offline seed training; no pretrained downloads."""
import json
from types import SimpleNamespace

import pytest

from gobshite import qualify
from gobshite.models import device_metrics, resolve_device
from gobshite.cli import main
from gobshite.dataset import prepare, write_jsonl
from importlib.resources import files


def test_cpu_device_is_explicit():
    # A CPU request must not touch CUDA, even on a machine with a GPU.
    def forbidden():
        pytest.fail('CPU must not access CUDA')
    torch = SimpleNamespace(cuda=SimpleNamespace(is_available=forbidden), __version__='test',
                            version=SimpleNamespace(cuda='test'))
    assert resolve_device(torch, 'cpu') == 'cpu'
    assert device_metrics(torch, 'cpu')['cuda_peak_reserved_bytes'] is None
    with pytest.raises(ValueError, match='requires CUDA'):
        resolve_device(torch, 'cpu', True)
    torch.cuda.is_available = lambda: False
    assert resolve_device(torch, 'auto') == 'cpu'
    with pytest.raises(RuntimeError, match='no implicit CPU fallback'):
        resolve_device(torch, 'cuda')


def test_cpu_qualification_propagates_device(owned_tmp, monkeypatch):
    env = {'cuda_available': False, 'packages': {name: 'test' for name in qualify.PACKAGES}}
    env['packages']['bitsandbytes'] = None
    monkeypatch.setattr(qualify, 'environment', lambda: env)
    sha = 'b'*40
    calls = []
    def stage(name, root, args):
        calls.append((name, args))
        assert args[args.index('--device')+1] == 'cpu'
        assert '--quantize' not in args and '--qlora' not in args
        if name == 'train':
            assert '--no-qlora' in args
            (root/'training').mkdir()
            qualify.save_json(root/'training'/'run.json', {'resolved_revision': sha, 'global_step': 2,
                             'train_metrics': {'train_loss': 1.}, 'eval_metrics': {'eval_loss': 2.}})
        else:
            qualify.save_json(root/f'{name}.json', {'revision': sha, 'all_generations_completed': True,
                                                   'all_structural_checks_passed': False})
        return {'stage': name, 'returncode': 0}
    monkeypatch.setattr(qualify, 'run_stage', stage)
    root = owned_tmp/'cpu'
    assert qualify.qualify(root, model='google/flan-t5-small', revision=sha, download=False,
                           qlora=False, max_length=1024, device='cpu') == 2
    report = json.loads((root/'qualification.json').read_text())
    assert report['runtime_device'] == 'cpu' and report['checks']['two_optimizer_steps']
    assert report['status'] == 'failed'  # engineering steps do not excuse structural failures
    assert [name for name, _ in calls] == ['baseline', 'train', 'reload']
    assert main(['qualify', str(owned_tmp/'invalid'), '--revision', sha, '--device', 'cpu']) == 1
    assert not (owned_tmp/'invalid').exists()


def test_gpu_inventory_is_physical_and_optional(monkeypatch):
    monkeypatch.setattr(qualify.subprocess, 'run', lambda *a, **k: SimpleNamespace(
        returncode=0, stdout='0, GPU-123, NVIDIA RTX 4060 Ti, 8188, 950, 7238, 555.1\n'))
    report = qualify.gpu_inventory()
    assert report['physical_devices'][0]['free_mib'] == 950
    assert report['physical_devices'][0]['physical_index'] == 0
    def unavailable(*a, **k):
        raise FileNotFoundError()
    monkeypatch.setattr(qualify.subprocess, 'run', unavailable)
    assert qualify.gpu_inventory()['status'] == 'unavailable'


def test_seed_experiment_actual_training_and_reload(owned_tmp):
    torch = pytest.importorskip('torch')
    pytest.importorskip('safetensors')
    from gobshite.seed_experiment import run, reload
    previous = torch.get_num_threads()
    try:
        root = owned_tmp/'seed'
        report = run(root, steps=2, threads=1)
        assert report['steps'] == 2 and report['train_examples'] + report['eval_examples'] == 55
        assert report['train_source_groups'] + report['eval_source_groups'] == 22
        assert report['pretrained'] is False and report['quality_certified'] is False
        assert report['heldout']['total'] == report['eval_examples']
        assert report['final']['train_loss'] < report['initial']['train_loss']
        assert reload(root)['output_parity']
        (root/'eval.jsonl').write_bytes((root/'eval.jsonl').read_bytes() + b'\n')
        with pytest.raises(ValueError, match='hash mismatch'):
            reload(root)
    finally:
        torch.set_num_threads(previous)


def test_cpu_huggingface_sft_and_reload(owned_tmp):
    """Run real Trainer and PEFT on a tiny local T5, not a downloaded model."""
    torch = pytest.importorskip('torch')
    pytest.importorskip('transformers')
    pytest.importorskip('peft')
    pytest.importorskip('accelerate')
    from tokenizers import Tokenizer
    from tokenizers.models import WordLevel
    from tokenizers.pre_tokenizers import Whitespace
    from transformers import PreTrainedTokenizerFast, T5Config, T5ForConditionalGeneration
    from gobshite.train import train_sft
    from gobshite.backends import LocalBackend
    previous = torch.get_num_threads()
    torch.set_num_threads(1)
    try:
        base = owned_tmp/'base'
        tok = Tokenizer(WordLevel({'[PAD]':0, '[UNK]':1, '[EOS]':2, 'The':3, 'is':4, 'a':5, 'plan':6, '.':7}, unk_token='[UNK]'))
        tok.pre_tokenizer = Whitespace()
        fast = PreTrainedTokenizerFast(tokenizer_object=tok, unk_token='[UNK]', pad_token='[PAD]', eos_token='[EOS]')
        fast.save_pretrained(base)
        model = T5ForConditionalGeneration(T5Config(vocab_size=len(fast), d_model=16, d_ff=32, num_layers=1,
                 num_decoder_layers=1, num_heads=2, d_kv=8, pad_token_id=0, eos_token_id=2, decoder_start_token_id=0))
        model.save_pretrained(base)
        del model
        seed = files('gobshite.data').joinpath('seed.jsonl').read_text(encoding='utf-8')
        train, evaluation = prepare([json.loads(line) for line in seed.splitlines()])
        tr, ev = owned_tmp/'train.jsonl', owned_tmp/'eval.jsonl'
        write_jsonl(tr, train[:2]); write_jsonl(ev, evaluation[:1])
        out = owned_tmp/'sft'
        train_sft(tr, ev, out, model=str(base), qlora=False, device='cpu', rank=2,
                  max_length=4096, max_steps=2, gradient_accumulation=1)
        report = json.loads((out/'run.json').read_text())
        assert report['global_step'] == 2 and report['runtime_device'] == 'cpu'
        assert report['cuda_peak_allocated_bytes'] is None
        assert (out/'adapter'/'adapter_model.safetensors').exists()
        backend = LocalBackend(str(base), adapter=str(out/'adapter'), device='cpu', max_tokens=4)
        assert str(backend.model.device) == 'cpu'
    finally:
        torch.set_num_threads(previous)
