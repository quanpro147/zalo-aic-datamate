"""Build a code-only Colab package from the frozen c0414 public snapshot."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

from build_public_lora_upload import code, md


KHOA = Path(__file__).resolve().parents[1]
NOTEBOOK = "colab_private_test_v2_a10040.ipynb"
FROZEN = KHOA / "drive_upload_public1000_round4_c0414/khoa"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=FROZEN)
    parser.add_argument("--output", type=Path, default=KHOA / "drive_upload_private_test_v2_a10040")
    args = parser.parse_args()
    output = args.output / "private_test_v2_colab"
    frozen_manifest = json.loads((args.source / "UPLOAD_MANIFEST.json").read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=True)
    code_hashes = {}
    for name, entry in sorted(frozen_manifest["sha256"].items()):
        if Path(name).suffix not in (".py", ".txt") or name == "UPLOAD_README.txt":
            continue
        source = args.source / name
        if digest(source) != entry["sha256"]:
            raise ValueError(f"Frozen c0414 source differs from manifest: {name}")
        if name == "colab_public_workflow.py":
            source = KHOA / name  # adds optional budget-stop and leaves policy defaults intact
        destination = output / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        code_hashes[name] = digest(destination)
    for name in ("colab_private_test_v2.py", "train_lora_a100.py"):
        shutil.copyfile(KHOA / name, output / name)
        code_hashes[name] = digest(output / name)
    notebook = {
        "nbformat": 4, "nbformat_minor": 0,
        "metadata": {"colab": {"provenance": []}, "accelerator": "GPU",
                     "kernelspec": {"name": "python3", "display_name": "Python 3"}},
        "cells": [
            md("# Private Test V2 · A100 40 GB\n\n"
               "Chọn GPU A100 và Run all. Notebook chạy 9B c0414 trước, rồi 4B @0.95 "
               "cho các câu abstain có ứng viên. Kết quả lưu trong `MyDrive/ZAIC/khoa/results`."),
            code("""from pathlib import Path
import subprocess
import sys
from google.colab import drive

drive.mount('/content/drive')
ROOT = Path('/content/drive/MyDrive/ZAIC')
BUNDLE = ROOT / 'private_test_v2_colab'
PRIVATE_TEST_V2_DIR = ''  # tự dò, hoặc điền đường dẫn đầy đủ đến folder dữ liệu đã giải nén
RESUME_RUN_NAME = ''      # điền đúng tên folder private_test_v2_c0414_... khi resume
AUTO_RELEASE_GPU = True

runner = BUNDLE / 'colab_private_test_v2.py'
assert runner.is_file(), f'Upload nguyên folder private_test_v2_colab lên {ROOT}'
command = [sys.executable, str(runner), '--root', str(ROOT)]
if PRIVATE_TEST_V2_DIR:
    command += ['--split-dir', PRIVATE_TEST_V2_DIR]
if RESUME_RUN_NAME:
    command += ['--resume-run', RESUME_RUN_NAME]
"""),
            code("""from google.colab import runtime

try:
    subprocess.run(command, check=True)
finally:
    if AUTO_RELEASE_GPU:
        print('Đang flush Drive và trả GPU...', flush=True)
        drive.flush_and_unmount()
        runtime.unassign()
"""),
        ],
    }
    (output / NOTEBOOK).write_text(json.dumps(notebook, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "PRIVATE_V2_UPLOAD_MANIFEST.json").write_text(json.dumps({
        "version": "private-test-v2-a10040-c0414",
        "code_sha256": code_hashes,
        "notebook_sha256": digest(output / NOTEBOOK),
    }, indent=2) + "\n", encoding="utf-8")
    paths = [output / name for name in code_hashes]
    paths += [output / NOTEBOOK, output / "PRIVATE_V2_UPLOAD_MANIFEST.json"]
    print(f"{len(paths)} files, {sum(path.stat().st_size for path in paths):,} bytes | {output}")


if __name__ == "__main__":
    main()
