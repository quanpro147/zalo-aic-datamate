"""Collect intent and code in resumable chunks from one adapter server."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys
import time
import platform

from colab_lora_eval_workflow import AGENT_ARGS,check_complete,evaluation_settings,server_command
from colab_pilot_workflow import run_logged,sha256
from evaluate import read_jsonl
from stop_servers import stop


def plan(chunks):
    code=[c for c in chunks if c['mode']=='code']
    intent=[c for c in chunks if c['mode']=='intent']
    # Benchmark a balanced first 100 code questions, then interleave work.
    result=[]
    for index in range(max(len(code),len(intent))):
        if index<len(code):result.append(code[index])
        if index<len(intent):result.append(intent[index])
    return result


def data_hashes(data_dir,businesses):
    result={}
    for business in sorted(businesses):
        folder=data_dir/business
        if not folder.is_dir():raise FileNotFoundError(folder)
        for path in sorted(folder.rglob('*')):
            if path.is_file():
                digest=hashlib.sha256()
                with path.open('rb') as f:
                    for block in iter(lambda:f.read(4*1024*1024),b''):digest.update(block)
                result[path.relative_to(data_dir).as_posix()]=digest.hexdigest()
    return result


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--collection',required=True,type=Path)
    p.add_argument('--data_dir',required=True,type=Path)
    p.add_argument('--model',required=True,type=Path)
    p.add_argument('--run_dir',required=True,type=Path)
    p.add_argument('--profile',choices=['g4_coder','a10040'],default='g4_coder')
    p.add_argument('--max_session_seconds',type=int,default=21600)
    p.add_argument('--chunk_budget',type=int,default=7200)
    p.add_argument('--max_chunks',type=int,default=0,help='0 processes until session ceiling; 1 benchmarks one chunk')
    a=p.parse_args()
    if a.max_session_seconds<600 or a.chunk_budget<600 or a.max_chunks<0:p.error('Invalid budgets')
    root=Path(__file__).resolve().parent;a.run_dir.mkdir(parents=True,exist_ok=True)
    spec=json.loads((a.collection/'manifest.json').read_text(encoding='utf-8'))
    chunks=plan(spec['chunks']);profile=evaluation_settings(a.profile)
    source_names=('run.py','start_servers.py','warmup_servers.py','stop_servers.py',
                  'runtime_profiles.py','colab_collect1319_workflow.py','colab_lora_eval_workflow.py',
                  'colab_pilot_workflow.py','requirements.txt','requirements-gpu.txt')
    sources={name:sha256(root/name) for name in source_names}
    sources.update({'datamate/'+f.name:sha256(f) for f in sorted((root/'datamate').glob('*.py'))})
    receipt=json.loads((a.run_dir/'merge_receipt.json').read_text(encoding='utf-8'))
    if json.loads((a.model/'merge_complete.json').read_text(encoding='utf-8'))!=receipt:raise ValueError('Merge identity mismatch')
    businesses={q['business_id'] for c in chunks if c['mode']=='intent'
                for q in read_jsonl(a.collection/'chunks'/c['name']/'questions.jsonl')}
    versions={name:importlib.metadata.version(name) for name in ('torch','vllm','transformers','duckdb','pandas')}
    versions['python']=platform.python_version()
    snapshot={'version':'collect1319-v1','sources':sources,'profile_name':a.profile,'profile':profile,
              'agent_args':AGENT_ARGS,'chunk_budget':a.chunk_budget,'manifest_sha256':sha256(a.collection/'manifest.json'),
              'merge_receipt':receipt,'data_dir':str(a.data_dir.resolve()),
              'businesses':sorted(businesses),'data_sha256':data_hashes(a.data_dir,businesses),
              'runtime_versions':versions}
    snap=a.run_dir/'collection_snapshot.json'
    if snap.exists() and json.loads(snap.read_text(encoding='utf-8'))!=snapshot:
        raise ValueError('Source/model/data/profile changed: use a new collection run')
    snap.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2),encoding='utf-8')
    server_logs=a.run_dir/'server_logs';server_logs.mkdir(exist_ok=True)
    started=time.monotonic();completed_this_session=0
    status={'status':'running','started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}
    try:
        run_logged(server_command(root,a.model,server_logs,a.profile),a.run_dir/'start_servers.log')
        for index,chunk in enumerate(chunks,1):
            folder=a.run_dir/'chunks'/chunk['name'];folder.mkdir(parents=True,exist_ok=True)
            split=a.collection/'chunks'/chunk['name']
            for name,key in (('questions.jsonl','questions_sha256'),('rulebook.md','rulebook_sha256'),('calendar.csv','calendar_sha256')):
                if sha256(split/name)!=chunk[key]:raise ValueError('Chunk input changed: '+str(split/name))
            if (folder/'run_status.json').exists():
                check_complete(folder,chunk['questions'])
                print(f'[{index}/{len(chunks)}] already completed {chunk["name"]}',flush=True)
                continue
            if (a.max_chunks and completed_this_session>=a.max_chunks) or time.monotonic()-started>a.max_session_seconds-600:
                status['status']='partial';break
            output=folder/'working_submission.jsonl'
            cmd=[sys.executable,str(root/'run.py'),'--split_dir',str(split),'--data_dir',str(a.data_dir),
                 '--out',str(output),'--concurrency',str(profile['workers']),'--model_max_inflight',str(profile['workers']),
                 '--total_budget',str(a.chunk_budget),'--stop_on_budget',*AGENT_ARGS,
                 '--intent_only' if chunk['mode']=='intent' else '--code_only']
            if output.exists():cmd.append('--resume')
            run_logged(cmd,folder/'inference.log')
            check_complete(folder,chunk['questions'])
            completed_this_session+=1
            completed=[c for c in chunks if (a.run_dir/'chunks'/c['name']/'run_status.json').exists()]
            for mode,total in (('intent',spec['intent_questions']),('code',spec['new_code_questions'])):
                processed=sum(c['questions'] for c in completed if c['mode']==mode)
                print(f'[{processed}/{total}] {mode} collection',flush=True)
            print(f'[{index}/{len(chunks)}] completed {chunk["name"]}',flush=True)
        else:status['status']='completed'
    except BaseException as exc:
        status.update(status='failed',error=f'{type(exc).__name__}: {exc}');raise
    finally:
        try:status['cleanup']=stop(server_logs)
        finally:
            status['elapsed_this_session_seconds']=round(time.monotonic()-started,2)
            status['completed_chunks_this_session']=completed_this_session
            (a.run_dir/'collection_status.json').write_text(json.dumps(status,ensure_ascii=False,indent=2),encoding='utf-8')
            print('Collection status:',status['status'],'| resume run:',a.run_dir.name,flush=True)


if __name__=='__main__':main()
