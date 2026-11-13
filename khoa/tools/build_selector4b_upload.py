"""Package: train Qwen3.5-4B verifier, score only public abstains, merge into a new submission."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = 'colab_selector4b.ipynb'
BASE_RUN = 'public1000_lora_cont102_c0102_20261110_132406_452761'


def md(text):
    return {'cell_type': 'markdown', 'metadata': {}, 'source': text.splitlines(keepends=True)}


def code(text):
    compile(text, 'selector-notebook', 'exec')
    return {'cell_type': 'code', 'metadata': {}, 'execution_count': None, 'outputs': [], 'source': text.splitlines(keepends=True)}


SETUP = r'''from google.colab import drive
drive.mount('/content/drive')
from pathlib import Path
from datetime import datetime
import os, sys, json, subprocess, traceback, shutil
ROOT=Path('/content/drive/MyDrive/ZAIC')  # chỉnh nếu Drive khác
PACKAGE=ROOT/'khoa/selector4b_bundle'
DATA=PACKAGE/'data'
RUN=ROOT/'khoa/results'/('selector4b_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
RUN.mkdir(parents=True,exist_ok=False)
ENV=Path('/content/zaic_selector_env'); PYTHON=ENV/'bin/python'
MODEL=Path('/content/qwen35_4b')
os.environ.update(TOKENIZERS_PARALLELISM='false',OMP_NUM_THREADS='1',PYTHONUNBUFFERED='1',USE_HUB_KERNELS='0',HF_XET_HIGH_PERFORMANCE='1')
for name in ['selector_train.jsonl','calib_items.jsonl','public_abstain_items.jsonl','base_submission.jsonl','questions.jsonl']:
    assert (DATA/name).exists(), DATA/name
manifest=json.loads((DATA/'DATA_MANIFEST.json').read_text())
print('Data:',{k:manifest[k] for k in ('train_records','train_positive','train_negative','calib_items','public_abstain_items','public_candidates')})
gpu=subprocess.check_output(['nvidia-smi','--query-gpu=name,memory.total','--format=csv,noheader,nounits'],text=True).strip()
print('GPU:',gpu,'| Run:',RUN)
assert int(gpu.split(',')[-1])>=22000, 'Cần GPU >=24GB có BF16 (A100/L4/G4); T4 không được'

def logged(command,name):
    with (RUN/(name+'.log')).open('a',encoding='utf-8') as log:
        log.write('$ '+repr([str(x) for x in command])+'\n')
        with subprocess.Popen([str(x) for x in command],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',bufsize=1) as process:
            for line in process.stdout:
                print(line,end='',flush=True); log.write(line); log.flush()
            status=process.wait()
    if status: raise RuntimeError(f'{name} failed ({status}); xem {RUN/(name+".log")}')
'''

ENV_CELL = r'''# Venv riêng (transformers/peft ghim như lúc train 9B), kế thừa torch CUDA của Colab.
logged([sys.executable,'-m','venv','--without-pip','--system-site-packages',ENV],'create_env')
logged([PYTHON,'-m','pip','install','-q','-r',PACKAGE/'requirements-train.txt'],'install_train')
# Revision 4B: ghim theo ZAIC_assets nếu có (cùng checkpoint verifier cũ), nếu không lấy bản mới nhất và ghi lại.
pinned=None
mf=ROOT.parent/'ZAIC_assets/models/manifest.json'
if mf.exists():
    pinned=(json.loads(mf.read_text()).get('verifier') or {}).get('revision')
download=f"""
from huggingface_hub import snapshot_download, HfApi
rev={pinned!r} or HfApi().model_info('Qwen/Qwen3.5-4B').sha
snapshot_download('Qwen/Qwen3.5-4B',revision=rev,local_dir='{MODEL}',max_workers=16)
open('{MODEL}/.zaic_revision','w').write(rev); print('Qwen3.5-4B @',rev)
"""
logged([PYTHON,'-c',download],'download_4b')
'''

TRAIN = r'''from google.colab import runtime
try:
    # 1) Train LoRA verifier (Yes/No) trên ứng viên đã chạy của train+test554, cân bằng lớp.
    logged([PYTHON,PACKAGE/'selector4b.py','train','--data',DATA/'selector_train.jsonl','--model',MODEL,
            '--output',RUN/'verifier','--epochs','2','--lr','1e-4','--rank','16','--grad_accum','16'],'train')
    ADAPTER=RUN/'verifier/adapter_final'
    # 2) Chấm validation (chưa train) để chọn ngưỡng, rồi chấm đúng các câu public đang abstain.
    logged([PYTHON,PACKAGE/'selector4b.py','score','--items',DATA/'calib_items.jsonl','--model',MODEL,
            '--adapter',ADAPTER,'--out',RUN/'calib_scores.jsonl'],'score_calib')
    logged([PYTHON,PACKAGE/'selector4b.py','calibrate','--scores',RUN/'calib_scores.jsonl',
            '--out',RUN/'calibration.json','--target_precision','0.75'],'calibrate')
    logged([PYTHON,PACKAGE/'selector4b.py','score','--items',DATA/'public_abstain_items.jsonl','--model',MODEL,
            '--adapter',ADAPTER,'--out',RUN/'public_scores.jsonl'],'score_public')
    # 3) Ghép: chỉ thay câu abstain khi P(Yes) >= ngưỡng; mọi câu khác giữ nguyên file 0.609.
    logged([PYTHON,PACKAGE/'selector4b.py','merge','--base',DATA/'base_submission.jsonl','--scores',RUN/'public_scores.jsonl',
            '--calibration',RUN/'calibration.json','--questions',DATA/'questions.jsonl','--out_dir',RUN/'merged',
            '--extra_thresholds','0.8','0.9','0.95'],'merge')
    summary=json.loads((RUN/'merged/merge_summary.json').read_text())
    cal=json.loads((RUN/'calibration.json').read_text())
    print('\nNgưỡng hiệu chỉnh:',cal['threshold'],'(',cal['threshold_source'],')')
    for name,info in summary.items():
        print(f"{name}: thả thêm {info['released']} câu | ngưỡng {info['threshold']} | {'HIỆU CHỈNH' if info['calibrated'] else ''}\n   {info['submission']}")
    print('\nNộp file HIỆU CHỈNH trước. Điểm đổi so với 0.609 ×1000 = (đúng − sai) của các câu được thả.')
except BaseException:
    (RUN/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    print(traceback.format_exc(),flush=True)
    raise
finally:
    print('Đã lưu:',RUN,flush=True)
    drive.flush_and_unmount()
    runtime.unassign()
'''


def notebook():
    cells = [
        md('# 4B verifier cho câu abstain → file nộp mới\n'
           'Train LoRA Qwen3.5-4B chấm đúng/sai từng đáp án ứng viên mà 9B đã chạy ra (kiểu LEVER/GenRM). '
           'Chỉ chấm 201 câu public đang abstain trong file 0.609; 799 câu còn lại giữ nguyên. Không chạy lại 9B, '
           'không cần dữ liệu bảng, không đọc gold public. Ngưỡng chọn trên validation (không train trên validation).\n'),
        md('## 1. Mount Drive và kiểm dữ liệu\nGPU: A100 40/80GB hoặc G4. Thời gian ước tính: tải 4B ~5 phút, train ~30–50 phút, chấm ~10 phút.\n'),
        code(SETUP),
        md('## 2. Môi trường và tải Qwen3.5-4B\n'),
        code(ENV_CELL),
        md('## 3. Train, hiệu chỉnh, chấm public, ghép file nộp, tự trả GPU\n'
           'Kết quả: `khoa/results/selector4b_<thời gian>/merged/submission_selector_t*/submission.jsonl`.\n'),
        code(TRAIN),
    ]
    return {'cells': cells, 'metadata': {'accelerator': 'GPU', 'colab': {'provenance': []},
            'kernelspec': {'display_name': 'Python 3', 'name': 'python3'}, 'language_info': {'name': 'python'}},
            'nbformat': 4, 'nbformat_minor': 5}


def build(output, data_dir):
    dest = output/'khoa'/'selector4b_bundle'
    if dest.exists():
        raise FileExistsError(dest)
    (dest/'data').mkdir(parents=True)
    nb = notebook()
    (ROOT/NOTEBOOK).write_text(json.dumps(nb, ensure_ascii=False, indent=1)+'\n', encoding='utf-8')
    for name in ('selector4b.py', 'prepare_submission.py', 'evaluate.py', 'requirements-train.txt', NOTEBOOK):
        shutil.copy2(ROOT/name, dest/name)
    # evaluate.py (used by prepare_submission in merge) imports datamate.cleaning
    shutil.copytree(ROOT/'datamate', dest/'datamate', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for name in ('selector_train.jsonl', 'calib_items.jsonl', 'public_abstain_items.jsonl', 'DATA_MANIFEST.json'):
        shutil.copy2(data_dir/name, dest/'data'/name)
    shutil.copy2(ROOT/'results'/BASE_RUN/'submission.jsonl', dest/'data'/'base_submission.jsonl')
    shutil.copy2(ROOT.parent/'data_raw/public_test/questions.jsonl', dest/'data'/'questions.jsonl')
    (dest/'UPLOAD_README.txt').write_text(
        'Copy folder selector4b_bundle vào MyDrive/ZAIC/khoa/. Mở selector4b_bundle/colab_selector4b.ipynb, '
        'chọn A100/G4, Run all.\nBase submission = '+BASE_RUN+' (PA 0.609).\n', encoding='utf-8')
    files = {p.relative_to(dest).as_posix(): {'bytes': p.stat().st_size, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
             for p in dest.rglob('*') if p.is_file()}
    (dest/'UPLOAD_MANIFEST.json').write_text(json.dumps({'files': files}, indent=2), encoding='utf-8')
    print(json.dumps({'folder': str(dest), 'files': len(files),
                      'MiB': round(sum(f['bytes'] for f in files.values())/1048576, 2)}))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--output_root', type=Path, default=ROOT/'drive_upload_selector4b_v1')
    p.add_argument('--data_dir', type=Path, default=ROOT.parent/'training/selector4b_v1')
    a = p.parse_args()
    build(a.output_root, a.data_dir)
