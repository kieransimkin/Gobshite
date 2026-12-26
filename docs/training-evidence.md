# M7 — first real training evidence and next hardware trial

## Measured offline seed experiment

This is a deliberately tiny randomly initialized byte-level Transformer, **not** a
pretrained Gobshite adapter or production model. It uses only the 49 existing
repository seed rows marked approved/original, split by source cluster (39 training
pairs from 13 groups and 10 evaluation pairs from 3 groups). These labels do not
certify native-speaker authenticity. No pending candidate was promoted, no hosted
teacher was called, and no model was downloaded.

Reproduce in a fresh output directory, with CPU PyTorch and safetensors installed:

```sh
python -m pip install -e ".[smoke]"
python -m gobshite.seed_experiment train runs/seed-cpu --steps 120 --threads 2 --seed 42
python -m gobshite.seed_experiment reload runs/seed-cpu
```

Measured in the development environment (Linux, Python 3.13.5, PyTorch
2.10.0+cpu, safetensors 0.7.0):

| Metric | Result |
| --- | ---: |
| Parameters | 97,315 |
| Optimizer steps | 120 |
| Initial / final training byte cross-entropy | 5.8127 / 2.2547 |
| Initial / final held-out byte cross-entropy | 5.7915 / 2.6745 |
| Training loop time | 9.4 seconds |
| Completed held-out greedy generations within 160 bytes | 0 / 10 |
| Held-out exact matches / structural passes | 0 / 10 each |
| Reload loss and output parity (separate process) | passed |

The loss improved but the actual generations were repetitive and did not reach
EOS within the output budget. This is a **failed rewrite-quality experiment**,
not evidence of dialect learning. Teacher-forced byte loss cannot be compared
directly to the token loss of a pretrained model. The limited seed size and
from-scratch initialization make the result unsurprising. Use a pretrained
model and a substantially larger, reviewed dataset for practical rewrites.

The run directory contains `train.jsonl`, `eval.jsonl`, `experiment.json` (all
held-out outputs, environment, hashes and learning curve), `weights.safetensors`
and `reload.json`. Store these as experiment artifacts, not in Git. They are not
compatible with the normal LoRA loader. Runtime versions and CPU kernels can
change numerical results; the observed parity is for the tested environment.

## Pretrained model trial on Dragon

`gobshite hardware-probe` records runtime dependencies and CUDA visibility and,
when `nvidia-smi` is available, physical GPU UUID, index and free/used/total MiB.
Physical indices need not match logical CUDA indices. It does not kill other GPU
jobs, reserve VRAM, select a device or claim that reported free memory guarantees
training will fit. Inspect the report before choosing a model.

Start with [FLAN-T5 Small](https://huggingface.co/google/flan-t5-small), pinned to
[revision 2fc50d597467b0bfb5c6ae8d235fca759acc0c34](https://huggingface.co/google/flan-t5-small/tree/2fc50d597467b0bfb5c6ae8d235fca759acc0c34).
The exact revision is deliberately not a moving `main` reference. It is an 80M
parameter candidate, not a verified Gobshite model. Verify model licence and
install the correct PyTorch build for the selected device before installing extras.

```sh
# CPU can be chosen even when another GPU job is active.
python -m pip install -e ".[cpu]"
gobshite hardware-probe
gobshite qualify runs/flan-small-cpu --model google/flan-t5-small --revision 2fc50d597467b0bfb5c6ae8d235fca759acc0c34 --device cpu --no-qlora --download

# Alternatively, use an installed compatible CUDA PyTorch build.
python -m pip install -e ".[train]"
gobshite qualify runs/flan-small-cuda --model google/flan-t5-small --revision 2fc50d597467b0bfb5c6ae8d235fca759acc0c34 --device cuda --no-qlora --download
```

`--download` explicitly permits downloads in the first stage; subsequent
training and reload are offline. CPU training uses FP32 LoRA (not 4-bit), and
`train`, `train-dpo` and `qualify` retain explicit CUDA defaults. DPO on CPU needs
an unquantized SFT parent. `benchmark-run --device cpu` can also be selected
explicitly. CPU CUDA peak metrics are null, not fabricated zeros. The qualifier
continues to training/reload after a baseline that loaded but failed generation;
final quality/structure checks still fail as appropriate. There is no silent
fallback. After a two-step trial, inspect actual logs, the adapter and outputs.
Repeat with FLAN-T5 Base, then Qwen 1.7B/4B if memory and quality justify them.

The real FLAN-T5 CPU qualification attempted in the development environment
returned exit 2 (`blocked`: missing Transformers, PEFT and Accelerate). CUDA
was unavailable, the model cache was empty and model/package downloads could
not be made. A dedicated CI test now exercises CPU Trainer/PEFT against a tiny
locally generated T5 and reloads the adapter, but it does not qualify actual
FLAN-T5 weights. No pretrained adapter or GPU fit is claimed here.

## Progression criteria

1. Obtain a real two-step pretrained SFT run plus reload, recording exact
   versions, model revision, memory and failures. Keep baseline output separate
   from the adapter's output; the small smoke corpus does not certify quality.
2. Run explicitly approved teacher batches through FlowProviders (see the
   corpus plan), review rights and candidate quality, and expand the approved
   corpus. Give every dialect/era adequate coverage, including extra matched
   Brighton and East End Cockney examples. Do not train on the pending corpus
   just to make the count look larger.
3. Train a pilot adapter on the reviewed source-disjoint export. Compare against
   the prompted base using the independent fixture and blind human fidelity,
   humour and authenticity ratings. Scale to a larger approved corpus and
   preference training only if quality evidence supports it.
