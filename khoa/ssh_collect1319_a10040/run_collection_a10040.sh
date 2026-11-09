#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_MODEL="${BASE_MODEL:?Can dat BASE_MODEL=/duong/dan/model-Qwen3.5-9B-pinned}"
ADAPTER_RUN="${ADAPTER_RUN:?Can dat ADAPTER_RUN=/duong/dan/run-adapter-v1}"
DATA_DIR="${DATA_DIR:-$ROOT/data/train}"
WORK_DIR="${WORK_DIR:-$ROOT/work}"
RUN_NAME="${RUN_NAME:-collect1319_a10040_v1}"
MAX_SESSION_SECONDS="${MAX_SESSION_SECONDS:-604800}"
CHUNK_BUDGET_SECONDS="${CHUNK_BUDGET_SECONDS:-7200}"
INFER_PYTHON="${INFER_ENV:-$ROOT/.venv-infer}/bin/python"
MERGE_PYTHON="${MERGE_ENV:-$ROOT/.venv-merge}/bin/python"
RUN_DIR="$WORK_DIR/results/$RUN_NAME"
MERGED_MODEL="$WORK_DIR/merged_adapter_v1"

die(){ echo "ERROR: $*" >&2; exit 2; }
[[ -x "$INFER_PYTHON" && -x "$MERGE_PYTHON" ]] || die "Chua co environment. Chay: bash setup_server.sh"
[[ -f "$BASE_MODEL/config.json" ]] || die "BASE_MODEL khong co config.json: $BASE_MODEL"
[[ -f "$ADAPTER_RUN/train_config.json" && -f "$ADAPTER_RUN/train_status.json" ]] || die "ADAPTER_RUN thieu train_config.json/train_status.json"
[[ -f "$ADAPTER_RUN/adapter_final/adapter_config.json" ]] || die "ADAPTER_RUN thieu adapter_final"
[[ -d "$DATA_DIR" ]] || die "Khong thay DATA_DIR: $DATA_DIR"

GPU_MIB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -n1 | tr -d ' ')"
[[ "$GPU_MIB" =~ ^[0-9]+$ ]] && (( GPU_MIB >= 38000 )) || die "Can A100 >=40GB; GPU0=${GPU_MIB:-unknown} MiB"

EXPECTED_REV="$($MERGE_PYTHON -c 'import json,sys; print(json.load(open(sys.argv[1]))["revision"])' "$ADAPTER_RUN/train_config.json")"
if [[ -f "$BASE_MODEL/.revision" ]]; then
  ACTUAL_REV="$(tr -d '\r\n ' < "$BASE_MODEL/.revision")"
  [[ "$ACTUAL_REV" == "$EXPECTED_REV" ]] || die "Sai revision base: can $EXPECTED_REV, dang co $ACTUAL_REV"
elif [[ "$(realpath "$BASE_MODEL")" != *"$EXPECTED_REV"* ]]; then
  die "Khong xac minh duoc revision base $EXPECTED_REV. Dung download_base_model.sh de tai dung checkpoint."
fi

mkdir -p "$RUN_DIR" "$WORK_DIR/cache"
if [[ -f "$RUN_DIR/server_logs/pids.json" ]]; then
  "$INFER_PYTHON" "$ROOT/stop_servers.py" --log_dir "$RUN_DIR/server_logs" --grace_seconds 10 || true
fi

GPU_USED="$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -n1 | tr -d ' ')"
if [[ "$GPU_USED" =~ ^[0-9]+$ ]] && (( GPU_USED > 2048 )); then
  die "GPU dang dung ${GPU_USED} MiB. Hay dam bao A100 trong truoc khi chay."
fi

export PYTHONUNBUFFERED=1 TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=1
export DATAMATE_CACHE="$WORK_DIR/cache" DATAMATE_SQL_THREADS=2
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

echo "[1/4] Merge adapter v1 vao base BF16 (lan sau se verify va dung lai)"
"$MERGE_PYTHON" "$ROOT/tools/merge_pilot_lora.py" \
  --training_run "$ADAPTER_RUN" --base_model "$BASE_MODEL" \
  --output "$MERGED_MODEL" --receipt "$RUN_DIR/merge_receipt.json"

echo "[2/4] Kiem tra du 18 business va precache"
BUSINESSES="$($INFER_PYTHON - "$ROOT/collect1319/manifest.json" "$ROOT/collect1319" <<'PY'
import json,sys
from pathlib import Path
spec=json.load(open(sys.argv[1],encoding='utf-8')); root=Path(sys.argv[2]); ids=set()
for chunk in spec['chunks']:
    if chunk['mode']=='intent':
        for line in (root/'chunks'/chunk['name']/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines():
            if line.strip(): ids.add(json.loads(line)['business_id'])
print('\n'.join(sorted(ids)))
PY
)"
while IFS= read -r business; do [[ -z "$business" || -d "$DATA_DIR/$business" ]] || die "DATA_DIR thieu $business"; done <<< "$BUSINESSES"
mapfile -t BUSINESS_ARRAY <<< "$BUSINESSES"
"$INFER_PYTHON" "$ROOT/precache.py" --data_dir "$DATA_DIR" --workers 4 \
  --only "${BUSINESS_ARRAY[@]}" --report --execution_check

echo "[3/4] Sinh data. Co the ngat va chay lai cung RUN_NAME=$RUN_NAME de resume."
"$INFER_PYTHON" "$ROOT/colab_collect1319_workflow.py" \
  --collection "$ROOT/collect1319" --data_dir "$DATA_DIR" --model "$MERGED_MODEL" \
  --run_dir "$RUN_DIR" --profile a10040 --max_session_seconds "$MAX_SESSION_SECONDS" \
  --chunk_budget "$CHUNK_BUDGET_SECONDS"

echo "[4/4] Trang thai"
"$INFER_PYTHON" - "$RUN_DIR/collection_status.json" <<'PY'
import json,sys
s=json.load(open(sys.argv[1],encoding='utf-8'))
print(json.dumps(s,ensure_ascii=False,indent=2))
if s.get('status')!='completed':
    print('CHUA XONG: chay lai dung lenh cu de resume.',file=sys.stderr);raise SystemExit(3)
PY
echo "HOAN TAT: $RUN_DIR"
