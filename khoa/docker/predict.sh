#!/usr/bin/env bash
# Zalo AI Challenge 2026 - DataMate. Entry point: /data -> /result/submission.jsonl + /result/logs/
# Run with no arguments. Every setting is fixed here or in /code/src/pipeline.py; nothing is read from the network.
set -uo pipefail
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_DATASETS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1
export NCCL_P2P_DISABLE=1 TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
       MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 PYTHONUNBUFFERED=1 PYTHONHASHSEED=0 USE_HUB_KERNELS=0
export VLLM_USE_FLASHINFER_SAMPLER=0
export DATAMATE_CACHE=/tmp/datamate_cache DATAMATE_SQL_THREADS=4
export VLLM_CACHE_ROOT=/tmp/compile/vllm TRITON_CACHE_DIR=/tmp/compile/triton TORCHINDUCTOR_CACHE_DIR=/tmp/compile/inductor
# /code/pylib holds only the pure-Python/wheel packages the vLLM base image does not ship.
export PYTHONPATH="/code/src:/code/pylib${PYTHONPATH:+:$PYTHONPATH}"
mkdir -p /result/logs /tmp/datamate_cache /tmp/compile
cd /code/src
echo "[predict.sh] start $(date -Iseconds)"
nvidia-smi --query-gpu=index,name,memory.total,driver_version --format=csv || true
python3 /code/src/pipeline.py 2>&1 | tee -a /result/predict.log
echo "[predict.sh] done $(date -Iseconds)"
test -s /result/submission.jsonl
