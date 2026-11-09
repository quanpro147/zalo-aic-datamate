"""Build a compact code-only upload: public1000, dedicated G4, one 9B server."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[1]


def build(output):
    dest=output/'khoa'
    if dest.exists():raise FileExistsError(dest)
    nb=json.loads((ROOT/'colab_g4.ipynb').read_text(encoding='utf-8'))
    for cell in nb['cells']:
        text=''.join(cell['source'])
        text=text.replace("PROFILE_NAME='g4'", "PROFILE_NAME='g4_coder'")
        text=text.replace("WORKERS=PROFILE['workers']  # 12", "WORKERS=PROFILE['workers']  # 8")
        text=text.replace("'public1000_g4_'", "'public1000_g4_9b_'")
        text=text.replace("MODEL_DIRS=[SETUP['models']['coder'],SETUP['models']['verifier']]", "MODEL_DIRS=[SETUP['models']['coder']]\nassert set(SETUP['models'])=={'coder'}, SETUP['models']")
        if cell['cell_type']=='code' and "'restore_assets'" in text:
            text=text.replace("'--state_file',str(SETUP_STATE)]", "'--state_file',str(SETUP_STATE),'--coder_only','--profile',PROFILE_NAME]")
        if cell['cell_type']=='code' and "'stage_public_data'" in text:
            text='''needed={json.loads(line)['business_id'] for line in (PUBLIC_SPLIT/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines() if line.strip()}
candidates=[PUBLIC_SPLIT/'data',PUBLIC_SPLIT/'public_test/data',ROOT/'khoa/public_test_data']
SOURCE_DATA=next((path for path in candidates if all((path/business).is_dir() for business in needed)),None)
assert SOURCE_DATA is not None, 'Thiếu public tables trên Drive: cần data_raw/public_test/data/dev_...'
stage="import json,shutil,sys\\nfrom pathlib import Path\\nsrc,dst=map(Path,sys.argv[1:3])\\nbusinesses=json.loads(sys.argv[3])\\nfor index,business in enumerate(businesses,1):\\n shutil.copytree(src/business,dst/business,dirs_exist_ok=True)\\n print(f'[{index}/{len(businesses)}] Staged {business}',flush=True)"
run_logged([PROJECT_PYTHON,'-c',stage,str(SOURCE_DATA),str(DATA_DIR),json.dumps(sorted(needed))],'stage_public_data')
run_logged([PROJECT_PYTHON,'khoa/precache.py','--data_dir',str(DATA_DIR),'--workers',str(WORKERS),
            '--only',*sorted(needed),'--report','--execution_check'],'precache_public')
'''
        if cell['cell_type']=='code' and "'public_workflow'" in text:
            start=text.index('except BaseException as exc:')
            cleanup=text[start:].replace('giải phóng A100','giải phóng G4')
            text='''# Full pipeline: direct contracts -> intent -> K=3 code vote; no 4B anywhere.
TOTAL_BUDGET=21600  # inference ceiling, excludes restore/startup/smoke; resume if runtime disconnects
TIME_BUDGET=360
from google.colab import runtime
workflow_error=None
try:
    run_logged([PROJECT_PYTHON,'khoa/colab_public_workflow.py','--split_dir',str(PUBLIC_SPLIT),
                '--data_dir',str(DATA_DIR),'--run_dir',str(RUN_DIR),'--coder_model',MODEL_DIRS[0],
                '--profile',PROFILE_NAME,'--workers',str(WORKERS),'--expected_questions','1000',
                '--total_budget',str(TOTAL_BUDGET),'--time_budget',str(TIME_BUDGET),'--max_retries','2',
                '--code_vote','--code_vote_k','3','--code_vote_min','2','--code_vote_zero_min','3',
                '--code_vote_strategy','chase','--code_vote_min_families','2','--no_verifier'],'public_workflow')
    manifest=json.loads((RUN_DIR/'submission_manifest.json').read_text())
    assert manifest['questions']==manifest['predictions']==1000 and manifest['missing']==manifest['extra']==0
    run_logged([PROJECT_PYTHON,'khoa/tools/summarize_public_run.py','--run_dir',str(RUN_DIR),
                '--expected','1000','--require_coder_only'],'summarize_public')
    print('FILE NỘP 1000 CÂU:',RUN_DIR/'submission.jsonl')
    print('SHA256:',manifest['submission_sha256'])
    print('Phân bố output:',manifest['types'])
    print('Kết quả public chưa có nhãn; nộp file trên để lấy điểm chính thức.')
'''+cleanup
        if cell['cell_type']=='code' and 'GPU_MIB=int(' in text:
            text+='''# Use a fresh runtime so a previous 4B process cannot occupy memory.
import socket
for port in (8000,8001):
    with socket.socket() as probe:
        assert probe.connect_ex(('127.0.0.1',port))!=0, f'Port {port} đang chạy server cũ. Disconnect/delete runtime rồi kết nối G4 mới.'
print('9B-only profile:',PROFILE)
'''
        cell['source']=text.splitlines(keepends=True)
        if cell['cell_type']=='code':
            cell['outputs']=[];cell['execution_count']=None
            compile(text,'public9b-notebook','exec')
        else:
            text=text.replace('tải hai checkpoint','tải duy nhất checkpoint 9B').replace('khởi động server','khởi động duy nhất server 9B')
            cell['source']=text.splitlines(keepends=True)
    nb['cells'][0]['source']=['# Public1000 — G4, chỉ 9B, fast + K3 code vote\n',
        'Không tải/khởi động/gọi 4B. BF16, context32K, KV64 GiB, prefill8192, 8 worker, tối đa 2 repair/slot. Profile dành riêng G4 96GB; chưa đại diện footprint máy chấm 32GB.\n']
    target=ROOT/'colab_public1000_g4_9b.ipynb'
    target.write_text(json.dumps(nb,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    dest.mkdir(parents=True)
    names=('run.py','start_servers.py','stop_servers.py','warmup_servers.py','monitor_vram.py',
        'runtime_profiles.py','colab_public_workflow.py','setup_colab.py','precache.py','prepare_submission.py',
        'evaluate.py','export_debug.py','requirements.txt','requirements-gpu.txt','colab_public1000_g4_9b.ipynb')
    for index,name in enumerate(names,1):
        shutil.copy2(ROOT/name,dest/name)
        print(f'[{index}/{len(names)}] Package {name}',flush=True)
    shutil.copytree(ROOT/'datamate',dest/'datamate',ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo'))
    (dest/'tools').mkdir();shutil.copy2(ROOT/'tools/summarize_public_run.py',dest/'tools/summarize_public_run.py')
    # Only small public split metadata; business tables and models stay on Drive.
    public=dest/'public1000_split';public.mkdir()
    for name in ('questions.jsonl','calendar.csv','rulebook.md'):
        shutil.copy2(ROOT.parent/'data_raw/public_test'/name,public/name)
    # Prefer packaged split metadata, while reusing the existing public data tree.
    nb=json.loads((dest/'colab_public1000_g4_9b.ipynb').read_text(encoding='utf-8'))
    for cell in nb['cells']:
        text=''.join(cell['source'])
        text=text.replace("PUBLIC_SPLIT=ROOT/'data_raw/public_test'", "PUBLIC_SPLIT=ROOT/'khoa/public1000_split'")
        text=text.replace("candidates=[PUBLIC_SPLIT/'data',", "candidates=[ROOT/'data_raw/public_test/data',ROOT/'data_raw/public_test/public_test/data',PUBLIC_SPLIT/'data',")
        cell['source']=text.splitlines(keepends=True)
        if cell['cell_type']=='code':compile(text,'public9b-packaged-notebook','exec')
    (dest/'colab_public1000_g4_9b.ipynb').write_text(json.dumps(nb,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    (dest/'UPLOAD_README.txt').write_text(
        'Merge into MyDrive/ZAIC/khoa; keep data_raw/public_test/data and ZAIC_assets.\n'
        'Open colab_public1000_g4_9b.ipynb on a fresh G4 runtime, RESUME_RUN_NAME empty, Run all.\n'
        'Only 9B is restored/launched/called. Full fast+intent+code pipeline, no gold.\n'
        'Submit khoa/results/public1000_g4_9b_<timestamp>/submission.jsonl.\n',encoding='utf-8')
    files={p.relative_to(dest).as_posix():{'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in dest.rglob('*') if p.is_file()}
    manifest={'files':len(files),'bytes':sum(info['bytes'] for info in files.values()),'sha256':files}
    (dest/'UPLOAD_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(json.dumps({'folder':str(dest),'files':len(files),'MiB':round(manifest['bytes']/1048576,3)},ensure_ascii=False))
    return dest


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output_root',type=Path,default=ROOT/'drive_upload_g4_public1000_9b')
    build(parser.parse_args().output_root)
