# Local CPU/GPU qualification (M1/M7)

This procedure tests engineering readiness, not humour or linguistic accuracy.
Use the actual GPU on Dragon, in each intended environment (native Windows and
WSL separately). The command never installs drivers, picks a different model,
or silently substitutes CPU inference. The run directory must not exist.

1. Create a Python 3.12+ virtual environment using the README/bootstrap instructions.
   Install the appropriate CUDA PyTorch build using the official installation
   selector at https://pytorch.org/get-started/locally/ and then `python -m pip install -e ".[train]"`.
   Confirm the GPU is exposed with `gobshite hardware-probe`, `nvidia-smi` and `python -c "import torch; print(torch.cuda.is_available())"`.
2. Choose an explicit model revision from its Hugging Face repository's commit history.
   The primary 4-bit candidate is `Qwen/Qwen3-4B-Instruct-2507`. Use a real full
   40-character revision SHA, not `main` or a guessed hash. Inspect the model licence.
3. Run this command (substitute the selected revision):

   ```sh
   gobshite qualify runs/dragon-qwen4b --model Qwen/Qwen3-4B-Instruct-2507 --revision YOUR_MODEL_COMMIT_SHA --download
   ```

   `--download` allows the first stage to acquire weights; training and reload
   use only the cache. Omit it for a completely cached model. For an existing
   local model directory, pass its path as `--model` and `--revision local`;
   the report then cannot certify a hub commit. Do not modify the local files
   between stages. Run with a new output directory for every trial.
4. Inspect `qualification.json` plus `baseline.json`, `training/run.json`,
   `reload.json` and the three stage logs. Exit 0 means all engineering checks
   passed; exit 2 is blocked or failed; exit 130 is interruption. The run uses
   separate Python processes so the inference model is released before training,
   and the training model is released before adapter reload. It requires two
   optimizer steps (accumulation 1), finite train/evaluation losses, successful
   generation and structural checks, and matching pinned model revisions. A
   baseline producing an unfaithful or structurally invalid rewrite is a finding,
   not proof of successful model qualification. Peak GPU memory allocated and
   reserved, device, versions and elapsed times are recorded; the GPU report does
   not measure whole-machine RAM or external allocations. Record system RAM and
   other GPU processes separately if required. No quality certificate is issued.
5. Keep logs, reports and generated artifacts local under `runs/`. Do not commit
   model weights or private inputs. Record exact tested dependency versions
   from the report; pin a supported environment only after actual qualification.

Compare other causal instruct models using fresh output directories and exact
revisions. `--no-qlora` uses BF16/FP16 LoRA on a compatible sufficiently small
model. Do not assume a model family or quantization is supported until its
actual tokenizer, adapter and runtime pass. FLAN-T5 uses the separate seq2seq path (implemented in M4) and requires
`--no-qlora`. Actual pretrained T5 execution has not yet been verified.
M7 also adds explicit CPU qualification using `--device cpu --no-qlora` and
the `cpu` extra. See [M7 measured evidence and pinned FLAN-T5 Small trial](training-evidence.md).
If a loaded model fails individual generations, the remaining training and reload
stages still run; the final checks record generation/structural failure.

## Current evidence

Local unit tests exercise report handling, pinned revision validation, blocked
CUDA handling and isolated stage orchestration with mocks. No GPU result is
claimed in M1's implementation commit. Neither Windows nor WSL GPU training
has been qualified by those tests. Model download, real adapter reload and
model quality remain to be demonstrated on Dragon.

## Latest development evidence

See [30 December reviewed seed, CPU model and acoustic qualification results](training-evidence.md#30-december-2026--reviewed-seed-stronger-cpu-base-and-negative-paired-test). Neither tested rewrite profile earned production qualification; acoustic qualification remains blocked on an independently reviewed heldout corpus.
