"""Build compact G4/A100 collection notebook; no model or database upload."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

from build_pilot760_g4_upload import code_cell,markdown_cell

ROOT=Path(__file__).resolve().parents[1]
REPO=ROOT.parent


def notebook():
    setup=r'''from google.colab import drive, runtime
drive.mount('/content/drive')
from pathlib import Path
from datetime import datetime
import os,sys,json,subprocess,traceback
ROOT=Path('/content/drive/MyDrive/ZAIC')
COLLECTION=ROOT/'khoa/collect1319'
TRAIN_RUN_NAME='lora_a100_20261108_023203_335385' # adapter v1
TRAIN_RUN=ROOT/'khoa/results'/TRAIN_RUN_NAME
RESUME_RUN_NAME=''  # sau khi partial/ngắt, điền đúng tên run đã in
BENCHMARK_ONLY=False  # True: chỉ chạy code_001 (100 câu), sau đó resume với False
MAX_SESSION_SECONDS=21600  # kiểm tra giới hạn giữa các chunk; 6 giờ
CHUNK_BUDGET_SECONDS=7200
GPU_MIB=int(subprocess.check_output(['nvidia-smi','--query-gpu=memory.total','--format=csv,noheader,nounits'],text=True).splitlines()[0])
PROFILE='g4_coder' if GPU_MIB>=90000 else 'a10040' if GPU_MIB>=38000 else None
assert PROFILE,'Cần G4 96GB hoặc A100 >=40GB'
WORKERS=8 if PROFILE=='g4_coder' else 4
RUN=ROOT/'khoa/results'/(RESUME_RUN_NAME or ('collect1319_'+PROFILE+'_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')))
if RESUME_RUN_NAME:assert RUN.is_dir(),RUN
else:RUN.mkdir(parents=True,exist_ok=False)
assert (TRAIN_RUN/'adapter_final/adapter_config.json').exists(),'Thiếu adapter v1 trên Drive'
os.chdir(ROOT)
os.environ.update(PYTHONUNBUFFERED='1',TOKENIZERS_PARALLELISM='false',OMP_NUM_THREADS='1',
                  DATAMATE_CACHE='/content/datamate_cache',DATAMATE_SQL_THREADS='2')
PROJECT_PYTHON=None
def logged(command,name):
    env=os.environ.copy();env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None);env['PYTHONNOUSERSITE']='1'
    with (RUN/(name+'.log')).open('a',encoding='utf-8') as log:
        with subprocess.Popen([str(x) for x in command],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              text=True,encoding='utf-8',errors='replace',bufsize=1,env=env) as process:
            for line in process.stdout:print(line,end='',flush=True);log.write(line);log.flush()
            code=process.wait()
    if code:raise RuntimeError(f'{name} failed ({code}); see {RUN/(name+".log")}')
print('RUN:',RUN,'PROFILE:',PROFILE,'GPU MiB:',GPU_MIB,'workers:',WORKERS)
'''
    execute=r'''try:
    STATE=RUN/'setup_state.json'
    logged([sys.executable,'khoa/setup_colab.py','restore','--assets_dir',ROOT.parent/'ZAIC_assets',
            '--state_file',STATE,'--coder_only','--profile',PROFILE],'restore_assets')
    state=json.loads(STATE.read_text());PROJECT_PYTHON=state['python']
    os.environ.update(state['environment_variables'])
    cfg=json.loads((TRAIN_RUN/'train_config.json').read_text())
    assert state['model_revisions']['coder']==cfg['revision'],(state['model_revisions'],cfg['revision'])
    MERGE_ENV=Path('/content/zaic_merge_env');MERGE_PYTHON=MERGE_ENV/'bin/python'
    logged([sys.executable,'-m','venv','--without-pip','--system-site-packages',MERGE_ENV],'create_merge_env')
    logged([MERGE_PYTHON,'-m','pip','install','-r',COLLECTION/'requirements-train.txt'],'install_merge')
    MERGED=Path('/content/zaic_merged_pilot')
    logged([MERGE_PYTHON,'khoa/tools/merge_pilot_lora.py','--training_run',TRAIN_RUN,
            '--base_model',state['models']['coder'],'--output',MERGED,'--receipt',RUN/'merge_receipt.json'],'merge')
    spec=json.loads((COLLECTION/'manifest.json').read_text())
    questions=[]
    for chunk in spec['chunks']:
        if chunk['mode']=='intent':
            questions.extend(json.loads(x) for x in (COLLECTION/'chunks'/chunk['name']/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines() if x.strip())
    needed=sorted({q['business_id'] for q in questions})
    candidates=[ROOT/'data_raw/train/data',ROOT/'data_raw/train/train/data']
    SOURCE=next((p for p in candidates if all((p/b).is_dir() for b in needed)),None)
    assert SOURCE is not None,'Thiếu database train trên Drive'
    DATA=Path('/content/datamate_data/collect1319')
    logged([PROJECT_PYTHON,'khoa/tools/stage_business_data.py','--source',SOURCE,'--destination',DATA,
            '--businesses_json',json.dumps(needed),'--workers','4'],'stage_data')
    logged([PROJECT_PYTHON,'khoa/precache.py','--data_dir',DATA,'--workers',str(WORKERS),'--only',*needed,
            '--report','--execution_check'],'precache')
    command=[PROJECT_PYTHON,'khoa/colab_collect1319_workflow.py','--collection',COLLECTION,
             '--data_dir',DATA,'--model',MERGED,'--run_dir',RUN,'--profile',PROFILE,
             '--max_session_seconds',str(MAX_SESSION_SECONDS),'--chunk_budget',str(CHUNK_BUDGET_SECONDS)]
    if BENCHMARK_ONLY:command+=['--max_chunks','1']
    logged(command,'collection')
    status=json.loads((RUN/'collection_status.json').read_text())
    print('STATUS:',status['status'],'RUN:',RUN)
    if status['status']=='partial':print('Resume: RESUME_RUN_NAME =',repr(RUN.name),'và BENCHMARK_ONLY=False')
except BaseException:
    (RUN/'notebook_failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    print(traceback.format_exc(),flush=True)
    raise
finally:
    if PROJECT_PYTHON and (RUN/'setup_state.json').exists():
        try:logged([PROJECT_PYTHON,'khoa/setup_colab.py','save-compiled','--state_file',RUN/'setup_state.json'],'save_compiled')
        except Exception:print('Không lưu được compile cache; kết quả thu thập vẫn ở Drive.',flush=True)
    print('Đã lưu:',RUN,flush=True)
    drive.flush_and_unmount();runtime.unassign()
'''
    return {'cells':[markdown_cell('# Thu dữ liệu train 1.319 câu\nAdapter v1, 1.319 lượt intent và 1.019 câu mới sinh ba slot code; 300 log code cũ được giữ để ghép sau. Đáp án gold không được gửi model.\n'),
                     code_cell(setup),code_cell(execute)],
            'metadata':{'kernelspec':{'display_name':'Python 3','language':'python','name':'python3'},'accelerator':'GPU'},
            'nbformat':4,'nbformat_minor':5}


def cpu_notebook():
    s=r'''from google.colab import drive
drive.mount('/content/drive')
from pathlib import Path
import os,sys,json,subprocess
ROOT=Path('/content/drive/MyDrive/ZAIC');os.chdir(ROOT)
COLLECTION=ROOT/'khoa/collect1319'
RUN_NAME='REPLACE_WITH_COMPLETED_COLLECTION_RUN'
RUN=ROOT/'khoa/results'/RUN_NAME
POSTPROCESS_NAME='postprocess_v1'  # nếu lần cũ thất bại, đổi tên để giữ log
RESUME_POSTPROCESS=False  # True tiếp tục các business replay đã ghi
TRAIN_BUNDLE_NAME='collect1319_training_bundle'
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
packed_candidates=[ROOT/'khoa/lora_v2_train/dataset_factored.json',ROOT/'khoa/lora_a100/dataset_factored.json']
previous=next((p for p in packed_candidates if p.exists()),None)
assert previous is not None,'Thiếu dataset factored v1/v2 trên Drive; cần dữ liệu cũ để ghép'
old_run=ROOT/'khoa/results/pilot760_g4_9b_20261107_165207_203906'
command=[PYTHON,'khoa/tools/collect1319_postprocess.py','--run',RUN,'--collection',COLLECTION,
         '--data_dir',SOURCE,'--out',OUT,'--previous_packed',previous,'--workers','2']
if (old_run/'train/logs').is_dir():command.extend(['--old_run',old_run])
else:print('Không thấy log 300 câu cũ trên Drive: vẫn ghép SFT cũ, nhưng không gom lại negative cũ.',flush=True)
if RESUME_POSTPROCESS:command.append('--resume')
logged(command)
print('DATA:',OUT/'sft_experimental.jsonl')
# Tạo thẳng folder train trên Drive: không upload lại dữ liệu.
TRAIN_OUT=ROOT/'khoa'/TRAIN_BUNDLE_NAME
logged([PYTHON,'khoa/tools/build_lora_v2_train_upload.py','--out',TRAIN_OUT,'--data',OUT/'sft_experimental.jsonl'])
print('TRAIN NOTEBOOK:',TRAIN_OUT/'khoa/lora_v2_train/colab_train_lora_v2_a100.ipynb')
print('Xem manifest/pending trước khi train:',OUT/'manifest.json')
'''
    # The shared train notebook expects MyDrive/ZAIC/khoa/lora_v2_train.
    # Build outside that existing folder, then copy to an isolated train package
    # with a notebook whose PACKAGE points to the isolated destination.
    s=s.replace("print('TRAIN NOTEBOOK:',TRAIN_OUT/'khoa/lora_v2_train/colab_train_lora_v2_a100.ipynb')",
                "print('TRAIN NOTEBOOK:',TRAIN_OUT/'khoa/lora_v2_train/colab_train_lora_v2_a100.ipynb')\nnbpath=TRAIN_OUT/'khoa/lora_v2_train/colab_train_lora_v2_a100.ipynb'\nnb=json.loads(nbpath.read_text(encoding='utf-8'))\nreplacement='PACKAGE=ROOT/'+repr('khoa/'+TRAIN_BUNDLE_NAME+'/khoa/lora_v2_train')\nfor cell in nb['cells']:\n    cell['source']=[line.replace(\"PACKAGE=ROOT/'khoa/lora_v2_train'\",replacement) for line in cell['source']]\nnbpath.write_text(json.dumps(nb,ensure_ascii=False,indent=1),encoding='utf-8')\nimport hashlib\nmanifest_path=nbpath.parent/'UPLOAD_MANIFEST.json'\nmanifest=json.loads(manifest_path.read_text(encoding='utf-8'))\nmanifest['files'][nbpath.name]={'bytes':nbpath.stat().st_size,'sha256':hashlib.sha256(nbpath.read_bytes()).hexdigest()}\nmanifest['bytes']=sum(item['bytes'] for item in manifest['files'].values())\nmanifest_path.write_text(json.dumps(manifest,indent=2),encoding='utf-8')")
    return {'cells':[markdown_cell('# Xử lý dữ liệu đã thu trên CPU\nKhông cần GPU. Chỉ đọc gold sau khi toàn bộ inference kết thúc; code khớp gold vẫn là provisional.\n'),code_cell(s)],
            'metadata':{'kernelspec':{'display_name':'Python 3','language':'python','name':'python3'}},'nbformat':4,'nbformat_minor':5}


def build(out):
    dest=out/'khoa'
    if dest.exists():raise FileExistsError(dest)
    dest.mkdir(parents=True)
    files=('run.py','start_servers.py','stop_servers.py','warmup_servers.py','monitor_vram.py',
           'runtime_profiles.py','colab_pilot_workflow.py','colab_lora_eval_workflow.py',
           'colab_collect1319_workflow.py','setup_colab.py','precache.py','prepare_submission.py',
           'evaluate.py','requirements.txt','requirements-gpu.txt','requirements-train.txt',
           'requirements-train-kernels.txt','train_kernels.py','train_lora_a100.py')
    for i,name in enumerate(files,1):
        shutil.copy2(ROOT/name,dest/name);print(f'[{i}/{len(files)}] package {name}',flush=True)
    shutil.copytree(ROOT/'datamate',dest/'datamate',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    tools=dest/'tools';tools.mkdir()
    for name in ('stage_business_data.py','merge_pilot_lora.py','collect1319_postprocess.py',
                 'build_pilot_training_records.py','replay_pilot_training_records.py','unpack_sft.py',
                 'build_lora_v2_train_upload.py','build_lora_a100_upload.py','install_train_kernels.py',
                 'analyze_lora_eval.py','analyze_pilot_run.py'):
        shutil.copy2(ROOT/'tools'/name,tools/name)
    shutil.copytree(REPO/'training/collect1319_v1',dest/'collect1319')
    shutil.copy2(ROOT/'requirements-train.txt',dest/'collect1319/requirements-train.txt')
    shutil.copy2(ROOT/'TRAIN_LORA_A100.md',dest/'TRAIN_LORA_A100.md')
    shutil.copy2(ROOT/'LORA_V2_A100_GUIDE.md',dest/'LORA_V2_A100_GUIDE.md')
    existing=ROOT/'drive_upload_lora_v2_eval_a10040_clean_v1/khoa'
    shutil.copytree(existing/'lora_eval',dest/'lora_eval')
    shutil.copy2(existing/'colab_lora_v2_full631_a10040.ipynb',dest/'colab_lora_v2_full631_a10040.ipynb')
    # Regenerate the full-eval flow manifest for the exact code in this bundle.
    baseline=json.loads((dest/'lora_eval/baseline_snapshot.json').read_text(encoding='utf-8'))
    hashes={n:hashlib.sha256((dest/n).read_bytes()).hexdigest() for n in baseline['source_hashes']
            if n=='run.py' or n.startswith('datamate/')}
    (dest/'lora_eval/updated_sources.json').write_text(json.dumps({'source_hashes':hashes,
        'changed_from_baseline':[n for n,h in hashes.items() if h!=baseline['source_hashes'][n]]},indent=2),encoding='utf-8')
    shutil.copy2(ROOT/'COLLECT1319_GUIDE.md',dest/'COLLECT1319_GUIDE.md')
    (dest/'colab_collect1319.ipynb').write_text(json.dumps(notebook(),ensure_ascii=False,indent=1),encoding='utf-8')
    (dest/'colab_process_collect1319.ipynb').write_text(json.dumps(cpu_notebook(),ensure_ascii=False,indent=1),encoding='utf-8')
    files=sorted(f for f in dest.rglob('*') if f.is_file())
    manifest={'version':'collect1319-upload-v1','files':{f.relative_to(dest).as_posix():
        {'bytes':f.stat().st_size,'sha256':hashlib.sha256(f.read_bytes()).hexdigest()} for f in files}}
    manifest['total_bytes']=sum(x['bytes'] for x in manifest['files'].values())
    (dest/'COLLECT1319_UPLOAD_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(f'[{len(files)}/{len(files)}] package {dest}; {manifest["total_bytes"]/1048576:.2f} MiB',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=ROOT/'drive_upload_collect1319_v1')
    build(p.parse_args().out)
