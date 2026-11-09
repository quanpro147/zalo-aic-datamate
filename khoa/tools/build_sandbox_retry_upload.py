"""Select only sandbox-startup abstains and build a small G4 rerun + merge package."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from evaluate import read_jsonl


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')


def main():
    old_name='codepath_v1v2_g4_20261107_031933_078932'
    old=ROOT/'results'/old_name
    full=ROOT/'codepath_v1v2';split=ROOT/'codepath_sandbox_retry23'
    baseline=ROOT/'replay_baselines'/old_name
    dest=ROOT/'drive_upload_g4_sandbox_retry23'/'khoa'
    if any(path.exists() for path in (split,baseline,dest)):
        raise FileExistsError('Generated retry split/baseline/package exists; inspect before rebuilding')
    questions=read_jsonl(full/'questions.jsonl')
    old_predictions={row['id']:row for row in read_jsonl(old/'submission.jsonl')}
    logs={q['id']:json.loads((old/'logs'/(q['id']+'.json')).read_text(encoding='utf-8')) for q in questions}
    selected=[];selection=json.loads((full/'selection.json').read_text(encoding='utf-8'))
    for index,q in enumerate(questions,1):
        log=logs[q['id']]
        if old_predictions[q['id']]['type']=='abstain' and log.get('error_stage')=='business_init' and 'clean_sales_rows' in str(log.get('error','')):
            selected.append(q)
        print(f'[{index}/{len(questions)}] inspect {q["id"]}',flush=True)
    if len(selected)!=23:raise ValueError('Expected exactly the 23 sandbox-init failures')
    ids={q['id'] for q in selected}
    split.mkdir();baseline.mkdir(parents=True)
    (split/'questions.jsonl').write_text(''.join(json.dumps(q,ensure_ascii=False)+'\n' for q in selected),encoding='utf-8')
    # Labels are only copied after the selection above is frozen.
    gold={row['id']:row for row in read_jsonl(full/'answers.jsonl')}
    (split/'answers.jsonl').write_text(''.join(json.dumps(gold[q['id']],ensure_ascii=False)+'\n' for q in selected),encoding='utf-8')
    write(split/'selection.json',[row for row in selection if row['id'] in ids])
    for name in ('rulebook.md','calendar.csv'):shutil.copy2(full/name,split/name)
    shutil.copy2(old/'submission.jsonl',baseline/'submission.jsonl')
    compact={}
    for qid,log in logs.items():
        compact[qid]={key:log[key] for key in ('id','question','path','code_only','error','error_stage','seconds','code_vote','verified','code_attempts') if key in log}
        vote=compact[qid].get('code_vote',{})
        if vote.get('selector_candidates'):
            vote['selector_candidates']=[{key:row[key] for key in ('answer','votes','member') if key in row} for row in vote['selector_candidates']]
    write(baseline/'logs_compact.json',compact)
    for name in ('public_run_snapshot.json','run_status.json'):shutil.copy2(old/name,baseline/name)
    manifest={'purpose':'Retry only infrastructure abstains; retain every old completed prediction',
        'baseline_run':old_name,'count':len(selected),'full_count':len(questions),
        'selection_uses_gold':False,'businesses':dict(Counter(q['business_id'] for q in selected)),
        'questions_sha256':sha(split/'questions.jsonl'),'full_questions_sha256':sha(full/'questions.jsonl'),
        'baseline_submission_sha256':sha(baseline/'submission.jsonl'),'baseline_logs_sha256':sha(baseline/'logs_compact.json')}
    write(split/'manifest.json',manifest)
    notebook=json.loads((ROOT/'colab_codepath_v1v2_g4.ipynb').read_text(encoding='utf-8'))
    for cell in notebook['cells']:
        text=''.join(cell['source'])
        text=text.replace("ROOT/'khoa/codepath_v1v2'", "ROOT/'khoa/codepath_sandbox_retry23'")
        text=text.replace("question_count==99", "question_count==23").replace('Cần đúng 99 câu','Cần đúng 23 câu')
        text=text.replace("manifest['predictions']==99", "manifest['predictions']==23")
        text=text.replace("'--expected_questions','99'", "'--expected_questions','23'")
        text=text.replace("'codepath_v1v2_g4_v2_'", "'sandbox_retry23_g4_'")
        text=text.replace('/content/datamate_data/codepath_v1v2','/content/datamate_data/sandbox_retry23')
        text=text.replace('đúng 99 câu','đúng 23 câu')
        anchor='    comparison=[]\n'
        if anchor in text:
            text=text.replace(anchor,"""    FULL_SPLIT=ROOT/'khoa/codepath_v1v2'
    BASELINE=ROOT/'khoa/replay_baselines/"""+old_name+"""'
    COMBINED=RUN_DIR/'combined99'
    run_logged([PROJECT_PYTHON,'khoa/tools/merge_sandbox_retry.py','--full_split',str(FULL_SPLIT),
                '--retry_split',str(SAMPLE_SPLIT),'--baseline',str(BASELINE),'--retry_run',str(RUN_DIR),
                '--out',str(COMBINED)],'merge_combined99')
    run_logged([PROJECT_PYTHON,'khoa/tools/analyze_code_vote.py','--run_dir',str(COMBINED),
                '--split_dir',str(FULL_SPLIT),'--out',str(COMBINED/'code_vote_analysis.json')],'analyze_combined99')
    print('KẾT QUẢ GHÉP 99 CÂU:',(COMBINED/'combined_summary.json').read_text(encoding='utf-8'))
    comparison=[]
""")
        cell['source']=text.splitlines(keepends=True)
        if cell['cell_type']=='code':compile(text,'sandbox-retry-notebook','exec')
    notebook['cells'][0]['source']=["# G4 — chạy lại 23 câu lỗi sandbox, ghép với 76 kết quả cũ\n",
        "K=3, 2 repair/slot, code_only, 6 worker. Ghép theo ID, không chọn theo gold; kết quả ghép là chẩn đoán hai phiên bản runtime.\n"]
    write(ROOT/'colab_sandbox_retry23_g4.ipynb',notebook)
    dest.mkdir(parents=True)
    files=('run.py','start_servers.py','stop_servers.py','warmup_servers.py','monitor_vram.py',
        'runtime_profiles.py','colab_public_workflow.py','setup_colab.py','precache.py',
        'prepare_submission.py','evaluate.py','export_debug.py','requirements.txt','requirements-gpu.txt',
        'colab_sandbox_retry23_g4.ipynb')
    for name in files:shutil.copy2(ROOT/name,dest/name)
    shutil.copytree(ROOT/'datamate',dest/'datamate',ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo'))
    for source in (full,split):shutil.copytree(source,dest/source.name)
    shutil.copytree(baseline,dest/'replay_baselines'/old_name)
    (dest/'tools').mkdir()
    for name in ('analyze_code_vote.py','merge_sandbox_retry.py'):shutil.copy2(ROOT/'tools'/name,dest/'tools'/name)
    (dest/'UPLOAD_README.txt').write_text(
        'Merge into MyDrive/ZAIC/khoa; keep existing business tables and ZAIC_assets.\n'
        'Open colab_sandbox_retry23_g4.ipynb on G4, leave RESUME_RUN_NAME empty, Run all.\n'
        'Only 23 old sandbox-init failures are rerun. The other 76 predictions remain unchanged.\n'
        'The compact baseline bundle is sufficient even if the original run logs are unavailable on Drive.\n'
        'Final full diagnostic: RUN_DIR/combined99/combined_summary.json and evaluation.json.\n',encoding='utf-8')
    hashes={path.relative_to(dest).as_posix():{'bytes':path.stat().st_size,'sha256':sha(path)} for path in dest.rglob('*') if path.is_file()}
    write(dest/'UPLOAD_MANIFEST.json',{'files':len(hashes),'bytes':sum(row['bytes'] for row in hashes.values()),'sha256':hashes})
    print(json.dumps({'folder':str(dest),'retry':len(selected),'kept':len(questions)-len(selected),
        'MiB':round(sum(row['bytes'] for row in hashes.values())/1048576,3)},ensure_ascii=False))


if __name__=='__main__':main()
