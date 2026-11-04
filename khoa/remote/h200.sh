#!/usr/bin/env bash
# Serve the two models on the shared H200; code, data, prompts' sources and results stay on this machine.
# Usage (Git Bash, from anywhere):
#   khoa/remote/h200.sh setup                 # one-time: uv + Python + vLLM + pinned weights in the remote folder
#   khoa/remote/h200.sh all [out_dir]         # start -> tunnel -> warmup -> run -> evaluate -> fetch logs -> stop+clean
#   khoa/remote/h200.sh start | tunnel | run [out_dir] | stop | status | purge
# Env overrides: H200_HOST, H200_CONTAINER, H200_DIR, SPLIT, DATA, PYTHON, RESUME=1, EXTRA_RUN_ARGS
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd); KHOA=$(dirname "$HERE"); ROOT=$(dirname "$KHOA")
HOST=${H200_HOST:-h200}
CONTAINER=${H200_CONTAINER:-airace-code}
REMOTE_DIR=${H200_DIR:-/home/coder/hoangnh279/viettle-sql-agent}
PYTHON=${PYTHON:-python}
SPLIT=${SPLIT:-khoa/samples100}
DATA=${DATA:-data_raw/train/data}
LOCAL_CODER_PORT=${H200_LOCAL_CODER_PORT:-18000}
LOCAL_VERIFIER_PORT=${H200_LOCAL_VERIFIER_PORT:-18001}
export SERVICE_CODER_URL=http://127.0.0.1:$LOCAL_CODER_PORT/v1
export SERVICE_VERIFIER_URL=http://127.0.0.1:$LOCAL_VERIFIER_PORT/v1
STATE=$HERE/.state            # local only: session key, tunnel pid, container ip
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30 -o ServerAliveCountMax=6)
mkdir -p "$STATE"

container_ip() {
  ssh "${SSH_OPTS[@]}" "$HOST" "docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $CONTAINER"
}

remote() {  # remote <command> [args]: stream env + ops script over stdin so nothing is written remotely
  { printf 'export REMOTE_DIR=%q BIND_IP=%q LLM_API_KEY=%q RUN_ARGS=%q\n' "$REMOTE_DIR" "$(cat "$STATE/ip" 2>/dev/null || true)" \
           "$(cat "$STATE/key" 2>/dev/null || true)" "${RUN_ARGS:-}"
    tr -d '\r' < "$HERE/remote_ops.sh"; } |
    ssh "${SSH_OPTS[@]}" "$HOST" "docker exec -i -u coder $CONTAINER bash -s -- $*"
}

port_free() {
  "$PYTHON" -c "import socket,sys; s=socket.socket(); s.bind(('127.0.0.1',int(sys.argv[1]))); s.close()" "$1" 2>/dev/null
}

start() {
  for port in "$LOCAL_CODER_PORT" "$LOCAL_VERIFIER_PORT"; do port_free "$port" || { echo "Local port $port is busy"; return 2; }; done
  if [ -f "$STATE/watch.pid" ] || [ -f "$STATE/key" ]; then
    echo "A service session already exists; inspect status and stop it before starting again"; return 2
  fi
  rm -f "$STATE/memory.jsonl" "$STATE/memory_status.json" "$STATE/memory_failure.json"
  container_ip | tr -d '\r\n' > "$STATE/ip"
  "$PYTHON" -c "import secrets; print(secrets.token_hex(24))" | tr -d '\r\n' > "$STATE/key"
  chmod 600 "$STATE/key" 2>/dev/null || true
  remote start
  MSYS2_ARG_CONV_EXCL="$REMOTE_DIR" "$PYTHON" "$HERE/memory_watch.py" --host "$HOST" --container "$CONTAINER" --directory "$REMOTE_DIR" --out "$STATE" --once
  MSYS2_ARG_CONV_EXCL="$REMOTE_DIR" "$PYTHON" "$HERE/memory_watch.py" --host "$HOST" --container "$CONTAINER" --directory "$REMOTE_DIR" --out "$STATE" > "$STATE/watch.log" 2>&1 &
  echo $! > "$STATE/watch.pid"
}

tunnel() {
  stop_tunnel
  for port in "$LOCAL_CODER_PORT" "$LOCAL_VERIFIER_PORT"; do port_free $port || { echo "Local port $port is busy"; exit 1; }; done
  local ip; ip=$(cat "$STATE/ip")
  ssh "${SSH_OPTS[@]}" -N -o ExitOnForwardFailure=yes -L "$LOCAL_CODER_PORT":"$ip":8000 -L "$LOCAL_VERIFIER_PORT":"$ip":8001 "$HOST" &
  echo $! > "$STATE/tunnel.pid"
  for _ in $(seq 1 30); do
    curl -sf -m 3 "${SERVICE_CODER_URL%/v1}/health" >/dev/null && curl -sf -m 3 "${SERVICE_VERIFIER_URL%/v1}/health" >/dev/null && {
      echo "Tunnel up: localhost:$LOCAL_CODER_PORT/$LOCAL_VERIFIER_PORT -> $HOST/$CONTAINER"; return; }
    sleep 1
  done
  echo "Tunnel did not reach both servers"; exit 1
}

stop_tunnel() {
  if [ -f "$STATE/tunnel.pid" ]; then kill "$(cat "$STATE/tunnel.pid")" 2>/dev/null || true; rm -f "$STATE/tunnel.pid"; fi
}

require_remote_input() {
  if [ "${ALLOW_REMOTE_INPUT:-0}" != 1 ]; then
    echo "Remote input is disabled. Use smoke for synthetic requests only."
    echo "Real requests transmit prompt content to the shared host's RAM/GPU."
    return 2
  fi
}

smoke() {
  local out=${1:-khoa/results/service_smoke_$(date +%Y%m%d_%H%M%S)}
  cd "$ROOT"; mkdir -p "$out/server_logs"
  export LLM_REDACT_IDENTIFIERS=1
  export LLM_API_KEY; LLM_API_KEY=$(cat "$STATE/key")
  "$PYTHON" -c "import sys,os; sys.path.insert(0,'khoa'); from datamate.llm import LocalLLM; from warmup_servers import warmup_servers; warmup_servers(sys.argv[1],6,12000,llm=LocalLLM(os.environ['SERVICE_CODER_URL'],os.environ['SERVICE_VERIFIER_URL'],max_inflight=6)); print('synthetic smoke passed')" "$out/server_logs/warmup.json"
  fetch_logs "$out"
}

run() {
  require_remote_input
  local out=${1:-khoa/results/h200_$(date +%Y%m%d_%H%M%S)}
  cd "$ROOT"; mkdir -p "$out/server_logs"
  export LLM_REDACT_IDENTIFIERS=1
  export LLM_API_KEY; LLM_API_KEY=$(cat "$STATE/key")
  export PYTHONIOENCODING=utf-8 DATAMATE_CACHE=${DATAMATE_CACHE:-khoa/.cache_local}
  echo "Output: $out"
  "$PYTHON" -c "import sys,os; sys.path.insert(0,'khoa'); from datamate.llm import LocalLLM; from warmup_servers import warmup_servers; warmup_servers(sys.argv[1],6,12000,llm=LocalLLM(os.environ['SERVICE_CODER_URL'],os.environ['SERVICE_VERIFIER_URL'],max_inflight=6)); print('warmup passed')" "$out/server_logs/warmup.json"
  # shellcheck disable=SC2086
  "$PYTHON" khoa/run.py --coder_url "$SERVICE_CODER_URL" --verifier_url "$SERVICE_VERIFIER_URL" --split_dir "$SPLIT" --data_dir "$DATA" --out "$out/submission.jsonl" \
      --concurrency 6 --model_max_inflight 6 --time_budget 300 ${RESUME:+--resume} ${EXTRA_RUN_ARGS:-} 2>&1 | tee -a "$out/inference.log"
  if [ -f "$SPLIT/answers.jsonl" ]; then
    "$PYTHON" khoa/evaluate.py --answers "$SPLIT/answers.jsonl" --questions "$SPLIT/questions.jsonl" \
        --predictions "$out/submission.jsonl" --report "$out/report.json" | tee "$out/evaluation.log"
  fi
  fetch_logs "$out"
  "$PYTHON" khoa/export_debug.py --run_dir "$out" --split_dir "$SPLIT"
}

fetch_logs() {
  local out=$1
  mkdir -p "$out/server_logs"
  for name in coder verifier; do remote logs "$name" > "$out/server_logs/$name.log" 2>/dev/null || true; done
  remote status > "$out/server_logs/remote_status.txt" 2>&1 || true
  for file in memory.jsonl memory_status.json memory_failure.json watch.log; do
    if [ -f "$STATE/$file" ]; then cp "$STATE/$file" "$out/server_logs/$file"; fi
  done
}

stop() {
  if [ -f "$STATE/watch.pid" ]; then kill "$(cat "$STATE/watch.pid")" 2>/dev/null || true; rm -f "$STATE/watch.pid"; fi
  stop_tunnel
  remote clean || true
  rm -f "$STATE/key" "$STATE/ip"
}

# Detached mode (exception to "code stays local"): code + split are uploaded into $REMOTE_DIR/job and
# the whole run continues after this machine disconnects. The job deletes code/data when it ends;
# only job/out stays until public-fetch copies it here and removes the job folder.
PUBLIC_SPLIT=${PUBLIC_SPLIT:-data_raw/public_test}

public_launch() {
  require_remote_input
  [ "${ALLOW_REMOTE_CODE:-0}" = 1 ] || { echo "Set ALLOW_REMOTE_CODE=1: this uploads source and the split to the shared host"; return 2; }
  if [ -f "$STATE/watch.pid" ] || [ -f "$STATE/key" ]; then echo "An interactive session exists; stop it first"; return 2; fi
  local state; state=$(remote job-status)
  if [ "$state" != "no job" ]; then echo "A remote job folder exists; public-status / public-fetch / public-kill first"; return 2; fi
  local stage; stage=$(mktemp -d)
  mkdir -p "$stage/code" "$stage/data"
  cp -r "$KHOA/datamate" "$KHOA/run.py" "$KHOA/evaluate.py" "$KHOA/warmup_servers.py" "$stage/code/"
  find "$stage/code" -name __pycache__ -type d -prune -exec rm -rf {} +
  cp -r "$ROOT/$PUBLIC_SPLIT/questions.jsonl" "$ROOT/$PUBLIC_SPLIT/rulebook.md" "$ROOT/$PUBLIC_SPLIT/calendar.csv" "$ROOT/$PUBLIC_SPLIT/data" "$stage/data/"
  tr -d '\r' < "$HERE/public_job.sh" > "$stage/job.sh"
  tr -d '\r' < "$HERE/remote_ops.sh" > "$stage/ops.sh"
  (cd "$KHOA" && git rev-parse HEAD 2>/dev/null; git -C "$KHOA" status --short 2>/dev/null | wc -l) > "$stage/source.txt"
  echo "Questions: $(wc -l < "$stage/data/questions.jsonl"); bundle $(du -sh "$stage" | cut -f1)"
  remote setup-runner
  tar -C "$stage" -cf - . | ssh "${SSH_OPTS[@]}" "$HOST" \
    "docker exec -i -u coder $CONTAINER bash -c 'umask 077; mkdir -p $REMOTE_DIR/job && tar -xf - -C $REMOTE_DIR/job'"
  rm -rf "$stage"
  remote job-launch
  echo "Detached. Check: khoa/remote/h200.sh public-status ; fetch: khoa/remote/h200.sh public-fetch"
}

public_fetch() {
  local out=${1:-khoa/results/h200_public_$(date +%Y%m%d_%H%M%S)}
  local state; state=$(remote job-status)
  if ! grep -q '^DONE' <<< "$state" && [ "${FORCE:-0}" != 1 ]; then
    echo "Job not finished (FORCE=1 copies partial results without cleaning)"; return 2
  fi
  cd "$ROOT"; mkdir -p "$out"
  remote job-fetch | tar -xf - -C "$out"
  mv "$out/out/"* "$out/" && rmdir "$out/out"
  echo "Fetched to $out: $(wc -l < "$out/submission.jsonl" 2>/dev/null || echo 0) predictions"
  if [ "${FORCE:-0}" != 1 ]; then remote job-clean; fi
}

case "${1:-}" in
  setup) remote setup ;;
  public-launch) public_launch ;;
  public-status) remote job-status ;;
  public-fetch) public_fetch "${2:-}" ;;
  public-kill) remote job-kill ;;
  public-clean) remote job-clean ;;
  start) start ;;
  tunnel) tunnel ;;
  run) run "${2:-}" ;;
  status) remote status ;;
  check) remote check ;;
  stop) stop ;;
  purge) stop_tunnel; remote purge; rm -f "$STATE/key" "$STATE/ip" ;;
  smoke)
    out=${2:-khoa/results/service_smoke_$(date +%Y%m%d_%H%M%S)}
    trap 'fetch_logs "$out"; echo "Stopping remote servers and cleaning up"; stop' EXIT
    start; tunnel; smoke "$out" ;;
  all)
    require_remote_input
    out=${2:-khoa/results/h200_$(date +%Y%m%d_%H%M%S)}
    trap 'fetch_logs "$out"; echo "Stopping remote servers and cleaning up"; stop' EXIT
    start; tunnel; run "$out" ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac
