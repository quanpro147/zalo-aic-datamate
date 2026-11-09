"""Build the small, no-zip G4 upload folder for the code-path diagnostic."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--output_root", type=Path, default=ROOT / "drive_upload_g4_codepath_v1v2")
parser.add_argument("--refresh", action="store_true")
args = parser.parse_args()
dest = args.output_root / "khoa"
if dest.exists() and not args.refresh:
    raise FileExistsError(dest)
dest.mkdir(parents=True, exist_ok=args.refresh)

files = (
    "run.py", "start_servers.py", "stop_servers.py", "warmup_servers.py", "monitor_vram.py",
    "runtime_profiles.py", "colab_public_workflow.py", "setup_colab.py", "precache.py",
    "prepare_submission.py", "evaluate.py", "export_debug.py", "requirements.txt", "requirements-gpu.txt",
    "colab_codepath_v1v2_g4.ipynb",
)
for name in files:
    shutil.copy2(ROOT / name, dest / name)
shutil.copytree(ROOT / "datamate", dest / "datamate", dirs_exist_ok=args.refresh, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
shutil.copytree(ROOT / "codepath_v1v2", dest / "codepath_v1v2", dirs_exist_ok=args.refresh)
(dest / "tools").mkdir(exist_ok=args.refresh)
shutil.copy2(ROOT / "tools" / "analyze_code_vote.py", dest / "tools" / "analyze_code_vote.py")

(dest / "UPLOAD_README.txt").write_text(
    "Copy/merge this khoa folder into MyDrive/ZAIC/khoa and replace matching source files.\n"
    "Keep existing sample100_v2_data (or data_raw/train/data), results and ZAIC_assets on Drive.\n"
    "Open colab_codepath_v1v2_g4.ipynb, choose G4, leave RESUME_RUN_NAME empty, then Run all.\n"
    "This is a 99-question training diagnostic selected to require model code; it is not a public-score estimate.\n",
    encoding="utf-8",
)
hashes = {p.relative_to(dest).as_posix(): {"bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
          for p in dest.rglob("*") if p.is_file() and p.name != 'UPLOAD_MANIFEST.json'}
manifest = {"files": len(hashes), "bytes": sum(x["bytes"] for x in hashes.values()), "sha256": hashes,
            "requires_existing": "Business tables on Drive and MyDrive/ZAIC_assets"}
(dest / "UPLOAD_MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"folder": str(dest), "files": manifest["files"], "MiB": round(manifest["bytes"] / 1048576, 3)}, ensure_ascii=False))
