#!/usr/bin/env bash
# Generic two-model vLLM service for a shared GPU host.
# Piped over SSH (`bash -s -- <command>`), never stored remotely. Every file it creates lives under $W.
# Commands: setup | start | status | logs <name> | stop | clean | purge
set -euo pipefail
unset HISTFILE
ulimit -c 0

W=${REMOTE_DIR:?REMOTE_DIR is required}
# Resolve once before any file creation or removal; never operate on a root or home directory.
case "$W" in /*) ;; *) echo "Absolute service directory required"; exit 2 ;; esac
W=$(realpath -m -- "$W")
case "$W" in /home/coder/*/viettle-sql-agent) ;; *) echo "Service directory outside allowed workspace"; exit 2 ;; esac
[ ! -L "$W" ] || { echo "Service directory must not be a symlink"; exit 2; }
umask 077
export HOME=$W/home XDG_CACHE_HOME=$W/cache XDG_CONFIG_HOME=$W/config XDG_DATA_HOME=$W/share \
       TMPDIR=$W/tmp UV_CACHE_DIR=$W/cache/uv UV_PYTHON_INSTALL_DIR=$W/python PIP_CACHE_DIR=$W/cache/pip \
       HF_HOME=$W/hf HF_HUB_DISABLE_TELEMETRY=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 \
       VLLM_CACHE_ROOT=$W/cache/vllm TRITON_CACHE_DIR=$W/cache/triton TORCHINDUCTOR_CACHE_DIR=$W/cache/inductor \
       CUDA_CACHE_PATH=$W/cache/nv FLASHINFER_WORKSPACE_BASE=$W/cache/flashinfer \
       VLLM_USE_FLASHINFER_SAMPLER=0 PYTHONDONTWRITEBYTECODE=1 \
       XDG_STATE_HOME=$W/state TORCH_HOME=$W/cache/torch HF_XET_CACHE=$W/hf/xet \
       NUMBA_CACHE_DIR=$W/cache/numba VLLM_RPC_BASE_PATH=$W/tmp \
       MAMBA_ROOT_PREFIX=$W/tools/mamba \
       CC=$W/tools/compiler/bin/x86_64-conda-linux-gnu-cc \
       CXX=$W/tools/compiler/bin/x86_64-conda-linux-gnu-c++ \
       LD_LIBRARY_PATH=$W/tools/compiler/lib:${LD_LIBRARY_PATH:-} \
       PATH=$W/tools/compiler/bin:$W/.venv/bin:$W/bin:$PATH
mkdir -p "$HOME" "$XDG_CACHE_HOME" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$TMPDIR" "$W/logs" "$W/run"
cd "$W"

VLLM_VERSION=0.33.0
CODER_REPO=Qwen/Qwen3.5-9B;   CODER_REV=c202236235762e1c871ad0ccb60c8ee5ba337b9a
VERIFIER_REPO=Qwen/Qwen3.5-4B; VERIFIER_REV=851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a
# Service-only KV budgets; independent deployments keep their existing allocations.
MAX_MODEL_LEN=32768; MAX_SEQS=6; PREFILL=2048
CODER_KV=$((11*1024*1024*1024)); VERIFIER_KV=$((8*1024*1024*1024))
# Startup admission only. Expected process peaks: about 29.3 / 17.3 GiB; each is guarded below 30 GiB.
CODER_UTIL=0.22; VERIFIER_UTIL=0.14

alive() {
  [ -f "$W/run/$1.pid" ] || return 1
  local owned_pid; owned_pid=$(cat "$W/run/$1.pid")
  case "$owned_pid" in ''|*[!0-9]*) return 1 ;; esac
  kill -0 "$owned_pid" 2>/dev/null || return 1
  [ -r "/proc/$owned_pid/cmdline" ] || return 1
  tr '\0' ' ' < "/proc/$owned_pid/cmdline" | grep -Fq -- "$W/.venv/bin/python"
}

setup() {
  if [ ! -x "$W/bin/uv" ]; then
    curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$W/bin" UV_NO_MODIFY_PATH=1 INSTALLER_NO_MODIFY_PATH=1 sh
  fi
  if [ ! -x "$W/.venv/bin/python" ]; then
    uv python install 3.12
    uv venv "$W/.venv" --python 3.12
  fi
  if ! "$W/.venv/bin/python" -c "import vllm,sys; sys.exit(vllm.__version__!='$VLLM_VERSION')" 2>/dev/null; then
    uv pip install --python "$W/.venv/bin/python" "vllm==$VLLM_VERSION" "huggingface-hub[hf_xet]"
  fi
  if [ ! -x "$CC" ] || [ ! -x "$CXX" ]; then
    if [ ! -x "$W/bin/micromamba" ]; then
      [ -f "$W/tmp/compiler-bootstrap.tar.bz2" ] || curl -LsSf https://micro.mamba.pm/api/micromamba/linux-64/latest -o "$W/tmp/compiler-bootstrap.tar.bz2"
      "$W/.venv/bin/python" -c 'import tarfile,sys; t=tarfile.open(sys.argv[1]); t.extract("bin/micromamba",path=sys.argv[2],filter="data")' "$W/tmp/compiler-bootstrap.tar.bz2" "$W"
    fi
    "$W/bin/micromamba" create -y --no-rc -p "$W/tools/compiler" -c conda-forge 'c-compiler' 'cxx-compiler'
  fi
  "$CC" --version | head -1
  "$CXX" --version | head -1
  for spec in "coder $CODER_REPO $CODER_REV" "verifier $VERIFIER_REPO $VERIFIER_REV"; do
    set -- $spec
    if [ ! -f "$W/models/$1/.revision" ] || [ "$(cat "$W/models/$1/.revision")" != "$3" ]; then
      "$W/.venv/bin/python" -c "from huggingface_hub import snapshot_download as s; s('$2', revision='$3', local_dir='$W/models/$1')"
      echo "$3" > "$W/models/$1/.revision"
    fi
  done
  rm -rf "$W/cache/uv" "$W/cache/pip" "$TMPDIR"/*   # wheel caches are not needed after install (disk is shared)
  du -sh "$W" 2>/dev/null
}

serve() {  # name port kv util
  local name=$1 port=$2 kv=$3 util=$4
  if alive "$name"; then echo "$name already running"; return; fi
  : "${BIND_IP:?BIND_IP is required}" "${LLM_API_KEY:?LLM_API_KEY is required}"
  # The bearer key is read from the environment (VLLM_API_KEY), so it never appears in the process list.
  VLLM_API_KEY=$LLM_API_KEY nohup setsid "$W/.venv/bin/python" -m vllm.entrypoints.openai.api_server \
    --model "$W/models/$name" --served-model-name "$name" --host "$BIND_IP" --port "$port" \
    --enable-prefix-caching --seed 0 --dtype bfloat16 --max-model-len $MAX_MODEL_LEN \
    --gpu-memory-utilization "$util" --kv-cache-memory-bytes "$kv" \
    --max-num-seqs $MAX_SEQS --max-num-batched-tokens $PREFILL --enable-chunked-prefill \
    --language-model-only --reasoning-parser qwen3 --disable-log-requests \
    > "$W/logs/$name.log" 2>&1 < /dev/null &
  echo $! > "$W/run/$name.pid"
  for _ in $(seq 1 180); do  # up to 15 minutes (first start compiles)
    if curl -sf -m 5 "http://$BIND_IP:$port/health" >/dev/null; then echo "$name ready on $BIND_IP:$port"; return; fi
    if ! alive "$name"; then echo "$name exited during startup:"; tail -200 "$W/logs/$name.log"; return 1; fi
    sleep 5
  done
  echo "$name did not become healthy"; tail -200 "$W/logs/$name.log"; return 1
}

start() {
  # Sequential start: each server profiles memory while the other is idle.
  serve coder 8000 $CODER_KV $CODER_UTIL
  serve verifier 8001 $VERIFIER_KV $VERIFIER_UTIL
  grep -h "KV cache size" "$W/logs/coder.log" "$W/logs/verifier.log" || true
  nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader
}

status() {
  for name in coder verifier; do alive "$name" && echo "$name running (pid $(cat "$W/run/$name.pid"))" || echo "$name stopped"; done
  nvidia-smi --query-gpu=memory.used,memory.total,utilization.gpu --format=csv,noheader
  du -sh "$W" 2>/dev/null; df -h "$W" | tail -1
}

stop() {
  for name in coder verifier; do
    if alive "$name"; then
      pid=$(cat "$W/run/$name.pid"); kill -TERM -- -"$pid" 2>/dev/null || true
      for _ in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
      kill -KILL -- -"$pid" 2>/dev/null || true
    fi
    rm -f "$W/run/$name.pid"
  done
  # Engine-core children are spawned from the same venv interpreter; only this folder's venv is touched.
  pkill -TERM -u "$(id -u)" -f "$W/.venv/bin/python" 2>/dev/null || true
  sleep 3
  pkill -KILL -u "$(id -u)" -f "$W/.venv/bin/python" 2>/dev/null || true
}

clean() {  # keep venv, python, models and compile caches; drop everything run-specific
  rm -rf "$W/logs" "$W/run" "$W/tmp" "$W/home" "$W/config" "$W/share" "$W/state" "$W/cache/uv" "$W/cache/pip"
  du -sh "$W" 2>/dev/null
}

setup_runner() {  # CPU-only runner env for detached jobs; kept apart from the vLLM venv
  [ -x "$W/runner/bin/python" ] || uv venv "$W/runner" --python 3.12
  uv pip install --python "$W/runner/bin/python" 'pandas==2.2.1' 'numpy==1.26.4' 'duckdb==1.5.6' 'openpyxl==3.1.2' \
     'requests==2.32.3' 'python-calamine>=0.3'
  rm -rf "$W/cache/uv"
}

job_alive() {
  [ -f "$W/job/job.pid" ] && kill -0 "$(cat "$W/job/job.pid")" 2>/dev/null
}

case "${1:-}" in
  setup) setup ;;
  setup-runner) setup_runner ;;
  job-launch)
    [ -f "$W/job/job.sh" ] && [ -d "$W/job/code" ] || { echo "No uploaded job"; exit 2; }
    [ ! -f "$W/job/DONE" ] && ! job_alive || { echo "A job already ran or is running"; exit 2; }
    cd "$W/job"
    RUN_ARGS=${RUN_ARGS:-} nohup setsid bash "$W/job/job.sh" "$W" > "$W/job/job.log" 2>&1 < /dev/null &
    echo $! > "$W/job/job.pid"
    sleep 2; job_alive && echo "job started (pid $(cat "$W/job/job.pid"))" || { echo "job exited:"; cat "$W/job/job.log"; exit 1; }
    ;;
  job-status)
    if [ ! -d "$W/job" ]; then echo "no job"; exit 0; fi
    job_alive && echo "job RUNNING" || echo "job not running"
    [ -f "$W/job/DONE" ] && echo "DONE at $(cat "$W/job/DONE"), exit $(cat "$W/job/out/EXIT_CODE" 2>/dev/null)"
    tail -5 "$W/job/job.log" 2>/dev/null
    printf 'predictions: '; wc -l < "$W/job/out/submission.jsonl" 2>/dev/null || echo 0
    tail -2 "$W/job/out/inference.log" 2>/dev/null
    status
    ;;
  job-fetch)  # tar of the results only, on stdout
    [ -d "$W/job/out" ] || { echo "no results" >&2; exit 2; }
    tar -C "$W/job" -cf - out job.log
    ;;
  job-kill)  # TERM the job's process group; its trap stops servers and deletes code/data
    if job_alive; then
      pid=$(cat "$W/job/job.pid"); kill -TERM -- -"$pid" 2>/dev/null || kill -TERM "$pid"
      for _ in $(seq 1 120); do [ -f "$W/job/DONE" ] && break; sleep 1; done
    fi
    stop; clean > /dev/null
    rm -rf "$W/job/code" "$W/job/data" "$W/job/cache" "$W/job/tmp" "$W/job/home"
    echo "killed; results (if any) remain in job/out until job-clean"
    ;;
  job-clean)
    job_alive && { echo "job still running; use job-kill"; exit 2; }
    rm -rf "$W/job"; echo "job folder removed"; du -sh "$W"
    ;;
  start) start ;;
  status) status ;;
  check)
    "$CC" --version | head -1
    "$CXX" --version | head -1
    uv pip check --python "$W/.venv/bin/python"
    "$W/.venv/bin/python" -c 'import json,sys,torch,vllm; print(json.dumps({"python":sys.version,"torch":torch.__version__,"cuda":torch.version.cuda,"vllm":vllm.__version__}))'
    for name in coder verifier; do printf '%s ' "$name"; cat "$W/models/$name/.revision"; done
    du -sh "$W"
    ;;
  logs) cat "$W/logs/${2:?name}.log" ;;
  stop) stop ;;
  clean) stop; clean ;;
  purge) stop; find "$W" -mindepth 1 -maxdepth 1 -exec rm -rf {} + ; ls -la "$W" ;;
  *) echo "usage: setup|start|status|logs <name>|stop|clean|purge"; exit 2 ;;
esac
