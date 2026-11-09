"""Build a compact Colab G4 folder for validation460 + train300 in one session."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def copy_split(source: Path, destination: Path, files=("questions.jsonl", "answers.jsonl", "rulebook.md", "calendar.csv")) -> None:
    destination.mkdir(parents=True)
    for name in files:
        shutil.copy2(source / name, destination / name)


def code_cell(source: str) -> dict:
    compile(source, "pilot760-notebook", "exec")
    return {
        "cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [],
        "source": source.splitlines(keepends=True),
    }


def markdown_cell(source: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": source.splitlines(keepends=True)}


def notebook() -> dict:
    cells = [
        markdown_cell(
            "# Pilot760 — G4 9B-only, validation460 + train300\n"
            "Một lần restore/start/warmup 9B. Validation chạy full flow; train chạy code_only để thu "
            "3 family candidate, tối đa 2 repair/slot. Không tải/gọi 4B, không tạo ZIP debug.\n"
        ),
        markdown_cell(
            "## 1. Mount Drive và cấu hình\n"
            "Copy/merge folder upload vào `MyDrive/ZAIC/khoa`. Giữ `ZAIC_assets` và "
            "`MyDrive/ZAIC/data_raw/train/data`. Khi resume, điền đúng tên run cũ.\n"
        ),
        code_cell(r'''from google.colab import drive
drive.mount('/content/drive')
from pathlib import Path
import os,sys,json,subprocess,traceback,socket
from datetime import datetime
ROOT=Path('/content/drive/MyDrive/ZAIC')  # chỉnh nếu Drive khác
PILOT_ROOT=ROOT/'khoa/pilot760'
VALIDATION_SPLIT=PILOT_ROOT/'validation_residual'
TRAIN_SPLIT=PILOT_ROOT/'train_pool'
VALIDATION_FULL=PILOT_ROOT/'validation_full'
VALIDATION_DIRECT=PILOT_ROOT/'validation_direct_predictions.jsonl'
for split,count in ((VALIDATION_SPLIT,460),(TRAIN_SPLIT,300)):
    for name in ('questions.jsonl','answers.jsonl','rulebook.md','calendar.csv'):
        assert (split/name).exists(), split/name
    actual=sum(bool(line.strip()) for line in (split/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines())
    assert actual==count,(split,actual,count)
assert (ROOT/'khoa/colab_pilot_workflow.py').exists()
os.chdir(ROOT)
os.environ.update(DATAMATE_CACHE='/content/datamate_cache',PYTHONUNBUFFERED='1',TOKENIZERS_PARALLELISM='false',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
sys.path.insert(0,str(ROOT/'khoa'))
from runtime_profiles import PROFILES
GPU_MIB=int(subprocess.check_output(['nvidia-smi','--query-gpu=memory.total','--format=csv,noheader,nounits'],text=True).splitlines()[0])
GPU_NAME=subprocess.check_output(['nvidia-smi','--query-gpu=name','--format=csv,noheader'],text=True).splitlines()[0].strip()
assert GPU_MIB>=90000,f'Cần G4 96GB, đang có {GPU_NAME} {GPU_MIB} MiB'
PROFILE_NAME='g4_coder';PROFILE=PROFILES[PROFILE_NAME].copy();WORKERS=PROFILE['workers']
DATA_DIR=Path('/content/datamate_data/pilot760')
ASSETS_DIR=ROOT.parent/'ZAIC_assets'
RESUME_RUN_NAME=''  # ví dụ pilot760_g4_9b_20261107_120000_000000
RUNS_ROOT=ROOT/'khoa/results'
RUN_DIR=RUNS_ROOT/RESUME_RUN_NAME if RESUME_RUN_NAME else RUNS_ROOT/('pilot760_g4_9b_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
if RESUME_RUN_NAME: assert RUN_DIR.is_dir(),RUN_DIR
else: RUN_DIR.mkdir(parents=True,exist_ok=False)
SETUP_STATE=RUN_DIR/'setup_state.json';PROJECT_PYTHON=None;MODEL_DIRS=[]
os.environ['DATAMATE_SQL_THREADS']=str(max(1,min(4,(os.cpu_count() or 2)//WORKERS)))
for port in (8000,8001):
    with socket.socket() as probe:
        assert probe.connect_ex(('127.0.0.1',port))!=0,f'Port {port} đang bận; dùng runtime G4 mới'
print('Run:',RUN_DIR)
print('GPU:',GPU_NAME,GPU_MIB,'MiB | profile:',PROFILE_NAME,'| workers:',WORKERS,'| CPU:',os.cpu_count())
print('Validation: 460 full-flow | Train: 300 code-only | 9B only')
'''),
        code_cell(r'''def project_env():
    env=os.environ.copy()
    if PROJECT_PYTHON:
        env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None);env['PYTHONNOUSERSITE']='1'
    return env

def run_logged(command,name):
    path=RUN_DIR/(name+'.log')
    with path.open('a',encoding='utf-8') as log:
        log.write('$ '+repr(command)+'\n');log.flush()
        with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',bufsize=1,env=project_env()) as process:
            for line in process.stdout:
                print(line,end='');log.write(line);log.flush()
            code=process.wait()
    (RUN_DIR/(name+'.status.json')).write_text(json.dumps({'command':command,'returncode':code},indent=2))
    if code: raise RuntimeError(f'{name} thất bại, mã {code}; xem {path}')

run_logged(['nvidia-smi'],'gpu')
'''),
        markdown_cell("## 2. Khôi phục venv và duy nhất checkpoint 9B\n"),
        code_cell(r'''run_logged([sys.executable,'khoa/setup_colab.py','restore','--assets_dir',str(ASSETS_DIR),'--state_file',str(SETUP_STATE),'--coder_only','--profile',PROFILE_NAME],'restore_assets')
SETUP=json.loads(SETUP_STATE.read_text());PROJECT_PYTHON=SETUP['python']
MODEL_DIRS=[SETUP['models']['coder']];assert set(SETUP['models'])=={'coder'},SETUP['models']
os.environ.update(SETUP['environment_variables'])
config={'profile':PROFILE,'workers':WORKERS,'validation':460,'train':300,'project_python':PROJECT_PYTHON,'model_dirs':MODEL_DIRS,'revisions':SETUP['model_revisions'],'resume':bool(RESUME_RUN_NAME)}
(RUN_DIR/'notebook_config.json').write_text(json.dumps(config,ensure_ascii=False,indent=2))
check=r"""
import torch,json,vllm
cap=torch.cuda.get_device_capability(0);arch=torch.cuda.get_arch_list()
x=torch.randn(2048,2048,device='cuda',dtype=torch.bfloat16);y=(x@x).float().abs().mean().item()
print(json.dumps({'torch':torch.__version__,'cuda':torch.version.cuda,'capability':cap,'arch_list':arch,'bf16_ok':y>0,'vllm':vllm.__version__}))
assert y>0
"""
run_logged([PROJECT_PYTHON,'-c',check],'blackwell_preflight')
'''),
        markdown_cell(
            "## 3. Stage 24 doanh nghiệp lên SSD và precache một lần\n"
            "Copy song song tối đa 4 business để giảm thời gian Drive I/O; cùng runtime sẽ bỏ qua tree đã đủ.\n"
        ),
        code_cell(r'''questions=[]
for split in (VALIDATION_SPLIT,TRAIN_SPLIT):
    questions += [json.loads(line) for line in (split/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines() if line.strip()]
needed=sorted({row['business_id'] for row in questions});assert len(needed)==24,len(needed)
candidates=[ROOT/'data_raw/train/data',ROOT/'data_raw/train/train/data',ROOT/'khoa/sample100_v2_data']
SOURCE_DATA=next((path for path in candidates if all((path/business).is_dir() for business in needed)),None)
assert SOURCE_DATA is not None,'Thiếu bảng train trên Drive tại data_raw/train/data'
run_logged([PROJECT_PYTHON,'khoa/tools/stage_business_data.py','--source',str(SOURCE_DATA),'--destination',str(DATA_DIR),'--businesses_json',json.dumps(needed),'--workers','4'],'stage_business_data')
run_logged([PROJECT_PYTHON,'khoa/precache.py','--data_dir',str(DATA_DIR),'--workers',str(WORKERS),'--only',*needed,'--report','--execution_check'],'precache_pilot760')
'''),
        markdown_cell(
            "## 4. Chạy hai pha dưới một server 9B\n"
            "Validation chạy trước bằng full flow. Train chạy sau với code_only. Trần 7 giờ chỉ là guard; "
            "phiên kết thúc ngay khi hoàn tất. Không chạy smoke inference trùng lặp.\n"
        ),
        code_cell(r'''TOTAL_BUDGET=25200  # 7h inference ceiling; actual compute stops as soon as both phases finish
TIME_BUDGET=360
from google.colab import runtime
workflow_error=None
try:
    run_logged([PROJECT_PYTHON,'khoa/colab_pilot_workflow.py','--validation_split',str(VALIDATION_SPLIT),'--train_split',str(TRAIN_SPLIT),'--data_dir',str(DATA_DIR),'--run_dir',str(RUN_DIR),'--coder_model',MODEL_DIRS[0],'--profile',PROFILE_NAME,'--workers',str(WORKERS),'--validation_questions','460','--train_questions','300','--total_budget',str(TOTAL_BUDGET),'--time_budget',str(TIME_BUDGET),'--max_retries','2','--code_vote_repair_cap','90'],'pilot_workflow')
    run_logged([PROJECT_PYTHON,'khoa/tools/analyze_pilot_run.py','--run_dir',str(RUN_DIR),'--validation_residual',str(VALIDATION_SPLIT),'--train_pool',str(TRAIN_SPLIT),'--validation_full',str(VALIDATION_FULL),'--validation_direct',str(VALIDATION_DIRECT)],'analyze_pilot760')
    report=json.loads((RUN_DIR/'analysis/pilot760_analysis.json').read_text())
    print('VALIDATION RESIDUAL:',report['validation_residual']['metrics']['metrics']['all'])
    print('VALIDATION FULL 631:',report['validation_full631']['metrics']['all'])
    print('TRAIN POOL 300:',report['train_pool300']['metrics']['metrics']['all'])
    print('TRAIN CODE ORACLE:',report['train_pool300']['code_oracle'])
    print('Kết quả:',RUN_DIR/'analysis/pilot760_analysis.json')
except BaseException as exc:
    workflow_error=exc
    (RUN_DIR/'notebook_failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    print('WORKFLOW THẤT BẠI; resume bằng RESUME_RUN_NAME =',RUN_DIR.name,flush=True)
    print(traceback.format_exc(),flush=True)
finally:
    try:
        if PROJECT_PYTHON and SETUP_STATE.exists():
            run_logged([PROJECT_PYTHON,'khoa/setup_colab.py','save-compiled','--state_file',str(SETUP_STATE)],'save_compiled')
    except BaseException:
        (RUN_DIR/'save_compiled_failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    print('Đã lưu run/log/analysis:',RUN_DIR,flush=True)
    print('Flush Drive và trả G4...',flush=True)
    drive.flush_and_unmount()
    runtime.unassign()
'''),
    ]
    return {
        "cells": cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3"},
            "accelerator": "GPU",
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


def build(output_root: Path) -> Path:
    destination = output_root.resolve() / "khoa"
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite: {destination}")
    destination.mkdir(parents=True)
    runtime_files = (
        "run.py", "start_servers.py", "stop_servers.py", "warmup_servers.py", "monitor_vram.py",
        "runtime_profiles.py", "colab_pilot_workflow.py", "setup_colab.py", "precache.py",
        "prepare_submission.py", "evaluate.py", "requirements.txt", "requirements-gpu.txt",
    )
    for index, name in enumerate(runtime_files, 1):
        shutil.copy2(ROOT / name, destination / name)
        print(f"[{index}/{len(runtime_files)}] package {name}", flush=True)
    shutil.copytree(
        ROOT / "datamate", destination / "datamate",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )
    tools = destination / "tools"
    tools.mkdir()
    for name in ("stage_business_data.py", "analyze_pilot_run.py"):
        shutil.copy2(ROOT / "tools" / name, tools / name)

    pilot = destination / "pilot760"
    validation_residual = REPO / "training" / "extended_fast_v1" / "validation" / "residual"
    train_pool = REPO / "training" / "train_pilot_pool_v1"
    validation_full = REPO / "training" / "splits_v1" / "validation"
    copy_split(validation_residual, pilot / "validation_residual")
    copy_split(train_pool, pilot / "train_pool")
    copy_split(validation_full, pilot / "validation_full", files=("questions.jsonl", "answers.jsonl"))
    shutil.copy2(
        REPO / "training" / "extended_fast_v1" / "validation" / "extended_fast_predictions.jsonl",
        pilot / "validation_direct_predictions.jsonl",
    )
    counts = {
        "validation_residual": len(read_jsonl(pilot / "validation_residual" / "questions.jsonl")),
        "train_pool": len(read_jsonl(pilot / "train_pool" / "questions.jsonl")),
        "validation_full": len(read_jsonl(pilot / "validation_full" / "questions.jsonl")),
        "validation_direct": len(read_jsonl(pilot / "validation_direct_predictions.jsonl")),
    }
    if counts != {"validation_residual": 460, "train_pool": 300, "validation_full": 631, "validation_direct": 171}:
        raise ValueError(f"Unexpected packaged counts: {counts}")
    validation_ids = {row["id"] for row in read_jsonl(pilot / "validation_residual" / "questions.jsonl")}
    train_ids = {row["id"] for row in read_jsonl(pilot / "train_pool" / "questions.jsonl")}
    if validation_ids & train_ids:
        raise ValueError("Validation/train IDs overlap")

    notebook_path = destination / "colab_pilot760_g4_9b.ipynb"
    notebook_path.write_text(json.dumps(notebook(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (destination / "UPLOAD_README.txt").write_text(
        "Merge this khoa folder into MyDrive/ZAIC/khoa; no ZIP.\n"
        "Keep MyDrive/ZAIC_assets and MyDrive/ZAIC/data_raw/train/data.\n"
        "Open colab_pilot760_g4_9b.ipynb on a fresh G4 96GB runtime; leave RESUME_RUN_NAME empty; Run all.\n"
        "One 9B server: validation460 full flow first, train300 code_only second; no 4B.\n"
        "If interrupted, set RESUME_RUN_NAME to the printed run folder and Run all again.\n",
        encoding="utf-8",
    )
    bundle_manifest = {
        "version": "pilot760-g4-upload-v1",
        "counts": counts,
        "requires_existing": ["MyDrive/ZAIC_assets", "MyDrive/ZAIC/data_raw/train/data"],
        "does_not_include": ["model weights", "business tables", "ZIP archives"],
        "files": {},
    }
    for path in sorted(destination.rglob("*")):
        if path.is_file() and path.name != "UPLOAD_MANIFEST.json":
            bundle_manifest["files"][path.relative_to(destination).as_posix()] = {
                "bytes": path.stat().st_size, "sha256": sha256(path),
            }
    bundle_manifest["file_count"] = len(bundle_manifest["files"])
    bundle_manifest["total_bytes"] = sum(row["bytes"] for row in bundle_manifest["files"].values())
    (destination / "UPLOAD_MANIFEST.json").write_text(
        json.dumps(bundle_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "folder": str(destination), "files": bundle_manifest["file_count"],
        "MiB": round(bundle_manifest["total_bytes"] / 1048576, 3), "counts": counts,
    }, ensure_ascii=False, indent=2))
    return destination


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output_root", type=Path, default=ROOT / "drive_upload_g4_pilot760_v1")
    args = parser.parse_args()
    build(args.output_root)


if __name__ == "__main__":
    main()
