"""Re-run the whole fine-tuning lineage from training_code/data_manifest.json (prints or runs commands).

python reproduce_training.py [--run] [--workdir /tmp/repro]

9B: successive BF16 LoRA runs (rank 16), each warm-started from the previous adapter, every one on
its own packaged dataset (sha256 checked); the last one is round 4 (414 steps). 4B verifier: one LoRA run on selector_train.jsonl.
Hardware used: A100 40/80 GB (9B), L4 24 GB (4B). Merging: tools/merge_pilot_lora.py, tools/merge_verifier_4b.py.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent            # training_code/
ROOT = HERE.parent.parent                         # directory holding code/


def main():
    p = argparse.ArgumentParser(); p.add_argument('--run', action='store_true')
    p.add_argument('--workdir', type=Path, default=Path('/tmp/repro'))
    a = p.parse_args()
    manifest = json.loads((HERE / 'data_manifest.json').read_text(encoding='utf-8'))
    commands, previous = [], None
    for step in manifest['lora_lineage_9b']:
        out = a.workdir / step['run']
        data = ROOT / step['dataset']
        sft = a.workdir / (step['run'] + '_sft.jsonl')
        if data.name == 'dataset_factored.json':
            commands.append([sys.executable, HERE / 'src' / 'tools' / 'unpack_sft.py', '--package', data, '--out', sft])
        else:
            sft = data
        cmd = [sys.executable, HERE / 'src' / 'train_lora_a100.py', '--data', sft, '--output', out,
               '--model', step['base_model'], '--revision', step['base_revision'], '--mode', 'auto',
               '--max_length', '32768', '--epochs', str(step['epochs']), '--grad_accum', str(step['grad_accum']),
               '--rank', str(step['rank']), '--learning_rate', str(step['learning_rate']), '--save_steps', '10',
               '--seed', str(step['seed']), '--require_fast_kernels']
        if previous:
            cmd += ['--init_adapter', previous]
        commands.append(cmd)
        previous = out / 'adapter_final'
    v = manifest['verifier_4b']
    commands.append([sys.executable, HERE / 'src' / 'selector4b.py', 'train', '--data', ROOT / v['dataset'],
                     '--model', '<local Qwen/Qwen3.5-4B @ 851bf6e8>', '--output', a.workdir / 'verifier',
                     '--epochs', '2', '--lr', '1e-4', '--rank', '16', '--grad_accum', '16'])
    for c in commands:
        line = ' '.join(shlex.quote(str(x)) for x in c)
        print(line, flush=True)
        if a.run:
            subprocess.run([str(x) for x in c], check=True)


if __name__ == '__main__':
    main()
