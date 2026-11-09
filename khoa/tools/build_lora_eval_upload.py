"""Compact A10040/G4 adapter evaluation package; no weights or tables."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

from build_pilot760_g4_upload import code_cell, markdown_cell, copy_split, read_jsonl

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
BASELINE = ROOT/'results/pilot760_g4_9b_20261107_165207_203906'


def notebook(profile='a10040'):
    if profile not in ('a10040', 'g4_coder'):
        raise ValueError(profile)
    setup = r'''from google.colab import drive, runtime
drive.mount('/content/drive')
from pathlib import Path
from datetime import datetime
import os,sys,json,subprocess,traceback
ROOT=Path('/content/drive/MyDrive/ZAIC')
PACKAGE=ROOT/'khoa/lora_eval'
TRAIN_RUN_NAME='lora_a100_20261108_023203_335385'
TRAIN_RUN=ROOT/'khoa/results'/TRAIN_RUN_NAME
RESUME_RUN_NAME=''
RUN=ROOT/'khoa/results'/(RESUME_RUN_NAME or ('lora_eval_g4_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')))
if RESUME_RUN_NAME: assert RUN.is_dir(),RUN
else: RUN.mkdir(parents=True,exist_ok=False)
os.chdir(ROOT)
os.environ.update(PYTHONUNBUFFERED='1',TOKENIZERS_PARALLELISM='false',OMP_NUM_THREADS='1',
                  DATAMATE_CACHE='/content/datamate_cache',DATAMATE_SQL_THREADS='2')
GPU_MIB=int(subprocess.check_output(['nvidia-smi','--query-gpu=memory.total','--format=csv,noheader,nounits'],text=True).splitlines()[0])
assert GPU_MIB>=90000,'Notebook này dùng G4 96GB; không chọn A10040/80 với profile G4'
assert (TRAIN_RUN/'adapter_final/adapter_config.json').exists(), 'Thiếu adapter trên Drive'
PROJECT_PYTHON=None
def logged(command,name):
    env=os.environ.copy();env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None)
    env['PYTHONNOUSERSITE']='1'
    with (RUN/(name+'.log')).open('a',encoding='utf-8') as log:
        with subprocess.Popen([str(x) for x in command],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              text=True,encoding='utf-8',errors='replace',bufsize=1,env=env) as process:
            for line in process.stdout:
                print(line,end='',flush=True);log.write(line);log.flush()
            code=process.wait()
    if code: raise RuntimeError(f'{name} failed ({code}); see {RUN/(name+".log")}')
print('Run:',RUN,'| adapter:',TRAIN_RUN/'adapter_final')
'''
    execute = r'''try:
    # Restore existing inference assets first; merge uses a separate PEFT environment.
    STATE=RUN/'setup_state.json'
    logged([sys.executable,'khoa/setup_colab.py','restore','--assets_dir',ROOT.parent/'ZAIC_assets',
            '--state_file',STATE,'--coder_only','--profile','g4_coder'],'restore_assets')
    state=json.loads(STATE.read_text());PROJECT_PYTHON=state['python']
    os.environ.update(state['environment_variables'])
    cfg=json.loads((TRAIN_RUN/'train_config.json').read_text())
    assert state['model_revisions']['coder']==cfg['revision'],(state['model_revisions'],cfg['revision'])
    MERGE_ENV=Path('/content/zaic_merge_env')
    MERGE_PYTHON=MERGE_ENV/'bin/python'
    logged([sys.executable,'-m','venv','--without-pip','--system-site-packages',MERGE_ENV],'create_merge_env')
    logged([MERGE_PYTHON,'-m','pip','install','-r',PACKAGE/'requirements-train.txt'],'install_merge')
    MERGED=Path('/content/zaic_merged_pilot')
    logged([MERGE_PYTHON,'khoa/tools/merge_pilot_lora.py','--training_run',TRAIN_RUN,
            '--base_model',state['models']['coder'],'--output',MERGED,'--receipt',RUN/'merge_receipt.json'],'merge')
    questions=[json.loads(line) for line in (PACKAGE/'validation_full/questions.jsonl').read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    needed=sorted({q['business_id'] for q in questions})
    sources=[ROOT/'data_raw/train/data',ROOT/'data_raw/train/train/data']
    SOURCE=next((x for x in sources if all((x/b).is_dir() for b in needed)),None)
    assert SOURCE is not None,'Không tìm thấy 6 business validation trên Drive'
    DATA=Path('/content/datamate_data/lora_eval')
    logged([PROJECT_PYTHON,'khoa/tools/stage_business_data.py','--source',SOURCE,'--destination',DATA,
            '--businesses_json',json.dumps(needed),'--workers','4'],'stage_data')
    logged([PROJECT_PYTHON,'khoa/precache.py','--data_dir',DATA,'--workers','8','--only',*needed,
            '--report','--execution_check'],'precache')
    logged([PROJECT_PYTHON,'khoa/colab_lora_eval_workflow.py','--package',PACKAGE,'--data_dir',DATA,
            '--model',MERGED,'--run_dir',RUN,'--total_budget','14400'],'eval_workflow')
    logged([PROJECT_PYTHON,'khoa/tools/analyze_lora_eval.py','--package',PACKAGE,'--run_dir',RUN],'analyze')
    print('REPORT:',RUN/'analysis/lora_eval_report.json')
except BaseException:
    (RUN/'notebook_failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    print(traceback.format_exc(),flush=True)
    raise
finally:
    print('Đã lưu:',RUN,flush=True)
    drive.flush_and_unmount()
    runtime.unassign()
'''
    if profile == 'a10040':
        setup = setup.replace('lora_eval_g4_', 'lora_eval_a10040_').replace(
            "assert GPU_MIB>=90000,'Notebook này dùng G4 96GB; không chọn A10040/80 với profile G4'",
            "assert GPU_MIB>=38000,'Cần A100 40GB hoặc lớn hơn; không dùng T4/L4'\nPROFILE='a10040';WORKERS=4")
        execute = execute.replace("'--profile','g4_coder'", "'--profile',PROFILE").replace(
            "'--workers','8'", "'--workers',str(WORKERS)").replace(
            "'--model',MERGED,'--run_dir',RUN,'--total_budget','14400'",
            "'--model',MERGED,'--run_dir',RUN,'--profile',PROFILE,'--total_budget','21600'")
    else:
        setup += "\nPROFILE='g4_coder';WORKERS=8\n"
        execute = execute.replace("'--model',MERGED,'--run_dir',RUN,'--total_budget','14400'",
                                  "'--model',MERGED,'--run_dir',RUN,'--profile',PROFILE,'--total_budget','14400'")
    label='A100 40GB' if profile=='a10040' else 'G4 96GB'
    return {'cells': [markdown_cell('# Đánh giá LoRA trên '+label+'\nMerge BF16 trên SSD, smoke20, full631 = residual460 + direct171. Không train lại. Adapter áp dụng cả intent. Gold chỉ đọc sau inference.\n'),
                      code_cell(setup), code_cell(execute)],
            'metadata': {'kernelspec': {'display_name': 'Python 3', 'language': 'python', 'name': 'python3'}, 'accelerator': 'GPU'},
            'nbformat': 4, 'nbformat_minor': 5}


def build(destination, profile='a10040', allow_updated_sources=False):
    if destination.exists():
        raise FileExistsError(destination)
    destination.mkdir(parents=True)
    files = ['run.py','start_servers.py','stop_servers.py','warmup_servers.py','monitor_vram.py',
             'runtime_profiles.py','colab_pilot_workflow.py','colab_lora_eval_workflow.py',
             'setup_colab.py','precache.py','prepare_submission.py','evaluate.py',
             'requirements.txt','requirements-gpu.txt','train_lora_a100.py']
    for i, name in enumerate(files, 1):
        shutil.copy2(ROOT/name, destination/name)
        print(f'[{i}/{len(files)}] package {name}', flush=True)
    shutil.copytree(ROOT/'datamate', destination/'datamate', ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    tools = destination/'tools';tools.mkdir()
    for name in ('merge_pilot_lora.py','analyze_lora_eval.py','analyze_pilot_run.py','stage_business_data.py'):
        shutil.copy2(ROOT/'tools'/name, tools/name)
    package=destination/'lora_eval';package.mkdir()
    guide='LORA_EVAL_A10040.md' if profile=='a10040' else 'LORA_EVAL_G4.md'
    shutil.copy2(ROOT/guide,destination/guide)
    shutil.copy2(ROOT/'requirements-train.txt', package/'requirements-train.txt')
    copy_split(REPO/'training/splits_v1/validation', package/'validation_full')
    snapshot=json.loads((BASELINE/'pilot_run_snapshot.json').read_text(encoding='utf-8'))
    for name,value in snapshot['source_hashes'].items():
        if name=='run.py' or name.startswith('datamate/'):
            if not allow_updated_sources and hashlib.sha256((destination/name).read_bytes()).hexdigest()!=value:
                raise ValueError('Source differs from baseline: '+name)
    shutil.copy2(BASELINE/'pilot_run_snapshot.json',package/'baseline_snapshot.json')
    residual=read_jsonl(REPO/'training/extended_fast_v1/validation/residual/questions.jsonl')
    direct=read_jsonl(REPO/'training/extended_fast_v1/validation/extended_fast_predictions.jsonl')
    baseline=read_jsonl(BASELINE/'validation/submission.jsonl')+direct
    full=read_jsonl(package/'validation_full/questions.jsonl')
    for name in ('rulebook.md','calendar.csv'):
        if hashlib.sha256((package/'validation_full'/name).read_bytes()).hexdigest()!=snapshot['split_hashes']['validation'][name]:
            raise ValueError('Validation input differs from baseline: '+name)
    if {q['id'] for q in full} != {q['id'] for q in baseline} or len(baseline)!=631:
        raise ValueError('Baseline full631 prediction ID mismatch')
    code_ids=[];code_rows=[]
    # Select smoke by ID/family coverage, never by correct/wrong labels.
    for q in sorted(residual,key=lambda x:x['id']):
        log=json.loads((BASELINE/'validation/logs'/(q['id']+'.json')).read_text(encoding='utf-8'))
        if (log.get('code_vote') or {}).get('programs'):
            code_ids.append(q['id']);code_rows.append(q)
    if len(code_ids)!=139 or len(full)!=631 or len(residual)!=460 or len(direct)!=171:
        raise ValueError('Unexpected frozen group counts')
    smoke=[];seen=set()
    for q in code_rows:
        if q['business_id'] not in seen:
            smoke.append(q);seen.add(q['business_id'])
    smoke += [q for q in code_rows if q not in smoke][:20-len(smoke)]
    copy_split(REPO/'training/splits_v1/validation', package/'smoke20', files=('rulebook.md','calendar.csv'))
    gold=read_jsonl(package/'validation_full/answers.jsonl')
    def write_rows(path, rows):
        path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
    write_rows(package/'smoke20/questions.jsonl',smoke)
    write_rows(package/'smoke20/answers.jsonl',[g for g in gold if g['id'] in {q['id'] for q in smoke}])
    write_rows(package/'baseline_predictions.jsonl',baseline)
    groups={'full631':[q['id'] for q in full], 'residual460':[q['id'] for q in residual],
            'direct171':[q['id'] for q in direct], 'baseline_code139':code_ids}
    (package/'fixed_groups.json').write_text(json.dumps(groups,indent=2),encoding='utf-8')
    filename='colab_lora_eval_a10040.ipynb' if profile=='a10040' else 'colab_lora_eval_g4.ipynb'
    (destination/filename).write_text(json.dumps(notebook(profile),ensure_ascii=False,indent=1),encoding='utf-8')
    paths=sorted(p for p in destination.rglob('*') if p.is_file())
    manifest={'profile':profile,'files':{str(p.relative_to(destination)).replace('\\','/'):{'bytes':p.stat().st_size,
                    'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths}}
    manifest['total_bytes']=sum(x['bytes'] for x in manifest['files'].values())
    (destination/'LORA_EVAL_UPLOAD_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(json.dumps({'folder':str(destination),'MiB':manifest['total_bytes']/1048576,'files':len(paths)},indent=2))
    return destination


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path)
    p.add_argument('--profile',choices=['a10040','g4_coder'],default='a10040')
    args=p.parse_args()
    build(args.output or ROOT/('drive_upload_lora_eval_'+('a10040' if args.profile=='a10040' else 'g4')+'_v1')/'khoa',args.profile)
