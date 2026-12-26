"""Build a compact public1000 upload that merges a trained LoRA adapter into 9B and runs the full agent.

Same agent policy as the PA0.560 base run (public1000_g4_9b_20261107) and as the validation631
LoRA eval: fast contracts -> intent -> K=3 chase code vote, 2 repairs/slot, no 4B, no gold.
A100 uses the coder-only server settings of colab_lora_eval_workflow.evaluation_settings; G4 uses g4_coder.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[1]
NOTEBOOK='colab_public1000_lora.ipynb'


def md(text):
    return {'cell_type':'markdown','metadata':{},'source':text.splitlines(keepends=True)}


def code(text):
    compile(text,'public-lora-notebook','exec')
    return {'cell_type':'code','metadata':{},'execution_count':None,'outputs':[],'source':text.splitlines(keepends=True)}


SETUP=r'''from google.colab import drive
drive.mount('/content/drive')
from pathlib import Path
import os, sys, json, subprocess, traceback, socket
from datetime import datetime
ROOT=Path('/content/drive/MyDrive/ZAIC')  # chỉnh nếu thư mục Drive khác
# Adapter cần chạy. Continuation 102-step: checkpoint-0102 (cùng trọng số với adapter_final).
# Muốn chạy adapter 250-step: TRAIN_RUN_NAME='lora_v2_a100_20261109_111710_122053', ADAPTER_SUBDIR='checkpoint-0250'.
TRAIN_RUN_NAME='__TRAIN_RUN__'
ADAPTER_SUBDIR='__ADAPTER_SUBDIR__'
# 4B verifier chấm lại các câu abstain sau khi 9B chạy xong ('' = tắt). Dùng adapter verifier đã train sẵn.
SELECTOR_RUN_NAME='__SELECTOR_RUN__'
SELECTOR_THRESHOLD=__SELECTOR_THRESHOLD__
SELECTOR_4B_REVISION='851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a'  # đúng revision lúc train verifier
if SELECTOR_RUN_NAME:
    VERIFIER=ROOT/'khoa/results'/SELECTOR_RUN_NAME/'verifier/adapter_final'
    assert (VERIFIER/'adapter_config.json').exists(), f'Thiếu verifier 4B: {VERIFIER}'
RESUME_RUN_NAME=''  # bị ngắt: điền tên thư mục public1000_lora_... rồi Run all trên runtime mới
TRAIN_RUN=ROOT/'khoa/results'/TRAIN_RUN_NAME
ADAPTER=TRAIN_RUN/ADAPTER_SUBDIR
PUBLIC_SPLIT=ROOT/'khoa/public1000_split'
assert (ROOT/'khoa/run.py').exists(), ROOT
for name in ['questions.jsonl','rulebook.md','calendar.csv']:
    assert (PUBLIC_SPLIT/name).exists(), PUBLIC_SPLIT/name
assert not (PUBLIC_SPLIT/'answers.jsonl').exists(), 'Public split không được chứa answers.jsonl'
question_count=sum(bool(x.strip()) for x in (PUBLIC_SPLIT/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines())
assert question_count==1000, f'Cần đúng 1000 câu, tìm thấy {question_count}'
# Adapter phải là run đã train xong và checkpoint đã lưu hoàn chỉnh.
status=json.loads((TRAIN_RUN/'train_status.json').read_text())
assert status.get('status')=='completed', status
assert (ADAPTER/'adapter_config.json').exists(), f'Thiếu adapter: {ADAPTER}'
assert (ADAPTER/'checkpoint_state.json').exists(), 'Checkpoint chưa lưu hoàn chỉnh'
train_cfg=json.loads((TRAIN_RUN/'train_config.json').read_text())
ckpt=json.loads((ADAPTER/'checkpoint_state.json').read_text())
print('train_status:',{k:status.get(k) for k in ('status','steps','records','sources','mode','reload_forward_loss')})
print('checkpoint step:',ckpt['global_step'],'| data_sha256:',train_cfg.get('data_sha256'),'| init_adapter:',train_cfg.get('init_adapter'))
if ADAPTER_SUBDIR.startswith('checkpoint-') and ckpt['global_step']!=status.get('steps'):
    print('LƯU Ý: checkpoint này không phải step cuối của run', flush=True)
os.chdir(ROOT)
os.environ.update(DATAMATE_CACHE='/content/datamate_cache',PYTHONUNBUFFERED='1',TOKENIZERS_PARALLELISM='false',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
GPU_MIB=int(subprocess.check_output(['nvidia-smi','--query-gpu=memory.total','--format=csv,noheader,nounits'],text=True).splitlines()[0])
GPU_NAME=subprocess.check_output(['nvidia-smi','--query-gpu=name','--format=csv,noheader'],text=True).splitlines()[0].strip()
assert GPU_MIB>=38000, f'Cần A100 40/80GB hoặc G4 96GB, đang có {GPU_NAME} {GPU_MIB} MiB'
# G4: profile g4_coder (8 worker) như run base 0.560. A100: cấu hình 9B-only của eval validation631 (4 worker).
PROFILE_NAME='g4_coder' if GPU_MIB>=90000 else 'a10040'
sys.path.insert(0,str(ROOT/'khoa'))
from colab_lora_eval_workflow import evaluation_settings
PROFILE=evaluation_settings(PROFILE_NAME); WORKERS=PROFILE['workers']
DATA_DIR=Path('/content/datamate_data/public_test')
ASSETS_DIR=ROOT.parent/'ZAIC_assets'
RUNS_ROOT=ROOT/'khoa/results'
tag=('cont102' if TRAIN_RUN_NAME.endswith('082011_743250') else TRAIN_RUN_NAME[-6:])+'_'+ADAPTER_SUBDIR.replace('checkpoint-','c')
RUN_DIR=RUNS_ROOT/RESUME_RUN_NAME if RESUME_RUN_NAME else RUNS_ROOT/('public1000_lora_'+tag+'_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
if RESUME_RUN_NAME:
    assert RUN_DIR.is_dir(), f'Không thấy run để resume: {RUN_DIR}'
else:
    RUN_DIR.mkdir(parents=True,exist_ok=False)
SERVER_LOGS=RUN_DIR/'server_logs'; SETUP_STATE=RUN_DIR/'setup_state.json'
PROJECT_PYTHON=None; MODEL_DIRS=[]
os.environ['DATAMATE_SQL_THREADS']=str(max(1,min(4,(os.cpu_count() or 2)//WORKERS)))
for port in (8000,8001):
    with socket.socket() as probe:
        assert probe.connect_ex(('127.0.0.1',port))!=0, f'Port {port} đang chạy server cũ. Disconnect/delete runtime rồi kết nối runtime mới.'
print('Run directory:',RUN_DIR)
print('GPU:',GPU_NAME,GPU_MIB,'MiB | profile:',PROFILE_NAME,'| workers:',WORKERS,'| adapter:',ADAPTER)

def project_env():
    env=os.environ.copy()
    env.pop('PYTHONPATH',None); env.pop('PYTHONHOME',None); env['PYTHONNOUSERSITE']='1'
    return env

def run_logged(command,name):
    command=[str(x) for x in command]
    path=RUN_DIR/(name+'.log')
    with path.open('a',encoding='utf-8') as log:
        log.write('$ '+repr(command)+'\n'); log.flush()
        with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',bufsize=1,env=project_env()) as process:
            for line in process.stdout:
                print(line,end='',flush=True); log.write(line); log.flush()
            code=process.wait()
    (RUN_DIR/(name+'.status.json')).write_text(json.dumps({'command':command,'returncode':code},indent=2))
    if code: raise RuntimeError(f'{name} thất bại, mã {code}; xem {path}')

def export_debug_bundle():
    py=PROJECT_PYTHON or sys.executable
    command=[py,'khoa/export_debug.py','--run_dir',str(RUN_DIR),'--split_dir',str(PUBLIC_SPLIT),'--server_logs',str(SERVER_LOGS)]
    if MODEL_DIRS: command += ['--model_dirs',*MODEL_DIRS]
    result=subprocess.run(command,capture_output=True,text=True,env=project_env())
    if result.returncode: print('CẢNH BÁO export debug lỗi:',result.stderr,flush=True)
    else: print(result.stdout.strip(),flush=True)

run_logged(['nvidia-smi'],'gpu')
'''

RESTORE=r'''# Restore venv + base 9B đúng revision, rồi merge adapter BF16 vào SSD bằng venv PEFT riêng.
run_logged([sys.executable,'khoa/setup_colab.py','restore','--assets_dir',str(ASSETS_DIR),'--state_file',str(SETUP_STATE),'--coder_only','--profile',PROFILE_NAME],'restore_assets')
SETUP=json.loads(SETUP_STATE.read_text())
PROJECT_PYTHON=SETUP['python']
assert set(SETUP['models'])=={'coder'}, SETUP['models']
assert SETUP['model_revisions']['coder']==train_cfg['revision'],(SETUP['model_revisions'],train_cfg['revision'])
os.environ.update(SETUP['environment_variables'])
MERGE_ENV=Path('/content/zaic_merge_env'); MERGE_PYTHON=MERGE_ENV/'bin/python'
if not MERGE_PYTHON.exists():
    run_logged([sys.executable,'-m','venv','--without-pip','--system-site-packages',MERGE_ENV],'create_merge_env')
run_logged([MERGE_PYTHON,'-m','pip','install','-r',ROOT/'khoa/requirements-train.txt'],'install_merge')
MERGED=Path('/content/zaic_merged_'+TRAIN_RUN_NAME+'_'+ADAPTER_SUBDIR)
run_logged([MERGE_PYTHON,'khoa/tools/merge_pilot_lora.py','--training_run',TRAIN_RUN,'--adapter_subdir',ADAPTER_SUBDIR,
            '--base_model',SETUP['models']['coder'],'--output',MERGED,'--receipt',RUN_DIR/'merge_receipt.json'],'merge')
receipt=json.loads((RUN_DIR/'merge_receipt.json').read_text())
if RESUME_RUN_NAME and (RUN_DIR/'notebook_config.json').exists():
    old=json.loads((RUN_DIR/'notebook_config.json').read_text())
    assert old['merge_receipt']['identity']==receipt['identity'], 'Resume với adapter khác; tạo run mới'
MODEL_DIRS=[str(MERGED)]
config={'profile_name':PROFILE_NAME,'profile':PROFILE,'workers':WORKERS,'question_count':question_count,
        'train_run':TRAIN_RUN_NAME,'adapter_subdir':ADAPTER_SUBDIR,'train_status':status,'merge_receipt':receipt,
        'public_split':str(PUBLIC_SPLIT),'data_dir':str(DATA_DIR),'project_python':PROJECT_PYTHON,'model_dirs':MODEL_DIRS,
        'setup_state':SETUP,'resume':bool(RESUME_RUN_NAME),'kernel_python':sys.executable}
(RUN_DIR/'notebook_config.json').write_text(json.dumps(config,ensure_ascii=False,indent=2))
print('Merged model:',MERGED)
print('Adapter identity:',json.dumps(receipt['identity'],ensure_ascii=False)[:600])
'''

STAGE=r'''needed={json.loads(line)['business_id'] for line in (PUBLIC_SPLIT/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines() if line.strip()}
candidates=[ROOT/'data_raw/public_test/data',ROOT/'data_raw/public_test/public_test/data',ROOT/'khoa/public_test_data']
SOURCE_DATA=next((path for path in candidates if all((path/business).is_dir() for business in needed)),None)
assert SOURCE_DATA is not None, 'Thiếu public tables trên Drive: cần data_raw/public_test/data/dev_...'
stage="import json,shutil,sys\nfrom pathlib import Path\nsrc,dst=map(Path,sys.argv[1:3])\nbusinesses=json.loads(sys.argv[3])\nfor index,business in enumerate(businesses,1):\n shutil.copytree(src/business,dst/business,dirs_exist_ok=True)\n print(f'[{index}/{len(businesses)}] Staged {business}',flush=True)"
run_logged([PROJECT_PYTHON,'-c',stage,str(SOURCE_DATA),str(DATA_DIR),json.dumps(sorted(needed))],'stage_public_data')
run_logged([PROJECT_PYTHON,'khoa/precache.py','--data_dir',str(DATA_DIR),'--workers',str(WORKERS),
            '--only',*sorted(needed),'--report','--execution_check'],'precache_public')
'''

RUN=r'''# Cùng policy với run base PA0.560 và eval validation631: fast -> intent -> K3 chase code vote, không 4B.
TOTAL_BUDGET=21600  # trần inference 6h, chưa gồm restore/merge/startup/smoke; bị ngắt thì resume
TIME_BUDGET=360
from google.colab import runtime
workflow_error=None
try:
    run_logged([PROJECT_PYTHON,'khoa/colab_public_workflow.py','--split_dir',str(PUBLIC_SPLIT),
                '--data_dir',str(DATA_DIR),'--run_dir',str(RUN_DIR),'--coder_model',MODEL_DIRS[0],
                '--profile',PROFILE_NAME,'--lora_eval_profile','--workers',str(WORKERS),'--expected_questions','1000',
                '--total_budget',str(TOTAL_BUDGET),'--time_budget',str(TIME_BUDGET),'--max_retries','2',
                '--repair_policy','fallback','--fast_disagree','code',
                '--code_vote','--code_vote_k','3','--code_vote_min','2','--code_vote_zero_min','3',
                '--code_vote_strategy','chase','--code_vote_min_families','2','--code_vote_repair_cap','90',
                '--no_verifier'],'public_workflow')
    manifest=json.loads((RUN_DIR/'submission_manifest.json').read_text())
    assert manifest['questions']==manifest['predictions']==1000 and manifest['missing']==manifest['extra']==0
    run_logged([PROJECT_PYTHON,'khoa/tools/summarize_public_run.py','--run_dir',str(RUN_DIR),
                '--expected','1000','--require_coder_only'],'summarize_public')
    print('FILE NỘP 1000 CÂU:',RUN_DIR/'submission.jsonl')
    print('SHA256:',manifest['submission_sha256'])
    print('Phân bố output:',manifest['types'])
    print('Public không có nhãn; nộp file trên để lấy điểm. Mốc đối chứng: base 9B PA0.560.')
except BaseException as exc:
    workflow_error=exc
    (RUN_DIR/'notebook_failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    print('WORKFLOW THẤT BẠI; có thể resume bằng RESUME_RUN_NAME =',RUN_DIR.name,flush=True)
    print(traceback.format_exc(),flush=True)
finally:
    try:
        if PROJECT_PYTHON and SETUP_STATE.exists():
            run_logged([PROJECT_PYTHON,'khoa/setup_colab.py','save-compiled','--state_file',str(SETUP_STATE)],'save_compiled')
    except BaseException:
        (RUN_DIR/'save_compiled_failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    export_debug_bundle()
    print('Đã lưu run/debug tại:',RUN_DIR,flush=True)
    if workflow_error is not None or not SELECTOR_RUN_NAME:
        print('Đang flush Drive và trả GPU...',flush=True)
        drive.flush_and_unmount()
        runtime.unassign()
'''

SELECT=r'''# 9B server đã tắt khi workflow kết thúc. 4B verifier chỉ chấm các câu abstain; câu đã trả lời giữ nguyên.
from google.colab import runtime
SEL_DIR=RUN_DIR/'selector4b'
try:
    assert workflow_error is None, 'Workflow 9B lỗi; không chạy 4B'
    SEL_DIR.mkdir(exist_ok=True)
    run_logged([PROJECT_PYTHON,'khoa/tools/selector_public_items.py','--run_dir',RUN_DIR,
                '--out',SEL_DIR/'public_abstain_items.jsonl'],'selector_items')
    MODEL_4B=Path('/content/qwen35_4b')
    download=("from huggingface_hub import snapshot_download\n"
              f"snapshot_download('Qwen/Qwen3.5-4B',revision={SELECTOR_4B_REVISION!r},local_dir={str(MODEL_4B)!r},max_workers=16)\n"
              f"print('Qwen3.5-4B @',{SELECTOR_4B_REVISION!r})")
    run_logged([MERGE_PYTHON,'-c',download],'selector_download_4b')
    run_logged([MERGE_PYTHON,'khoa/selector4b.py','score','--items',SEL_DIR/'public_abstain_items.jsonl',
                '--model',MODEL_4B,'--adapter',VERIFIER,'--out',SEL_DIR/'public_scores.jsonl'],'selector_score')
    (SEL_DIR/'threshold.json').write_text(json.dumps({'threshold':SELECTOR_THRESHOLD,'threshold_source':'fixed_by_user',
        'verifier':str(VERIFIER),'revision_4b':SELECTOR_4B_REVISION},indent=2))
    run_logged([PROJECT_PYTHON,'khoa/selector4b.py','merge','--base',RUN_DIR/'submission.jsonl',
                '--scores',SEL_DIR/'public_scores.jsonl','--calibration',SEL_DIR/'threshold.json',
                '--questions',PUBLIC_SPLIT/'questions.jsonl','--out_dir',SEL_DIR/'merged','--extra_thresholds'],'selector_merge')
    summary=json.loads((SEL_DIR/'merged/merge_summary.json').read_text())
    print('\nFILE 9B (không 4B):',RUN_DIR/'submission.jsonl')
    for name,info in summary.items():
        print(f"FILE 9B + 4B ngưỡng {info['threshold']}: thả thêm {info['released']} câu abstain\n   {info['submission']}")
except BaseException:
    (RUN_DIR/'selector_failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    print(traceback.format_exc(),flush=True)
    print('4B lỗi; file 9B vẫn dùng được:',RUN_DIR/'submission.jsonl',flush=True)
finally:
    print('Đang flush Drive và trả GPU...',flush=True)
    drive.flush_and_unmount()
    runtime.unassign()
'''


TRAIN_RUN_NAME='lora_v2_a100_20261110_082011_743250'
ADAPTER_SUBDIR='checkpoint-0102'
SELECTOR_RUN_NAME=''
SELECTOR_THRESHOLD=0.95


def notebook():
    setup=(SETUP.replace('__TRAIN_RUN__',TRAIN_RUN_NAME).replace('__ADAPTER_SUBDIR__',ADAPTER_SUBDIR)
           .replace('__SELECTOR_RUN__',SELECTOR_RUN_NAME).replace('__SELECTOR_THRESHOLD__',repr(float(SELECTOR_THRESHOLD))))
    cells=[
        md('# Public1000 — 9B + LoRA adapter, fast + K3 code vote\n'
           'Merge adapter vào Qwen3.5-9B (BF16, revision ghim) rồi chạy full pipeline như run base PA0.560: '
           'không 4B, tối đa 2 repair/slot, không đọc gold. A100 40/80GB dùng cấu hình 9B-only của eval validation631 (4 worker); G4 dùng g4_coder (8 worker).\n'),
        md('## 1. Mount Drive, chọn adapter, kiểm train_status\n'
           'Mặc định là continuation 102-step. Bị ngắt: điền `RESUME_RUN_NAME` rồi Run all trên runtime mới, giữ nguyên adapter.\n'),
        code(setup),
        md('## 2. Restore 9B và merge adapter\nMerge chạy trong venv PEFT riêng; model gộp nằm trên SSD runtime, không ghi lên Drive.\n'),
        code(RESTORE),
        md('## 3. Stage public data và precache\n'),
        code(STAGE),
        md('## 4. Chạy 1000 câu, đóng gói, tự trả GPU\nFile nộp: `khoa/results/public1000_lora_<tag>_<thời gian>/submission.jsonl`.\n'),
        code(RUN),
    ]
    if SELECTOR_RUN_NAME:
        cells += [md('## 5. 4B verifier cho câu abstain, ngưỡng cố định, rồi trả GPU\n'
                     f'Verifier: `results/{SELECTOR_RUN_NAME}/verifier/adapter_final`. Ngưỡng {SELECTOR_THRESHOLD}. '
                     'File: `<run>/selector4b/merged/submission_selector_t*/submission.jsonl`.\n'),
                  code(SELECT)]
    return {'cells':cells,'metadata':{'accelerator':'GPU','colab':{'provenance':[]},
            'kernelspec':{'display_name':'Python 3','name':'python3'},'language_info':{'name':'python'}},
            'nbformat':4,'nbformat_minor':5}


def build(output):
    dest=output/'khoa'
    if dest.exists(): raise FileExistsError(dest)
    nb=notebook()
    (ROOT/NOTEBOOK).write_text(json.dumps(nb,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    dest.mkdir(parents=True)
    names=('run.py','start_servers.py','stop_servers.py','warmup_servers.py','monitor_vram.py',
           'runtime_profiles.py','colab_public_workflow.py','colab_lora_eval_workflow.py','colab_pilot_workflow.py',
           'setup_colab.py','precache.py','prepare_submission.py','evaluate.py','export_debug.py','selector4b.py',
           'requirements.txt','requirements-gpu.txt','requirements-train.txt',NOTEBOOK)
    for index,name in enumerate(names,1):
        shutil.copy2(ROOT/name,dest/name)
        print(f'[{index}/{len(names)}] Package {name}',flush=True)
    shutil.copytree(ROOT/'datamate',dest/'datamate',ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo'))
    (dest/'tools').mkdir()
    for name in ('summarize_public_run.py','merge_pilot_lora.py','stage_business_data.py',
                 'build_selector_data.py','selector_public_items.py'):
        if (ROOT/'tools'/name).exists(): shutil.copy2(ROOT/'tools'/name,dest/'tools'/name)
    public=dest/'public1000_split'; public.mkdir()
    for name in ('questions.jsonl','calendar.csv','rulebook.md'):
        shutil.copy2(ROOT.parent/'data_raw/public_test'/name,public/name)
    (dest/'UPLOAD_README.txt').write_text(
        'Merge into MyDrive/ZAIC/khoa (overwrite); keep data_raw/public_test/data, ZAIC_assets and khoa/results/<train runs>.\n'
        f'Open {NOTEBOOK} on a fresh A100 or G4 runtime, RESUME_RUN_NAME empty, Run all.\n'
        f'Adapter configured in notebook: {TRAIN_RUN_NAME}/{ADAPTER_SUBDIR}. Replace REPLACE_WITH_ROUND4_TRAIN_RUN '
        'with the run name printed by the completed Round4 training notebook.\n'
        f'Selector: {SELECTOR_RUN_NAME or "disabled"}; threshold={SELECTOR_THRESHOLD}.\n'
        'Submit khoa/results/public1000_lora_<tag>_<timestamp>/submission.jsonl. Base 9B control: PA0.560.\n',encoding='utf-8')
    files={p.relative_to(dest).as_posix():{'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
           for p in dest.rglob('*') if p.is_file()}
    manifest={'files':len(files),'bytes':sum(info['bytes'] for info in files.values()),'sha256':files}
    (dest/'UPLOAD_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(json.dumps({'folder':str(dest),'files':len(files),'MiB':round(manifest['bytes']/1048576,3)},ensure_ascii=False))
    return dest


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--output_root',type=Path,default=ROOT/'drive_upload_public1000_lora_v1')
    parser.add_argument('--train_run',default=TRAIN_RUN_NAME)
    parser.add_argument('--adapter_subdir',default=ADAPTER_SUBDIR)
    parser.add_argument('--selector_run',default='',help='selector4b run whose verifier/adapter_final scores abstains')
    parser.add_argument('--selector_threshold',type=float,default=SELECTOR_THRESHOLD)
    args=parser.parse_args()
    TRAIN_RUN_NAME,ADAPTER_SUBDIR=args.train_run,args.adapter_subdir
    SELECTOR_RUN_NAME,SELECTOR_THRESHOLD=args.selector_run,args.selector_threshold
    build(args.output_root)
