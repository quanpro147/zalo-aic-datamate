#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export DATAMATE_CACHE="${DATAMATE_CACHE:-/tmp/datamate_cache}"
mkdir -p /result/logs
python start_servers.py --offline --coder_model "${CODER_MODEL:-/models/Qwen3.5-9B}" --verifier_model "${VERIFIER_MODEL:-/models/Qwen3.5-4B}" --log_dir /result/server_logs
python run.py --split_dir /data --out /result/submission.jsonl --concurrency "${CONCURRENCY:-6}" --time_budget "${TIME_BUDGET:-300}" --total_budget "$((21600 - SECONDS - 120))" "$@"
