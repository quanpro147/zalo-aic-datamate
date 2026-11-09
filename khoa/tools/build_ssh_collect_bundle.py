"""Build the portable SSH A10040 collector from repository sources.

The output intentionally includes train databases (~185 MiB before compression),
but never includes model weights, adapters, cache, venvs, or prior results.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import tempfile

from build_collect1319_upload import build as build_colab_package


ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
TEMPLATE = ROOT / "ssh_collect1319_a10040"
TEMPLATE_FILES = (
    "README_SSH_A10040.md",
    "setup_server.sh",
    "download_base_model.sh",
    "run_collection_a10040.sh",
    "pack_result.sh",
)


def build(output: Path) -> None:
    output = output.resolve()
    if output.exists():
        raise FileExistsError(output)
    source_data = REPO / "data_raw/train/data"
    if not source_data.is_dir():
        raise FileNotFoundError(source_data)
    for name in TEMPLATE_FILES:
        if not (TEMPLATE / name).is_file():
            raise FileNotFoundError(TEMPLATE / name)
    with tempfile.TemporaryDirectory(prefix="collect1319_ssh_") as temporary:
        stage = Path(temporary) / "colab"
        build_colab_package(stage)
        shutil.copytree(stage / "khoa", output)
    shutil.copytree(source_data, output / "data/train")
    for name in TEMPLATE_FILES:
        shutil.copy2(TEMPLATE / name, output / name)
    files = sum(path.is_file() for path in output.rglob("*"))
    size = sum(path.stat().st_size for path in output.rglob("*") if path.is_file())
    print(f"[{files}/{files}] SSH bundle: {output} ({size / 1048576:.2f} MiB)", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    build(parser.parse_args().out)
