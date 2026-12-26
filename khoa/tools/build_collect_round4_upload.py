"""Colab package: collect c0021 programs on the 1,264 provided-train questions without SFT records."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

from build_collect1319_upload import build as build_base
from build_collect_test554_upload import rewrite_notebook
from build_pilot760_g4_upload import code_cell, markdown_cell

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
COLLECTOR_RUN, COLLECTOR_SUBDIR = 'lora_v2_a100_20261112_144332_752036', 'checkpoint-0021'

# A collection chunk whose only problems are a few per-question Python exceptions (the question is
# written as abstain and simply yields no SFT record) is accepted explicitly, then the run resumes.
# Model-server/infrastructure or business-init errors still stop the collection.
RETRY = r'''    def accept_question_errors():
        accepted=[]
        for path in sorted((RUN/'chunks').glob('*/run_status.json')):
            s=json.loads(path.read_text(encoding='utf-8'))
            if s['status']!='completed_with_errors':continue
            errors=[r for r in (json.loads(p.read_text(encoding='utf-8')) for p in (path.parent/'logs').glob('*.json')) if r.get('error')]
            bad=[r for r in errors if r.get('infrastructure_error') or r.get('error_stage') in ('business_init','deadline')]
            if bad or len(errors)!=s['question_errors'] or len(errors)>5 or s['business_init_errors']:
                raise RuntimeError(f'{path.parent.name}: lỗi không chấp nhận được: {s}')
            for r in errors:
                print('CHẤP NHẬN LỖI CÂU',path.parent.name,r['id'],r['error'],'\n',r.get('traceback','')[-1500:],flush=True)
            s.update(original_status=s['status'],status='completed',
                     accepted_question_errors=[{'id':r['id'],'error':r['error'],'traceback':r.get('traceback')} for r in errors])
            path.write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding='utf-8')
            accepted.append(path.parent.name)
        return accepted
    accept_question_errors()
    for attempt in range(1,30):
        try:
            logged(command,'collection');break
        except RuntimeError:
            if not accept_question_errors():raise
            print('Tiếp tục collection sau khi chấp nhận lỗi câu (lần',attempt,')',flush=True)
'''

CPU = r'''from google.colab import drive
drive.mount('/content/drive')
from pathlib import Path
import os,sys,json,subprocess
ROOT=Path('/content/drive/MyDrive/ZAIC');os.chdir(ROOT)
COLLECTION=ROOT/'khoa/collect_round4'
RUN_NAME='REPLACE_WITH_COMPLETED_ROUND4_RUN'   # vd collect_round4_g4_coder_2026...
RUN=ROOT/'khoa/results'/RUN_NAME
POSTPROCESS_NAME='postprocess_v1'
RESUME_POSTPROCESS=False
OUT=RUN/POSTPROCESS_NAME
assert RUN.is_dir(),RUN
assert RESUME_POSTPROCESS or not OUT.exists(),f'{OUT} đã tồn tại; bật RESUME_POSTPROCESS hoặc đổi tên'
SOURCE=ROOT/'data_raw/train/data'
if not SOURCE.is_dir():SOURCE=ROOT/'data_raw/train/train/data'
assert SOURCE.is_dir(),SOURCE
ENV=Path('/content/zaic_collect_cpu_env');PYTHON=ENV/'bin/python'
def logged(cmd):
    print('RUN:',[str(x) for x in cmd],flush=True)
    subprocess.run([str(x) for x in cmd],check=True)
logged([sys.executable,'-m','venv','--without-pip','--system-site-packages',ENV])
logged([PYTHON,'-m','pip','install','-r','khoa/requirements.txt'])
os.environ.update(DATAMATE_CACHE='/content/datamate_collect_cpu',OMP_NUM_THREADS='1',PYTHONUNBUFFERED='1')
command=[PYTHON,'khoa/tools/collect1319_postprocess.py','--run',RUN,'--collection',COLLECTION,
         '--data_dir',SOURCE,'--out',OUT,'--workers','2']
if RESUME_POSTPROCESS:command.append('--resume')
logged(command)
m=json.loads((OUT/'manifest.json').read_text(encoding='utf-8'))
print(json.dumps({k:v for k,v in m.items() if not isinstance(v,(list,dict)) or k in ('intent','counts','records')},ensure_ascii=False,indent=1)[:3000])
print('XONG. Tải nguyên thư mục này về máy (khoa/results/):',RUN)
'''


def build(out):
    build_base(out)
    dest = out / 'khoa'
    shutil.rmtree(dest / 'collect1319')
    shutil.copytree(REPO / 'training/collect_round4_v1', dest / 'collect_round4')
    shutil.copy2(ROOT / 'requirements-train.txt', dest / 'collect_round4/requirements-train.txt')
    (dest / 'colab_process_collect1319.ipynb').unlink()
    gpu = dest / 'colab_collect1319.ipynb'
    gpu_new = dest / 'colab_collect_round4.ipynb'
    gpu.rename(gpu_new)
    marker = {
        "COLLECTION=ROOT/'khoa/collect1319'": "COLLECTION=ROOT/'khoa/collect_round4'",
        "TRAIN_RUN_NAME='lora_a100_20261108_023203_335385' # adapter v1":
            f"TRAIN_RUN_NAME='{COLLECTOR_RUN}' # c0021\nADAPTER_SUBDIR='{COLLECTOR_SUBDIR}'",
        "assert (TRAIN_RUN/'adapter_final/adapter_config.json').exists(),'Thiếu adapter v1 trên Drive'":
            "assert (TRAIN_RUN/ADAPTER_SUBDIR/'adapter_config.json').exists(),'Thiếu adapter c0021 trên Drive'",
        "'--training_run',TRAIN_RUN,": "'--training_run',TRAIN_RUN,'--adapter_subdir',ADAPTER_SUBDIR,",
        "('collect1319_'+PROFILE+": "('collect_round4_'+PROFILE+",
        "datamate_data/collect1319": "datamate_data/collect_round4",
        "    logged(command,'collection')\n": RETRY,
        '# Thu dữ liệu train 1.319 câu': '# Thu dữ liệu vòng 4: 1.264 câu train chưa có SFT',
        'Adapter v1, 1.319 lượt intent và 1.019 câu mới sinh ba slot code; 300 log code cũ được giữ để ghép sau.':
            'Collector c0021; 631 validation + 569 extended-fast direct + 64 residual chưa giải. Gold chỉ đọc ở bước CPU.',
    }
    text = gpu_new.read_text(encoding='utf-8')
    for old in marker:
        if json.dumps(old, ensure_ascii=False)[1:-1] not in text:
            raise ValueError('Notebook marker not found: ' + old)
    rewrite_notebook(gpu_new, list(marker.items()))
    nb = {'cells': [markdown_cell('# Xử lý dữ liệu vòng 4 trên CPU\nChạy sau khi `collection_status.json` = completed. '
                                  'Gold-match, replay sandbox; không tạo bundle train (Claude ghép dữ liệu trên máy).\n'),
                    code_cell(CPU)],
          'metadata': {'kernelspec': {'display_name': 'Python 3', 'language': 'python', 'name': 'python3'}},
          'nbformat': 4, 'nbformat_minor': 5}
    (dest / 'colab_process_collect_round4.ipynb').write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding='utf-8')
    for old in ('COLLECT1319_GUIDE.md', 'colab_lora_v2_full631_a10040.ipynb'):
        (dest / old).unlink()
    shutil.rmtree(dest / 'lora_eval')
    (dest / 'COLLECT_ROUND4_GUIDE.md').write_text(
        '# Thu dữ liệu vòng 4\n\n'
        '1. Upload thư mục `khoa/` này vào `MyDrive/ZAIC/` (gộp vào `khoa/` có sẵn).\n'
        '2. Mở `khoa/colab_collect_round4.ipynb` trên **G4** (≈5–6 giờ; A100 40GB ≈13 giờ), Run all.\n'
        '   Nếu phiên bị ngắt hoặc in `partial`: điền `RESUME_RUN_NAME` bằng tên run đã in rồi Run all lại.\n'
        '3. Khi `STATUS: completed`: mở `khoa/colab_process_collect_round4.ipynb` (CPU), điền `RUN_NAME`, Run all.\n'
        '4. Tải nguyên thư mục run `khoa/results/collect_round4_*` về `khoa/results/` trên máy.\n',
        encoding='utf-8')
    old_manifest = dest / 'COLLECT1319_UPLOAD_MANIFEST.json'
    old_manifest.unlink()
    files = sorted(f for f in dest.rglob('*') if f.is_file())
    manifest = {'version': 'collect-round4-upload-v1', 'collector': {'run': COLLECTOR_RUN, 'adapter_subdir': COLLECTOR_SUBDIR},
                'files': {f.relative_to(dest).as_posix(): {'bytes': f.stat().st_size,
                          'sha256': hashlib.sha256(f.read_bytes()).hexdigest()} for f in files}}
    manifest['total_bytes'] = sum(x['bytes'] for x in manifest['files'].values())
    (dest / 'COLLECT_ROUND4_UPLOAD_MANIFEST.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(f'Package ready: {dest}; {len(files)} files, {manifest["total_bytes"] / 1048576:.2f} MiB', flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--out', type=Path, default=ROOT / 'drive_upload_collect_round4_v1')
    build(p.parse_args().out)
