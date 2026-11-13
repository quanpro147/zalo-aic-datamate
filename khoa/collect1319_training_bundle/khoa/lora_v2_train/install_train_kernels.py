"""Install pinned training kernels while preserving the active Torch/CUDA stack."""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--requirements', required=True, type=Path)
    a = p.parse_args()
    if sys.prefix == sys.base_prefix:
        raise RuntimeError('Run with private training venv Python, not Colab kernel Python')
    pinned = {n: importlib.metadata.version(n) for n in ('torch','triton','transformers','peft')}
    constraint = Path(sys.prefix)/'kernel_stack_constraints.txt'
    constraint.write_text(''.join(f'{n}=={v}\n' for n,v in pinned.items()), encoding='utf-8')
    env = os.environ.copy()
    env.setdefault('MAX_JOBS', '2')
    env.setdefault('TORCH_CUDA_ARCH_LIST', '8.0')  # this package is for A100 training
    def run(args):
        subprocess.run([sys.executable,'-m','pip',*args], check=True, env=env)
    print('[1/3] prepare kernel build tools; preserve Torch/Transformers versions', flush=True)
    run(['install','ninja','packaging','setuptools','wheel','-c',str(constraint)])
    print('[2/3] install pinned FLA and causal-conv1d; source build may take several minutes', flush=True)
    run(['install','--no-build-isolation','-r',str(a.requirements),'-c',str(constraint)])
    actual = {n: importlib.metadata.version(n) for n in pinned}
    if pinned != actual:
        raise RuntimeError('Training stack unexpectedly changed')
    print('[3/3] installed; trainer will verify selected kernels and CUDA backward', flush=True)
    print(json.dumps({'preserved_stack': actual}), flush=True)


if __name__ == '__main__':
    main()
