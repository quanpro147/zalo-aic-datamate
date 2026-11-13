"""Merge the trained 4B verifier LoRA into its pinned Qwen3.5-4B base (BF16) for offline inference.

The merged checkpoint is scored by selector4b.py without PEFT, so the Docker image needs no PEFT.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for block in iter(lambda: fh.read(1 << 24), b''):
            h.update(block)
    return h.hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--base_model', required=True, type=Path)
    p.add_argument('--adapter', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    a = p.parse_args()
    if a.output.exists():
        raise FileExistsError(a.output)
    import torch
    from transformers import AutoModelForImageTextToText, AutoTokenizer
    from peft import PeftModel
    from selector4b import disable_torchao_dispatcher
    base = AutoModelForImageTextToText.from_pretrained(a.base_model, dtype=torch.bfloat16, device_map={'': 0},
                                                       local_files_only=True)
    disable_torchao_dispatcher()
    model = PeftModel.from_pretrained(base, str(a.adapter), is_trainable=False)
    merged = model.merge_and_unload(safe_merge=True)
    merged.save_pretrained(a.output, safe_serialization=True, max_shard_size='4GB')
    AutoTokenizer.from_pretrained(a.base_model, local_files_only=True).save_pretrained(a.output)
    revision = (a.base_model/'.zaic_revision').read_text().strip() if (a.base_model/'.zaic_revision').exists() else None
    receipt = {'base_model': 'Qwen/Qwen3.5-4B', 'revision': revision,
               'adapter_files': {f.name: sha(f) for f in sorted(a.adapter.iterdir()) if f.is_file()},
               'merged_files': {f.name: sha(f) for f in sorted(a.output.iterdir()) if f.is_file()}}
    (a.output/'merge_complete.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in receipt.items() if k != 'merged_files'}, indent=2))


if __name__ == '__main__':
    main()
