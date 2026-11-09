#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ADAPTER_RUN="${1:?Dung: bash download_base_model.sh /path/to/adapter_run [/path/to/base_model]}"
BASE_MODEL="${2:-$ROOT/external/base_model_qwen35_9b}"
PYTHON="$ROOT/.venv-merge/bin/python"

[[ -x "$PYTHON" ]] || { echo "Hay chay: bash setup_server.sh" >&2; exit 2; }
[[ -f "$ADAPTER_RUN/train_config.json" ]] || { echo "Thieu $ADAPTER_RUN/train_config.json" >&2; exit 2; }

readarray -t MODEL_INFO < <("$PYTHON" - "$ADAPTER_RUN/train_config.json" <<'PY'
import json,sys
c=json.load(open(sys.argv[1],encoding='utf-8'))
print(c['model']);print(c['revision'])
PY
)
MODEL_ID="${MODEL_INFO[0]}"
REVISION="${MODEL_INFO[1]}"

"$PYTHON" -m pip install 'huggingface-hub>=0.28'
"$PYTHON" - "$MODEL_ID" "$REVISION" "$BASE_MODEL" <<'PY'
from huggingface_hub import snapshot_download
from pathlib import Path
import sys
repo,revision,target=sys.argv[1:]
snapshot_download(repo_id=repo,revision=revision,local_dir=target)
Path(target,'.revision').write_text(revision+'\n',encoding='utf-8')
print('Downloaded',repo,revision,'to',target)
PY

echo "BASE_MODEL=$BASE_MODEL"
