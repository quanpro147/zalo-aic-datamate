"""Persist a portable debug bundle without business data, weights, or credentials."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import zipfile
import statistics
import math
from collections import Counter


def command_output(command):
    try:
        result=subprocess.run(command,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=30)
        return {'returncode':result.returncode,'stdout':result.stdout,'stderr':result.stderr}
    except (OSError,subprocess.TimeoutExpired) as exc:
        return {'error':str(exc)}


def parsed_verify_reviews(logs):
    """Extract every verifier response, including candidates later rejected/repaired."""
    reviews=[]
    for log in logs:
        for event in log.get('events',[]):
            if event.get('stage')!='verify' or not isinstance(event.get('response'),str): continue
            try: value=json.loads(event['response'])
            except ValueError: continue
            if isinstance(value,dict): reviews.append(value)
    return reviews


def export_bundle(run_dir, split_dir=None, server_logs=None, model_dirs=(), collect_environment=True):
    run_dir=Path(run_dir).resolve(); run_dir.mkdir(parents=True,exist_ok=True)
    source=Path(__file__).resolve().parent
    report={'created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'python':sys.version,'executable':sys.executable,'platform':platform.platform(),'run_dir':str(run_dir),
            'git_commit':command_output(['git','-C',str(source),'rev-parse','HEAD']),
            'git_status':command_output(['git','-C',str(source),'status','--short'])}
    if collect_environment:
        report['pip_freeze']=command_output([sys.executable,'-m','pip','freeze'])
        report['gpu']=command_output(['nvidia-smi'])
    models=[]
    for directory in model_dirs:
        directory=Path(directory)
        entry={'path':str(directory),'files':{}}
        for name in ['config.json','generation_config.json','tokenizer_config.json']:
            path=directory/name
            if path.exists():
                entry['files'][name]={'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                                      'text':path.read_text(encoding='utf-8')}
        revision=directory/'.cache/huggingface/download/config.json.metadata'
        if revision.exists(): entry['download_metadata']=revision.read_text(encoding='utf-8')
        staged=directory/'.zaic_revision'
        if staged.exists(): entry['staged_revision']=staged.read_text(encoding='utf-8')
        models.append(entry)
    report['models']=models
    logs=[]; broken=[]
    for path in sorted((run_dir/'logs').glob('*.json')):
        try: logs.append(json.loads(path.read_text(encoding='utf-8')))
        except (ValueError,OSError) as exc: broken.append({'path':path.name,'error':str(exc)})
    summary={'questions_logged':len(logs),'final_types':dict(Counter(x.get('final',{}).get('type','missing') for x in logs)),
             'infrastructure_failures':sum(bool(x.get('infrastructure_error')) for x in logs),
             'question_errors':dict(Counter(x['error'] for x in logs if x.get('error'))),
             'execution_errors':dict(Counter(e['error'] for x in logs for e in x.get('events',[]) if e.get('error') and e.get('stage','').startswith('execute'))),
             'model_call_errors':dict(Counter(e['error'] for x in logs for e in x.get('events',[]) if e.get('error') and e.get('role'))),
             'seconds_total':sum(x.get('seconds',0) for x in logs),'broken_logs':broken,
             'note':'Question seconds overlap across workers; this is not wall-clock duration.'}
    summary['paths']=dict(Counter(x.get('path','missing') for x in logs))
    summary['intent_rejections']=dict(Counter(error for x in logs for errors in x.get('intent_validation',{}).values() for error in errors))
    summary['accepted_code_attempts']=dict(Counter(str(c.get('attempt','unknown')) for x in logs for c in x.get('code_candidates',[])))
    summary['generation_timeouts']=sum(len(x.get('generation_errors',[])) for x in logs)
    summary['compute_plans']=dict(Counter((x.get('compute_plan') or {}).get('status','missing') for x in logs))
    summary['primitive_calls']=dict(Counter(
        f"{audit.get('primitive_id') or audit.get('tool','unknown')}:{audit.get('status','unknown')}"
        for x in logs for event in x.get('events',[]) if event.get('stage')=='execute'
        for audit in event.get('tool_audit',[])))
    summary['evidence_claims']=dict(Counter(
        claim.get('status','missing') for x in logs for event in x.get('events',[])
        if event.get('stage')=='execute' for claim in (event.get('evidence_bundle') or {}).get('claims',[])))
    reviews=parsed_verify_reviews(logs)
    summary['verifier_claim_checks']=dict(Counter(
        check.get('status','missing') for review in reviews for check in review.get('claim_checks',[])))
    summary['verifier_verdicts']=dict(Counter(review.get('verdict','missing') for review in reviews))
    summary['plan_notes']={
        'validated_plans':summary['compute_plans'].get('validated',0),
        'unavailable_plans':summary['compute_plans'].get('unavailable',0),
        'warning':'These are coverage/contract counters, not correctness or accuracy metrics.'}
    stages={}
    for log in logs:
        for event in log.get('events',[]):
            if not event.get('role'): continue
            item=stages.setdefault(event['stage'],{'seconds':[],'prompt_tokens':0,'completion_tokens':0})
            item['seconds'].append(event.get('seconds',0))
            usage=(event.get('llm_info') or {}).get('usage') or {}
            for key in ('prompt_tokens','completion_tokens'): item[key]+=usage.get(key,0)
    summary['stage_performance']={name:{'calls':len(item['seconds']),
        'latency_p50':round(statistics.median(item['seconds']),3),
        'latency_p95':round(sorted(item['seconds'])[max(0,math.ceil(.95*len(item['seconds']))-1)],3),
        'prompt_tokens':item['prompt_tokens'],'completion_tokens':item['completion_tokens']}
        for name,item in stages.items()}
    (run_dir/'environment.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    (run_dir/'debug_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    archive=run_dir/'debug_bundle.zip'
    temp=run_dir/'debug_bundle.zip.tmp'
    with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_DEFLATED) as bundle:
        def add(path,name):
            if path.is_file(): bundle.write(path,name)
        for path in sorted(run_dir.rglob('*')):
            relative=path.relative_to(run_dir)
            if any(part.startswith('.') or part=='__pycache__' for part in relative.parts): continue
            if path.name in {'debug_bundle.zip','debug_bundle.zip.tmp'}: continue
            # Only run diagnostics; never recursively include arbitrary large artifacts.
            if path.suffix.lower() in {'.json','.jsonl','.log','.txt','.md'}: add(path,'run/'+relative.as_posix())
        for path in sorted(source.rglob('*')):
            relative=path.relative_to(source)
            if any(part.startswith('.') or part.startswith('drive_upload') or part in {'results','server_logs','__pycache__'} for part in relative.parts): continue
            if path.suffix.lower() in {'.py','.sh','.md','.txt','.ipynb'}: add(path,'source/'+relative.as_posix())
        if split_dir:
            for name in ['questions.jsonl','rulebook.md','calendar.csv']:
                add(Path(split_dir)/name,'split/'+name)
        if server_logs and Path(server_logs).resolve()!=run_dir/'server_logs':
            for path in Path(server_logs).glob('*'):
                if path.suffix in {'.log','.json','.jsonl'}: add(path,'server_logs/'+path.name)
    temp.replace(archive)
    return archive


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--run_dir',required=True,type=Path)
    p.add_argument('--split_dir',type=Path); p.add_argument('--server_logs',type=Path)
    p.add_argument('--model_dirs',nargs='*',default=[])
    a=p.parse_args(); print(export_bundle(a.run_dir,a.split_dir,a.server_logs,a.model_dirs))
