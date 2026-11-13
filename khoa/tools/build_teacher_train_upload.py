"""Make the compact A10080 training bundle for verified teacher continuation."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from build_lora_v2_train_upload import build


PARENT_RUN = "lora_v2_a100_20261110_082011_743250"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--parent_run", default=PARENT_RUN)
    args = parser.parse_args()
    build(args.out, args.data)
    notebook = args.out / "khoa/lora_v2_train/colab_train_lora_v2_a100.ipynb"
    nb = json.loads(notebook.read_text(encoding="utf-8"))
    changes = 0
    for cell in nb["cells"]:
        source = "".join(cell.get("source", []))
        revised = source.replace("PARENT_RUN_NAME='lora_a100_20261108_023203_335385'", f"PARENT_RUN_NAME='{args.parent_run}'")
        revised = revised.replace("'--learning_rate','0.00002'", "'--learning_rate','0.00002'")
        if revised != source:
            changes += 1
            cell["source"] = revised.splitlines(keepends=True)
    if changes != 1:
        raise ValueError("Expected exactly one parent adapter setting in notebook")
    notebook.write_text(json.dumps(nb, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    guide = args.out / "khoa/lora_v2_train/TEACHER_CONTINUATION.md"
    guide.write_text(f"""# Final teacher continuation train

Use A100 80GB. This is a fresh one-epoch BF16 LoRA run warm-started with
`--init_adapter` from `{args.parent_run}/adapter_final`; it is not a resume of
the parent optimizer. Configuration: LoRA BF16, rank 16, learning rate 2e-5,
gradient accumulation 16 and one epoch.

The dataset keeps all 74 prior Codex teacher records, adds the replayed public
abstain records, and uses deterministic general rehearsal. Verify
`effective_mode: lora`. Evaluate with the current public policy and keep this
adapter only when the reported public score is at least 0.621.
""", encoding="utf-8")
    upload_manifest = args.out / "khoa/lora_v2_train/UPLOAD_MANIFEST.json"
    manifest = json.loads(upload_manifest.read_text(encoding="utf-8"))
    data_manifest = json.loads((args.out / "khoa/lora_v2_train/DATA_MANIFEST.json").read_text(encoding="utf-8"))
    manifest["teacher"] = data_manifest["teacher"]
    manifest["parent_run"] = args.parent_run
    # build_lora_v2_train_upload writes its manifest before this builder patches
    # the notebook and adds the guide. Recompute every file receipt so upload
    # verification describes the bytes the user actually receives.
    files = {}
    for path in sorted((args.out / "khoa/lora_v2_train").iterdir()):
        if path.is_file() and path != upload_manifest:
            files[path.name] = {"bytes": path.stat().st_size,
                                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    manifest["files"] = files
    manifest["bytes"] = sum(item["bytes"] for item in files.values())
    upload_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Teacher training bundle ready: {args.out / 'khoa/lora_v2_train'}", flush=True)


if __name__ == "__main__":
    main()
