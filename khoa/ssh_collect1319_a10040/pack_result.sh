#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK_DIR="${WORK_DIR:-$ROOT/work}"
RUN_NAME="${RUN_NAME:-collect1319_a10040_v1}"
RUN_DIR="$WORK_DIR/results/$RUN_NAME"
OUT="${1:-$ROOT/${RUN_NAME}_RESULT.zip}"
PYTHON="${INFER_ENV:-$ROOT/.venv-infer}/bin/python"

[[ -x "$PYTHON" ]] || { echo "Thieu inference venv" >&2; exit 2; }
[[ -f "$RUN_DIR/collection_status.json" ]] || { echo "Khong thay run: $RUN_DIR" >&2; exit 2; }

"$PYTHON" - "$RUN_DIR" "$OUT" <<'PY'
from pathlib import Path
import json,sys,zipfile,hashlib
run,out=map(Path,sys.argv[1:])
status=json.loads((run/'collection_status.json').read_text(encoding='utf-8'))
if status.get('status')!='completed':raise SystemExit('Run chua completed; hay resume truoc khi dong goi')
files=sorted(p for p in run.rglob('*') if p.is_file())
with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for i,p in enumerate(files,1):
        z.write(p,(run.name/p.relative_to(run)).as_posix())
        if i%100==0 or i==len(files):print(f'[{i}/{len(files)}] packed',flush=True)
digest=hashlib.sha256(out.read_bytes()).hexdigest()
Path(str(out)+'.sha256').write_text(digest+'  '+out.name+'\n',encoding='utf-8')
print(out,round(out.stat().st_size/1024**2,2),'MiB',digest)
PY
