# Training code, data and verification evidence — team FITHCMUS-6

Everything needed to verify and reproduce the two fine-tuned inference models is in this folder.
`data_manifest.json` lists every file (path, bytes, SHA-256), the LoRA lineage with the dataset of every
run, and the public base checkpoints (URL, revision, license). The inference weights themselves are in
`/code/models/` (merged BF16); the adapters of every run are in `checkpoints/`.

## Layout

| Path | Content |
|---|---|
| `train.sh` | prints (or with `--run` executes) the full reproduction chain from `data_manifest.json` |
| `src/` | snapshot of the project source: trainer `train_lora_a100.py`, 4B verifier `selector4b.py`, agent `datamate/`, data tools `tools/`; `src/molab_resume/` = the same trainer with portable resume, used to continue round 4 on a second GPU type |
| `requirements.txt` | pinned training dependencies (`transformers==5.22.2`, `peft==0.21.2`, `accelerate==1.15.0`, …) |
| `configs/` | training notebooks used on Colab (exact cells, hyper-parameters) |
| `data/provided_train/` | the organisers' training data (questions, answers, business files, rulebook, calendar) |
| `data/splits_v1/` | our split of it: train / validation (631, held out until round 4) / test (554, later used for training) |
| `data/collection/` | self-generated data: 9B runs on train questions (full per-question logs, prompts, programs, executions) and their split inputs |
| `data/sft/` | the SFT datasets actually trained on (factored packages; `unpack_sft.py` restores the jsonl, sha256 checked) |
| `data/teacher/` | reference programs for questions the 9B never solved (H1: 74 train, H2: 48 test554), with verification reports |
| `data/round4/` | round 4: frozen inputs of the 1,264 provided-train questions still without SFT, verified new records (collection, teacher and contract programs) with their reports |
| `data/selector4b_v1/` | 4B verifier training data (executed 9B candidates labelled by gold) |
| `logs/<run>/` | train_config, train_status, per-step loss, environment of every run |
| `checkpoints/<run>/` | adapter of every run in the lineage (no optimizer state) |
| `docker/` | `predict.sh`, image writer, assembly script, reference Dockerfile |

## Data pipeline

1. **Split.** `data/provided_train` → `data/splits_v1` (`tools/` split scripts), stratified by business.
2. **Self-generated SFT (collection).** The 9B (base, then each adapter) runs the agent in code-only mode
   on train questions, three strategies × up to three attempts. `tools/collect1319_postprocess.py` keeps a
   program only if its executed answer matches gold, replays it in the sandbox (`replay_pilot_training_records.py`)
   and rebuilds the exact inference prompt; intent examples are kept when the parsed intent reproduces gold.
   Records with structural flags (literal answers, ID literals, input reconstruction) are excluded.
3. **Teacher programs for unsolved questions.** For train/test554 questions where no 9B program ever matched
   gold, reference programs were written with coding assistants (H1: OpenAI Codex, `tools/build_codex_teacher_sft.py`;
   H2: Anthropic Claude, `data/teacher/claude_h2_programs/*.py`, `tools/build_claude_h2_sft.py`).
   They are stored verbatim (non-reproducible authoring step); each is executed twice in the production
   sandbox and kept only on gold match, without answer or ID literals. Prompts are the archived 9B prompts.
4. **Mixing.** Each continuation set mixes new records with deterministic rehearsal of earlier data
   (≈ 3 old : 1 new, fixed seed). `tools/build_lora_v2_train_upload.py` refuses any dataset containing a
   public-test question (and, before round 4, any validation631 question).
5. **Round 4 (full coverage).** Every provided-train question that still had no SFT record — including our
   former validation631 split — was collected with the c0021 adapter (`data/round4/collect_round4_v1`,
   `data/collection/collect_round4_*`); questions still unsolved got verified teacher/contract programs
   (`data/round4/round4_*`, `tools/build_round4_*.py`). After this round all 3,000 provided questions have
   at least one gold-verified record; the round-4 set (`data/sft/round4`, 6,610 records, 2,692 sources) mixes
   2,127 new records with 4,483 rehearsal records. No public/private-test question is used anywhere.
6. **4B verifier data.** `tools/build_selector_data.py`: every executed 9B candidate answer of train+test554
   questions, labelled by gold; validation631 is used only for calibration.

## Training (exact commands: `bash train.sh`)

| Run | Init | Data (records) | LR | Steps | Hardware |
|---|---|---|---|---|---|
| see `data_manifest.json → lora_lineage_9b` | previous adapter | packaged dataset | 5e-5 / 2e-5 | 1 epoch, grad-accum 16 | A100 40/80 GB, BF16 LoRA r=16 |

Seeds: trainer `--seed 20261108`, verifier `--seed 20261111`. Non-determinism: CUDA kernels (flash-linear-
attention, bf16 matmuls) are not bit-deterministic; re-training gives close but not identical weights.
Final 9B adapter: last run of the lineage (round 4, `checkpoint-0414` = its final step), merged with
`tools/merge_pilot_lora.py`. Round 4 is a single run (414 optimizer steps, LR 2e-5, init = previous run's
`checkpoint-0021`) that was resumed twice from saved checkpoints (step 40 on A100 80 GB, then step 160, on an
RTX PRO 6000 96 GB with `src/molab_resume/`); optimizer, scheduler, RNG and data position are restored exactly,
and the logs of all three segments are in `logs/` (`data_manifest.json → resume_segments_before`).
Final 4B adapter: `checkpoints/selector4b_*/adapter_final`, merged with `tools/merge_verifier_4b.py`.

## Image build

The image was assembled without a Docker daemon (Colab): `crane pull vllm/vllm-openai:v0.33.0`, missing
wheels installed with `pip --target /code/pylib`, then `docker/image_writer.py write` adds three layers
(`/code/models/qwen35_9b_datamate`, `/code/models/qwen35_4b_verifier_merged`, `/code`), sets
`ENTRYPOINT []`, `CMD ["bash","/code/predict.sh"]`, `WORKDIR /code`, offline environment, and streams the
`docker save` tarball to `pigz`. `docker/Dockerfile.reference` describes the equivalent Docker build.
