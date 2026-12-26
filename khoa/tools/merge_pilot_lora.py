"""Merge the completed pilot adapter into its pinned BF16 base on local SSD."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from train_lora_a100 import configure_lora_backends


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def adapter_identity(run, adapter_subdir='adapter_final'):
    config = json.loads((run/'train_config.json').read_text(encoding='utf-8'))
    adapter = run/adapter_subdir
    if adapter_subdir == 'adapter_final':
        status = json.loads((run/'train_status.json').read_text(encoding='utf-8'))
        if status.get('status') != 'completed' or not isinstance(status.get('records'),int) or status['records']<1:
            raise ValueError('Expected a completed training run; inspect train_status.json')
        checkpoint_step = None
    else:
        state_path = adapter/'checkpoint_state.json'
        if not state_path.exists():
            raise ValueError('Checkpoint is incomplete: missing checkpoint_state.json')
        state = json.loads(state_path.read_text(encoding='utf-8'))
        if state.get('config') != config:
            raise ValueError('Checkpoint config differs from parent train_config.json')
        checkpoint_step = state.get('global_step')
        if not isinstance(checkpoint_step, int) or checkpoint_step < 1:
            raise ValueError('Checkpoint has invalid global_step')
    files = sorted(adapter.glob('*.safetensors'))
    if not files or not (adapter/'adapter_config.json').exists():
        raise ValueError('Missing adapter weights/config; upload the actual training run, not its notebook')
    if config['model'] != 'Qwen/Qwen3.5-9B':
        raise ValueError('Unexpected base model')
    return {'model': config['model'], 'revision': config['revision'],
            'adapter_subdir': adapter_subdir, 'checkpoint_step': checkpoint_step,
            'training_data_sha256': config['data_sha256'],
            'training_config_sha256': sha(run/'train_config.json'),
            'adapter_files': {p.name: sha(p) for p in [adapter/'adapter_config.json', *files]}}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--training_run', required=True, type=Path)
    p.add_argument('--adapter_subdir', default='adapter_final',
                   help='adapter_final or a completed checkpoint-NNNN directory')
    p.add_argument('--base_model', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--receipt', required=True, type=Path)
    a = p.parse_args()
    identity = adapter_identity(a.training_run, a.adapter_subdir)
    adapter = a.training_run/a.adapter_subdir
    marker = a.output/'merge_complete.json'
    if marker.exists():
        previous = json.loads(marker.read_text(encoding='utf-8'))
        if previous['identity'] != identity or previous['merger_sha256'] != sha(__file__):
            raise ValueError('Existing merged model has different provenance')
        for name, value in previous['merged_files'].items():
            if not (a.output/name).exists() or sha(a.output/name) != value:
                raise ValueError('Merged model missing/corrupted: '+name)
        a.receipt.write_text(json.dumps(previous, indent=2), encoding='utf-8')
        print('[3/3] verified existing merged model', flush=True)
        return
    if a.output.exists():
        raise FileExistsError('Incomplete merge; choose another local output directory')
    if shutil.disk_usage(a.output.parent).free < 24*1024**3:
        raise RuntimeError('Need at least 24 GiB free SSD for merged BF16 model')
    import torch
    from transformers import AutoModelForImageTextToText, AutoTokenizer
    from peft import PeftModel
    configure_lora_backends()
    # The restored base must be exactly the checkpoint used by the trainer.
    # Notebook checks setup_state.model_revisions against identity before here.
    print('[1/3] loading local BF16 base and trained adapter', flush=True)
    base = AutoModelForImageTextToText.from_pretrained(
        a.base_model, dtype=torch.bfloat16, device_map={'': 0}, local_files_only=True)
    adapted = PeftModel.from_pretrained(base, adapter, is_trainable=False)
    if not any('lora_' in name for name, _ in adapted.named_parameters()):
        raise RuntimeError('Adapter was not attached')
    print('[2/3] safe merge and save on local SSD', flush=True)
    merged = adapted.merge_and_unload(safe_merge=True)
    merged.save_pretrained(a.output, safe_serialization=True, max_shard_size='4GB')
    # Training never changes the tokenizer, so a published adapter may leave it out.
    tokenizer_dir = adapter if (adapter/'tokenizer.json').exists() else a.base_model
    AutoTokenizer.from_pretrained(tokenizer_dir, local_files_only=True).save_pretrained(a.output)
    report = {'identity': identity, 'merger_sha256': sha(__file__),
              'scope': 'merged model at ALL coder stages including intent; thinking policy unchanged',
              'merged_files': {f.name: sha(f) for f in sorted(a.output.iterdir()) if f.is_file()}}
    marker.write_text(json.dumps(report, indent=2), encoding='utf-8')
    a.receipt.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('[3/3] merged BF16 checkpoint ready; process exits before vLLM starts', flush=True)


if __name__ == '__main__':
    main()
