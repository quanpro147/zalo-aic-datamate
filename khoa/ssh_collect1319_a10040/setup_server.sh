#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"
INFER_ENV="${INFER_ENV:-$ROOT/.venv-infer}"
MERGE_ENV="${MERGE_ENV:-$ROOT/.venv-merge}"

if ! command -v nvidia-smi >/dev/null; then
  echo "ERROR: khong tim thay nvidia-smi. Can server Linux co NVIDIA driver va A100 40GB." >&2
  exit 2
fi

GPU_MIB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -n1 | tr -d ' ')"
if [[ ! "$GPU_MIB" =~ ^[0-9]+$ ]] || (( GPU_MIB < 38000 )); then
  echo "ERROR: GPU dau tien chi co ${GPU_MIB:-unknown} MiB; can A100 >= 40GB." >&2
  exit 2
fi

"$PYTHON_BIN" -c 'import sys; assert (3,10) <= sys.version_info[:2] <= (3,13), sys.version'

if [[ ! -x "$INFER_ENV/bin/python" ]]; then
  "$PYTHON_BIN" -m venv "$INFER_ENV"
fi
"$INFER_ENV/bin/python" -m pip install --upgrade pip wheel setuptools
"$INFER_ENV/bin/python" -m pip install -r "$ROOT/requirements-gpu.txt"

if [[ ! -x "$MERGE_ENV/bin/python" ]]; then
  "$PYTHON_BIN" -m venv "$MERGE_ENV"
fi
"$MERGE_ENV/bin/python" -m pip install --upgrade pip wheel setuptools
"$MERGE_ENV/bin/python" -m pip install -r "$ROOT/requirements-train.txt"

"$INFER_ENV/bin/python" - <<'PY'
import torch, vllm
print('CUDA:', torch.cuda.is_available(), 'torch:', torch.__version__, 'vllm:', vllm.__version__)
assert torch.cuda.is_available()
PY

echo "[1/1] Cai dat xong. Lan sau khong can chay lai setup_server.sh neu hai venv van con."
