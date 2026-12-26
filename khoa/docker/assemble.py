"""Assemble the /code tree (without model weights, which become separate layers) on Colab.

python assemble.py --bundle BUNDLE --results DRIVE_RESULTS --final_run RUN --final_subdir checkpoint-NNNN \
    --selector_run SELECTOR_RUN --pylib PYLIB --coder_model MERGED_9B --verifier_model MERGED_4B --out /content/build/code

* follows the LoRA lineage backwards through train_config.json `init_adapter`, copies every run's
  config/status/logs and its final adapter (no optimizer state) into training_code/;
* checks that each run's `data_sha256` matches a packaged training dataset;
* writes training_code/data_manifest.json (path, bytes, sha256 of every file + lineage + base models).
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil

RUN_FILES = ('train_config.json', 'train_status.json', 'training_log.jsonl', 'training.log', 'token_lengths.json',
             'target_modules.json', 'backward_smoke.json', 'fast_kernel_preflight.json', 'unpack_sft.log',
             'train_environment.log', 'install_train.log', 'install_kernels.log', 'create_env.log',
             'portable_resume_audit.json', 'molab_training.log', 'resources.jsonl', 'transport_manifest.json')
ADAPTER_FILES = ('adapter_config.json', 'adapter_model.safetensors', 'checkpoint_state.json', 'README.md')
BASES = {'Qwen/Qwen3.5-9B': {'url': 'https://huggingface.co/Qwen/Qwen3.5-9B',
                             'revision': 'c202236235762e1c871ad0ccb60c8ee5ba337b9a', 'license': 'apache-2.0',
                             'parameters': 9653100000},
         'Qwen/Qwen3.5-4B': {'url': 'https://huggingface.co/Qwen/Qwen3.5-4B',
                             'revision': '851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a', 'license': 'apache-2.0',
                             'parameters': 4659900000}}


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for block in iter(lambda: fh.read(1 << 24), b''):
            h.update(block)
    return h.hexdigest()


def dataset_index(root):
    """sha256 of the original SFT jsonl -> packaged file (factored packages carry it inside)."""
    index = {}
    for p in sorted(root.rglob('*')):
        if p.suffix not in ('.json', '.jsonl') or p.stat().st_size < 10000:
            continue
        if p.name == 'dataset_factored.json':
            index[json.loads(p.read_text(encoding='utf-8'))['original_jsonl_sha256']] = p
        elif p.suffix == '.jsonl':
            index.setdefault(sha(p), p)
    return index


def lineage(results, run, subdir):
    chain = []
    while run:
        folder = results / run
        config = json.loads((folder / 'train_config.json').read_text(encoding='utf-8'))
        chain.append({'run': run, 'adapter_subdir': subdir, 'config': config})
        init = config.get('init_adapter') or ''
        run, subdir = (Path(init).parent.name, Path(init).name) if init else (None, None)
    return list(reversed(chain))


def main():
    p = argparse.ArgumentParser()
    for name in ('bundle', 'results', 'pylib', 'coder_model', 'verifier_model', 'out'):
        p.add_argument('--' + name, type=Path, required=True)
    p.add_argument('--final_run', required=True); p.add_argument('--final_subdir', required=True)
    p.add_argument('--selector_run', required=True)
    p.add_argument('--resume_segments', nargs='*', default=[],
                   help='earlier segments of the final run (same data/config, resumed elsewhere): logs only')
    a = p.parse_args()
    if a.out.exists():
        raise FileExistsError(a.out)
    a.out.mkdir(parents=True)
    shutil.copytree(a.bundle / 'src', a.out / 'src')
    shutil.copytree(a.pylib, a.out / 'pylib')
    shutil.copy2(a.bundle / 'docker' / 'predict.sh', a.out / 'predict.sh')
    shutil.copy2(a.bundle / 'docker' / 'README.md', a.out / 'README.md')
    shutil.copy2(a.bundle / 'docker' / 'requirements.txt', a.out / 'requirements.txt')
    tc = a.out / 'training_code'
    shutil.copytree(a.bundle / 'training_code', tc)
    shutil.copytree(a.bundle / 'docker', tc / 'docker')
    datasets = dataset_index(tc / 'data')
    runs = []
    for step in lineage(a.results, a.final_run, a.final_subdir):
        run, cfg = step['run'], step['config']
        src = a.results / run; dst = tc / 'logs' / run; dst.mkdir(parents=True)
        for name in RUN_FILES:
            if (src / name).exists():
                shutil.copy2(src / name, dst / name)
        adapter_dir = tc / 'checkpoints' / run / step['adapter_subdir']; adapter_dir.mkdir(parents=True)
        for name in ADAPTER_FILES:
            if (src / step['adapter_subdir'] / name).exists():
                shutil.copy2(src / step['adapter_subdir'] / name, adapter_dir / name)
        data = datasets.get(cfg['data_sha256'])
        if data is None:
            raise ValueError(f'{run}: training dataset {cfg["data_sha256"]} is not packaged')
        runs.append({'run': run, 'adapter': str(adapter_dir.relative_to(a.out.parent)), 'base_model': cfg['model'],
                     'base_revision': cfg['revision'], 'init_adapter_from': cfg.get('init_adapter') or None,
                     'dataset': str(data.relative_to(a.out.parent)), 'data_sha256': cfg['data_sha256'],
                     'records': cfg.get('records_kept'), 'learning_rate': cfg['learning_rate'],
                     'epochs': cfg['epochs'], 'rank': cfg['rank'], 'grad_accum': cfg['grad_accum'], 'seed': cfg['seed'],
                     'gpu': cfg.get('gpu'), 'versions': cfg.get('versions')})
        print('lineage:', run, '<-', cfg.get('init_adapter') or 'base', '| data', cfg['data_sha256'][:12], flush=True)
    final_cfg = runs[-1]
    segments = []
    for seg in a.resume_segments:
        src = a.results / seg
        found = sorted(d for d in src.glob('checkpoint-*') if (d / 'checkpoint_state.json').exists()) if src.is_dir() else []
        if not found and not (src / 'train_config.json').exists():
            print('WARNING: resume segment not on Drive, logs skipped:', seg, flush=True); continue
        dst = tc / 'logs' / seg; dst.mkdir(parents=True)
        last = found[-1] if found else None
        if last is not None:
            shutil.copy2(last / 'checkpoint_state.json', dst / f'{last.name}_checkpoint_state.json')
        if (src / 'train_config.json').exists():
            cfg = json.loads((src / 'train_config.json').read_text(encoding='utf-8'))
        else:   # segment ended by the host before its final upload: its checkpoints carry the same config
            cfg = json.loads((last / 'checkpoint_state.json').read_text(encoding='utf-8'))['config']
        if cfg['data_sha256'] != final_cfg['data_sha256'] or Path(cfg.get('init_adapter') or '').name != Path(final_cfg['init_adapter_from'] or '').name:
            raise ValueError(f'{seg} is not a resume segment of {a.final_run}')
        for name in RUN_FILES:
            if (src / name).exists():
                shutil.copy2(src / name, dst / name)
        segments.append({'run': seg, 'last_checkpoint': last.name if last else None, 'gpu': cfg.get('gpu'), 'versions': cfg.get('versions')})
        print('resume segment:', seg, '| data', cfg['data_sha256'][:12], flush=True)
    runs[-1]['resume_segments_before'] = segments
    sel = a.results / a.selector_run; sdst = tc / 'logs' / a.selector_run; sdst.mkdir(parents=True)
    for name in ('train.log', 'calibrate.log', 'calibration.json', 'score_calib.log', 'calib_scores.jsonl',
                 'download_4b.log'):
        if (sel / name).exists():
            shutil.copy2(sel / name, sdst / name)
    for name in ('train_config.json', 'train_status.json', 'training_log.jsonl'):
        if (sel / 'verifier' / name).exists():
            shutil.copy2(sel / 'verifier' / name, sdst / name)
    vdst = tc / 'checkpoints' / a.selector_run / 'adapter_final'; vdst.mkdir(parents=True)
    for f in (sel / 'verifier' / 'adapter_final').iterdir():
        if f.name in ('adapter_config.json', 'adapter_model.safetensors', 'README.md'):
            shutil.copy2(f, vdst / f.name)
    for name, model in (('qwen35_9b_datamate', a.coder_model), ('qwen35_4b_verifier_merged', a.verifier_model)):
        for receipt in ('merge_complete.json',):
            if (model / receipt).exists():
                shutil.copy2(model / receipt, tc / 'logs' / f'{name}_{receipt}')
    files = {}
    for f in sorted(tc.rglob('*')):
        if f.is_file():
            files[str(f.relative_to(a.out.parent))] = {'bytes': f.stat().st_size, 'sha256': sha(f)}
    models = {}
    for name, model in (('qwen35_9b_datamate', a.coder_model), ('qwen35_4b_verifier_merged', a.verifier_model)):
        models['code/models/' + name] = {f.name: {'bytes': f.stat().st_size, 'sha256': sha(f)}
                                         for f in sorted(model.iterdir()) if f.is_file()}
    manifest = {'team': 'FITHCMUS-6', 'base_models': BASES, 'lora_lineage_9b': runs,
                'final_9b_adapter': {'run': a.final_run, 'adapter_subdir': a.final_subdir},
                'verifier_4b': {'run': a.selector_run, 'base_model': 'Qwen/Qwen3.5-4B',
                                'dataset': 'code/training_code/data/selector4b_v1/selector_train.jsonl',
                                'adapter': f'code/training_code/checkpoints/{a.selector_run}/adapter_final'},
                'inference_models': models, 'files': files,
                'holdout_policy': 'no public_test/private_test question in any training set; validation631 held out until round 4 (final run)'}
    (tc / 'data_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({'files': len(files), 'MiB': round(sum(v['bytes'] for v in files.values()) / 2**20, 1),
                      'lineage': [r['run'] for r in runs]}, indent=1), flush=True)


if __name__ == '__main__':
    main()
