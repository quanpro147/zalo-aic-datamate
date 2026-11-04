#!/usr/bin/env bash
# Detached run on the shared host: servers + runner both live under $W/job, so the job survives the
# local machine disconnecting. Uploaded by `h200.sh public-launch`; on exit (success, error or kill)
# it stops both servers and deletes code, data and caches, keeping only $W/job/out until fetched.
set -uo pipefail
W=${1:?service directory required}; J=$W/job
cd "$J" || exit 2
umask 077
export REMOTE_DIR=$W BIND_IP=127.0.0.1   # runner is in the same container: no network exposure
LLM_API_KEY=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'); export LLM_API_KEY
export HOME=$J/home TMPDIR=$J/tmp DATAMATE_CACHE=$J/cache PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 \
       LLM_REDACT_IDENTIFIERS=1
mkdir -p "$HOME" "$TMPDIR" "$DATAMATE_CACHE" out/server_logs
PY=$W/runner/bin/python
CODER=http://127.0.0.1:8000/v1; VERIFIER=http://127.0.0.1:8001/v1
MON=

finish() {
  local code=$?
  [ -n "$MON" ] && kill "$MON" 2>/dev/null
  for name in coder verifier; do cp "$W/logs/$name.log" "out/server_logs/$name.log" 2>/dev/null; done
  bash "$J/ops.sh" clean > out/server_logs/cleanup.txt 2>&1
  bash "$J/ops.sh" status >> out/server_logs/cleanup.txt 2>&1
  rm -rf "$J/code" "$J/data" "$J/cache" "$J/tmp" "$J/home" "$J/ops.sh"
  echo "$code" > out/EXIT_CODE
  echo "$(date -Is) finished exit=$code"
  date -Is > "$J/DONE"
}
trap finish EXIT
trap 'exit 143' TERM INT HUP

echo "$(date -Is) starting servers"
# Whole-GPU memory plus per-process use, sampled every 30 s (local memory_watch cannot run while detached).
( while :; do
    echo "$(date -Is)|$(nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader)|$(nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader | tr '\n' ';')"
    sleep 30
  done ) > out/server_logs/gpu_memory.log 2>&1 &
MON=$!
bash "$J/ops.sh" start || exit 3

cd "$J/code" || exit 2
echo "$(date -Is) warmup"
"$PY" -c "import sys; from datamate.llm import LocalLLM; from warmup_servers import warmup_servers; warmup_servers(sys.argv[1],6,12000,llm=LocalLLM(sys.argv[2],sys.argv[3],max_inflight=6)); print('warmup passed')" \
  "$J/out/server_logs/warmup.json" "$CODER" "$VERIFIER" || exit 4

echo "$(date -Is) inference"
# shellcheck disable=SC2086
"$PY" run.py --coder_url "$CODER" --verifier_url "$VERIFIER" --split_dir "$J/data" --data_dir "$J/data/data" \
  --out "$J/out/submission.jsonl" --concurrency 6 --model_max_inflight 6 --time_budget 300 ${RUN_ARGS:-} \
  > "$J/out/inference.log" 2>&1 || exit 5
echo "$(date -Is) inference done: $(wc -l < "$J/out/submission.jsonl") predictions"
