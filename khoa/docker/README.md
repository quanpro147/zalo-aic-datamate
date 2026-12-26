# DataMate solution — team FITHCMUS-6 (Zalo AI Challenge 2026)

Entry point: `bash /code/predict.sh` (no arguments). Reads `/data`, writes `/result/submission.jsonl`
(updated while the run progresses) and one log record per question in `/result/logs/<id>.json`.
Fully offline; all weights are inside the image.

## Layout

| Path | Content |
|---|---|
| `/code/predict.sh` | entry point, fixed environment (offline, seeds, caches in `/tmp`) |
| `/code/src/` | inference code: `pipeline.py` (orchestration), `run.py` + `datamate/` (agent), `start_servers.py` (vLLM), `selector4b.py` (4B verifier), `tools/selector_public_items.py` |
| `/code/pylib/` | wheels the base image lacks (installed with `pip --target`, see `requirements.txt`) |
| `/code/models/qwen35_9b_datamate/` | Qwen3.5-9B with our LoRA merged (BF16) |
| `/code/models/qwen35_4b_verifier_merged/` | Qwen3.5-4B with our verifier LoRA merged (BF16) |
| `/code/training_code/` | training/data-generation code, all training data, logs, adapters, `data_manifest.json` |

Base image: `vllm/vllm-openai:v0.33.0` (vLLM 0.33.0, Blackwell / sm_120 support). Built daemonless with
`docker/image_writer.py` (see `training_code/README.md`, section "Image build"); equivalent Dockerfile in
`training_code/docker/Dockerfile.reference`.

## Approach

1. **Data reading.** Each business folder is loaded once per process (CSV/XLSX/SQLite) and normalised into
   audited canonical views (`dm_orders`, `dm_sales`, `dm_debt_*`, `dm_purchase_*`, `dm_inventory`) next to the
   raw tables; a per-business precache in `/tmp` avoids re-parsing Excel files.
2. **Fast path.** Deterministic rules and the 9B parse the question into a typed intent (metric, period,
   filters, unit, output type). If the rule-based and LLM intents agree and an audited metric implementation
   exists, the answer is computed by packaged Python (`datamate/general_metrics.py`, `extended_metrics.py`, …).
3. **Code path (code vote).** Otherwise the 9B writes three independent programs from three strategies
   (pandas with schema checks, typed SQL over DuckDB, step-by-step decomposition). Each runs in a sandboxed
   subprocess over the business tables; failures get up to two repairs with the error as feedback.
   An answer is released only if at least 2 programs from 2 different strategies agree (3 for zero/empty
   answers) and it does not contradict a valid fast-path intent; otherwise the question is abstained.
4. **4B verifier on abstains.** After the 9B finishes, the 4B scores each executed candidate answer of the
   abstained questions (pointwise Yes/No, P(Yes) from the next-token logits). An abstain is replaced by the
   best candidate only when P(Yes) ≥ 0.95. Answered questions are never changed.
5. Answers are normalised to the official types (number, percent, string, date, boolean, list, table,
   unanswerable, abstain).

Fixed settings: vLLM seed 0; non-thinking stages greedy; thinking stages (code writing) use the Qwen3.5
"precise coding" preset (temperature 0.6, top-p 0.95, top-k 20) with a fixed per-request seed; 4 concurrent
questions; per-question budget 360 s; whole run capped below 6 h (unanswered questions are written as abstain).
No logic depends on question or business IDs; no answer is hard-coded; gold answers are never read.

## Models (inference total 14.31 B parameters ≤ 15 B)

| Model | Source / revision | Release | License | Parameters | Use |
|---|---|---|---|---|---|
| Qwen3.5-9B | https://huggingface.co/Qwen/Qwen3.5-9B @ `c202236235762e1c871ad0ccb60c8ee5ba337b9a` | 2026-03 (before 26/10/2026) | Apache-2.0 | 9,653.1 M (incl. vision encoder, not loaded: `--language-model-only`) | agent: intent, code, repair. LoRA r=16 fine-tuned (5 successive runs), merged |
| Qwen3.5-4B | https://huggingface.co/Qwen/Qwen3.5-4B @ `851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a` | 2026-03 (before 26/10/2026) | Apache-2.0 | 4,659.9 M | answer verifier on abstained questions. LoRA r=16 fine-tuned, merged |

## Data

Only the provided training data (`train` split: questions, answers, business files) and data generated
from it were used. We split it into train / validation (631) / test (554) by question; validation631 was a
held-out regression set through the first rounds and was added to training only in the final round 4 (after
which all 3,000 provided questions are covered). **No public-test or private-test question is in any training
set** (asserted by the dataset builder). Details, counts and checksums: `training_code/README.md` and
`training_code/data_manifest.json`.

## Hardware and time

Target: 2 × RTX 5090 32 GB. GPU 0 serves the 9B (≈ 27 GiB: weights 18.95 + KV 7 + activations);
GPU 1 runs the 4B verifier at the end. Reference throughput (same policy, A100 40 GB, 4 workers):
1,000 public questions in 3.84 h, median 6.6 s / question; ≈ 2 h expected for 500 questions plus ≈ 5 min model
loading and ≈ 10 min for the 4B stage.
