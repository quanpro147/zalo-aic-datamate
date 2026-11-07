"""Build a small, auditable khoa/ folder for Google Drive Colab runs."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import shutil


RUNTIME_DIRECTORIES = ('datamate',)
EXCLUDED_TOP_FILES = {'.DS_Store'}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(source: Path, output_root: Path, include_dirs=(), external_data: Path | None = None,
          notebook: str = 'colab_sample100_v2.ipynb', baseline_runs=()) -> Path:
    destination = output_root / 'khoa'
    if destination.exists():
        raise FileExistsError(f'Refusing to overwrite existing staging folder: {destination}')
    destination.mkdir(parents=True)

    copied=[]
    for path in sorted(source.iterdir()):
        if not path.is_file() or path.name in EXCLUDED_TOP_FILES or path.suffix=='.pyc':
            continue
        target=destination/path.name
        shutil.copy2(path,target)
        copied.append(target)
    for dirname in RUNTIME_DIRECTORIES:
        src=source/dirname; dst=destination/dirname
        shutil.copytree(src,dst,ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo'))
        copied.extend(path for path in dst.rglob('*') if path.is_file())
    for dirname in include_dirs:
        src=source/dirname; dst=destination/dirname
        if not src.is_dir(): raise FileNotFoundError(src)
        shutil.copytree(src,dst,ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo'))
        copied.extend(path for path in dst.rglob('*') if path.is_file())
    if external_data is not None:
        if not external_data.is_dir(): raise FileNotFoundError(external_data)
        dst=destination/'sample100_v2_data'
        shutil.copytree(external_data,dst,ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo'))
        copied.extend(path for path in dst.rglob('*') if path.is_file())
    if baseline_runs:
        baseline_root=destination/'comparison_baselines'
        baseline_root.mkdir()
        for run in baseline_runs:
            if not run.is_dir() or not (run/'submission.jsonl').is_file():
                raise FileNotFoundError(f'Incomplete comparison baseline: {run}')
            dst=baseline_root/run.name
            dst.mkdir()
            for name in ('submission.jsonl','run_status.json','public_run_snapshot.json'):
                src=run/name
                if src.is_file():
                    target=dst/name
                    shutil.copy2(src,target)
                    copied.append(target)
            if (run/'logs').is_dir():
                shutil.copytree(run/'logs',dst/'logs',ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo'))
                copied.extend(path for path in (dst/'logs').rglob('*.json') if path.is_file())

    hashes={str(path.relative_to(destination)).replace('\\','/'):{
        'bytes':path.stat().st_size,'sha256':sha256(path)} for path in sorted(copied)}
    diagnostic=external_data is not None
    manifest={
        'created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'purpose':('Self-contained Colab sample100_v2 diagnostic package.' if diagnostic else
                   'Minimal Colab public1000 runtime source; copy this khoa folder to MyDrive/ZAIC/khoa.'),
        'files':len(hashes),
        'bytes':sum(item['bytes'] for item in hashes.values()),
        'included_directories':list(RUNTIME_DIRECTORIES)+list(include_dirs)+(['sample100_v2_data'] if external_data else [])+
                               (['comparison_baselines'] if baseline_runs else []),
        'excluded':'results, validation, analysis, history, remote, tests, unrequested sample sets, caches and bytecode',
        'requires_separately':('MyDrive/ZAIC_assets only' if diagnostic else
                               'MyDrive/ZAIC/data_raw/public_test and MyDrive/ZAIC_assets'),
        'sha256':hashes,
    }
    (destination/'UPLOAD_MANIFEST.json').write_text(
        json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    instructions=('Copy this entire khoa folder to MyDrive/ZAIC/khoa.\n'
        'Keep prepared wheels/cache at MyDrive/ZAIC_assets.\n'
        f'Open khoa/{notebook} and leave RESUME_RUN_NAME empty.\n'
        'Diagnostic output stays under khoa/results; it is not copied to SUBMIT_PUBLIC.\n') if diagnostic else (
        'Copy this entire khoa folder to MyDrive/ZAIC/khoa.\n'
        'Keep data_raw/public_test at MyDrive/ZAIC/data_raw/public_test.\n'
        'Keep prepared wheels/cache at MyDrive/ZAIC_assets.\n'
        'Open khoa/colab_run.ipynb and leave RESUME_RUN_NAME empty for a new source version.\n'
        'Generated submission: MyDrive/ZAIC/SUBMIT_PUBLIC/submission.jsonl\n')
    (destination/'UPLOAD_README.txt').write_text(instructions,encoding='utf-8')
    return destination


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument('--output_root',type=Path,default=Path(__file__).resolve().parent/'drive_upload')
    parser.add_argument('--include_dir',action='append',default=[])
    parser.add_argument('--external_data',type=Path)
    parser.add_argument('--notebook',default='colab_sample100_v2.ipynb',help='Notebook named in UPLOAD_README for diagnostic packages')
    parser.add_argument('--baseline_run',type=Path,action='append',default=[],
                        help='Completed run to bundle for paired sample100_v2 comparison; repeatable')
    args=parser.parse_args()
    result=build(args.source.resolve(),args.output_root.resolve(),args.include_dir,
                 args.external_data.resolve() if args.external_data else None, args.notebook,
                 [path.resolve() for path in args.baseline_run])
    manifest=json.loads((result/'UPLOAD_MANIFEST.json').read_text(encoding='utf-8'))
    print(json.dumps({'folder':str(result),'files':manifest['files'],
                      'MiB':round(manifest['bytes']/1024**2,3)},ensure_ascii=False,indent=2))
