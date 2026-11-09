"""Run offline inference, flushing every result and persisting auditable question logs."""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import time
import threading
import traceback

import pandas as pd

from datamate.agent import Agent
from datamate.llm import LocalLLM, MockLLM, ModelServerError
from datamate.loader import load_business
from datamate.profiler import Profiler
from datamate.semantic import build_views
from datamate.sandbox import Sandbox
from datamate.prompts import system_prompt
from evaluate import read_jsonl, validate_prediction

# Worker -> writer signal that the shared model service failed; distinct from any prediction.
STOP=object()


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--split_dir',required=True,type=Path); p.add_argument('--data_dir',type=Path)
    p.add_argument('--out',type=Path,default=Path('result/submission.jsonl'))
    p.add_argument('--concurrency',type=int,default=6); p.add_argument('--limit',type=int)
    p.add_argument('--resume',action='store_true'); p.add_argument('--backend',choices=['vllm','mock'],default='vllm')
    p.add_argument('--coder_url',default='http://127.0.0.1:8000/v1'); p.add_argument('--verifier_url',default='http://127.0.0.1:8001/v1')
    p.add_argument('--time_budget',type=float,default=300); p.add_argument('--max_retries',type=int,default=1,help='Code attempts = 1 + max_retries (default 2)')
    p.add_argument('--code_only',action='store_true',help='Diagnostic: bypass direct contracts and intent fast releases')
    p.add_argument('--intent_only',action='store_true',help='Collect fast intent evidence; outputs abstain placeholders, not predictions')
    p.add_argument('--stop_on_budget',action='store_true',help='Stop without placeholder answers when the batch deadline expires')
    p.add_argument('--total_budget',type=float,default=19800,help='Whole inference budget in seconds, including data loading')
    p.add_argument('--model_max_inflight',type=int,default=6,help='Maximum simultaneous requests across both models')
    p.add_argument('--no_thinking',action='store_true',help='Disable Qwen thinking at every stage (default: on)')
    p.add_argument('--repair_policy',choices=['verify','accept','fallback'],default='fallback',
                   help='verify: a repair needs its own 4B ok (v7); accept: executed repair accepted after one verify; fallback: accept + keep the reviewed answer if the repair does not run')
    p.add_argument('--first_code_thinking',action='store_true',help='Enable thinking on the first code attempt too')
    p.add_argument('--fast_disagree',choices=['release','code'],default='code',
                   help='Rule/LLM intents differ: release the selected intent (v8) or require code corroboration (M1)')
    p.add_argument('--no_zero_guard',action='store_true',help='Release code-path 0/empty answers without verifier ok')
    p.add_argument('--code_vote',action='store_true',help='Use independent code generation and execution voting; bypass plan/code verifier')
    p.add_argument('--code_vote_k',type=int,default=4,help='Independent program slots per code-path question (2..8)')
    p.add_argument('--code_vote_min',type=int,default=2,help='Votes required for a normal answer')
    p.add_argument('--code_vote_zero_min',type=int,default=3,help='Votes required for zero/empty answers')
    p.add_argument('--code_vote_strategy',choices=['sampling','prompt','hybrid','routes','chase'],default='hybrid',
                   help='routes: Pandas schema-first + SQL query-plan + decomposition; other modes retain v10 ablations')
    p.add_argument('--code_vote_min_families',type=int,default=1,
                   help='Distinct route families required in the winning answer cluster')
    p.add_argument('--no_verifier',action='store_true',help='With --code_vote, skip the 4B for intent disagreement too')
    p.add_argument('--code_vote_sequential',action='store_true',help='Generate/repair vote slots one by one (default: concurrent)')
    p.add_argument('--code_vote_repair_cap',type=float,default=90,help='Seconds allowed per vote-slot repair request')
    p.add_argument('--code_vote_fast_strict',action='store_true',
                   help='Hard fast answers need a code-vote winner (default: legacy fast release rule)')
    args=p.parse_args()
    if args.code_only and args.intent_only: p.error('--code_only and --intent_only are mutually exclusive')
    if not 10<=args.code_vote_repair_cap<=300: p.error('--code_vote_repair_cap must be in 10..300')
    started=time.monotonic()
    deadline=started+args.total_budget
    if args.concurrency<1 or args.model_max_inflight<1 or not 0<=args.max_retries<=5: p.error('concurrency/inflight >= 1 and 0 <= max_retries <= 5 required')
    if not 2<=args.code_vote_k<=8: p.error('--code_vote_k must be in 2..8')
    if not 1<=args.code_vote_min<=args.code_vote_k or not 1<=args.code_vote_zero_min<=args.code_vote_k:
        p.error('vote thresholds must be in 1..code_vote_k')
    if not 1<=args.code_vote_min_families<=args.code_vote_k:
        p.error('--code_vote_min_families must be in 1..code_vote_k')
    if args.no_verifier and not args.code_vote: p.error('--no_verifier requires --code_vote')
    split=args.split_dir; data=args.data_dir or split/'data'
    # Deliberately never read answers.jsonl in inference.
    questions=read_jsonl(split/'questions.jsonl')
    if len({q['id'] for q in questions}) != len(questions): raise ValueError('Duplicate question IDs')
    if args.limit is not None: questions=questions[:args.limit]
    rulebook=(split/'rulebook.md').read_text(encoding='utf-8-sig')
    calendar=pd.read_csv(split/'calendar.csv')
    args.out.parent.mkdir(parents=True,exist_ok=True)
    logs=args.out.parent/'logs'; logs.mkdir(exist_ok=True)
    done=set()
    metadata_path=args.out.with_suffix(args.out.suffix+'.run.json')
    metadata={
        'split':str(split.resolve()), 'data_dir':str(data.resolve()), 'backend':args.backend,
        'concurrency':args.concurrency,
        'model_max_inflight':args.model_max_inflight,
        'thinking':args.backend=='vllm' and not args.no_thinking,
        'coder_url':args.coder_url,'verifier_url':args.verifier_url,
        'max_retries':args.max_retries,'time_budget':args.time_budget,'total_budget':args.total_budget,'code_only':args.code_only,
        'agent_config':{'repair_policy':args.repair_policy,'first_code_thinking':args.first_code_thinking,
            'fast_disagree':args.fast_disagree,'zero_guard':not args.no_zero_guard,
            'code_vote':args.code_vote,'code_vote_k':args.code_vote_k,'code_vote_min':args.code_vote_min,
            'code_vote_zero_min':args.code_vote_zero_min,'code_vote_strategy':args.code_vote_strategy,
            'code_vote_min_families':args.code_vote_min_families,'no_verifier':args.no_verifier,
            'code_vote_parallel':not args.code_vote_sequential,'code_vote_repair_cap':args.code_vote_repair_cap,
            'code_vote_fast_strict':args.code_vote_fast_strict},
        'inputs':{name:hashlib.sha256((split/name).read_bytes()).hexdigest()
                  for name in ['questions.jsonl','rulebook.md','calendar.csv']}}
    if args.intent_only:metadata['intent_only']=True
    if args.stop_on_budget:metadata['stop_on_budget']=True
    if args.resume and args.out.exists():
        if not metadata_path.exists() or json.loads(metadata_path.read_text(encoding='utf-8'))!=metadata:
            raise ValueError('Resume configuration/input mismatch. Use a new --out for another run.')
        # A crash may leave one partial last line. Preserve complete records only.
        raw=args.out.read_bytes(); rows=raw.splitlines(keepends=True); valid=[]
        for i,line in enumerate(rows):
            try:
                row=json.loads(line)
            except ValueError:
                if i!=len(rows)-1 or line.endswith(b'\n'): raise
                break
            if not validate_prediction(row): raise ValueError('Invalid resumed row')
            if row['id'] in done: raise ValueError('Duplicate resumed ID')
            done.add(row['id']); valid.append(json.dumps(row,ensure_ascii=False)+'\n')
        args.out.write_text(''.join(valid),encoding='utf-8')
    metadata_path.write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
    (args.out.parent/'system_prompt.txt').write_text(system_prompt(rulebook),encoding='utf-8')
    groups=defaultdict(list)
    for q in questions:
        if q['id'] not in done: groups[q['business_id']].append(q)
    llm=MockLLM() if args.backend=='mock' else LocalLLM(args.coder_url,args.verifier_url,thinking=not args.no_thinking,
                                                        max_inflight=args.model_max_inflight,verifier_enabled=not args.no_verifier)
    stop=threading.Event()
    if args.backend=='vllm':
        try: llm.check_ready()
        except ModelServerError as exc:
            (args.out.parent/'run_failure.json').write_text(json.dumps({'stage':'preflight','error':str(exc)},indent=2),encoding='utf-8')
            raise
    def failure(q,stage,exc,begin):
        return {'question':q,'error':f'{type(exc).__name__}: {exc}','error_stage':stage,
                'traceback':traceback.format_exc()[-4000:],'seconds':round(time.monotonic()-begin,3)}
    def business_job(business, batch):
        sandbox=None
        try:
            if stop.is_set(): return
            if time.monotonic()>=deadline:
                for q in batch:
                    if args.stop_on_budget:
                        stop.set()
                        yield q,STOP,{'question':q,'seconds':0,'error':'global time budget exhausted',
                                      'error_stage':'deadline','infrastructure_error':True}
                        return
                    yield q,{'type':'abstain'},{'question':q,'seconds':0,'reason':'global time budget exhausted'}
                return
            begin=time.monotonic()
            try:
                business_path=(data/business).resolve()
                if business_path.parent != data.resolve(): raise ValueError('Invalid business path')
                tables,meta=load_business(business_path)
                views=build_views(tables,meta)
                profiler=Profiler.cached(business_path,tables,meta)
                sandbox=Sandbox(business_path,calendar,rulebook)
                agent=Agent(llm,profiler,sandbox,rulebook,calendar,args.max_retries,args.time_budget,views=views,
                            repair_policy=args.repair_policy,first_code_thinking=args.first_code_thinking,
                            fast_disagree=args.fast_disagree,zero_guard=not args.no_zero_guard,
                            code_vote=args.code_vote,code_vote_k=args.code_vote_k,
                            code_vote_min=args.code_vote_min,code_vote_zero_min=args.code_vote_zero_min,
                            code_vote_strategy=args.code_vote_strategy,
                            code_vote_min_families=args.code_vote_min_families,no_verifier=args.no_verifier,
                            code_vote_parallel=not args.code_vote_sequential,
                            code_vote_repair_cap=args.code_vote_repair_cap,
                            code_vote_fast_strict=args.code_vote_fast_strict,code_only=args.code_only,intent_only=args.intent_only)
            except ModelServerError as exc:
                stop.set(); yield batch[0],STOP,{**failure(batch[0],'business_init',exc,begin),'infrastructure_error':True}
                return
            except Exception as exc:
                # Without tables/agent no question of this business can run; say so per question.
                log=failure(None,'business_init',exc,begin)
                for q in batch: yield q,{'type':'abstain'},{**log,'question':q}
                return
            for q in batch:
                if stop.is_set(): return
                left=deadline-time.monotonic()
                if left<=1:
                    if args.stop_on_budget:
                        stop.set()
                        yield q,STOP,{'question':q,'seconds':0,'error':'global time budget exhausted',
                                      'error_stage':'deadline','infrastructure_error':True}
                        return
                    yield q,{'type':'abstain'},{'question':q,'seconds':0,'reason':'global time budget exhausted'}
                    continue
                begin=time.monotonic()
                try:
                    agent.time_budget=min(args.time_budget,left)
                    result,log=agent.solve(q)
                    if log.get('infrastructure_error'):
                        stop.set()
                        yield q,STOP,log
                        return
                    if not isinstance(result,dict) or not validate_prediction(result):
                        log['invalid_prediction']=repr(result)[:500]; result={'type':'abstain'}; log['format_error']=True
                except ModelServerError as exc:
                    stop.set(); yield q,STOP,{**failure(q,'question',exc,begin),'infrastructure_error':True}
                    return
                except Exception as exc:
                    # One failed question never turns the rest of its business into abstains.
                    result,log={'type':'abstain'},failure(q,'question',exc,begin)
                yield q,result,log
        finally:
            if sandbox: sandbox.close()
    # Main writer owns the output stream; workers push completed questions immediately.
    import queue
    completed=queue.Queue()
    def worker(business,batch):
        for item in business_job(business,batch): completed.put(item)
    remaining=sum(map(len,groups.values()))
    fatal=None
    question_errors=0
    business_init_errors=0
    with args.out.open('a' if args.resume else 'w',encoding='utf-8') as output, ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures=[pool.submit(worker,b,batch) for b,batch in sorted(groups.items())]
        while remaining:
            try: q,result,log=completed.get(timeout=1)
            except queue.Empty:
                if all(f.done() for f in futures):
                    for future in futures: future.result()
                    raise RuntimeError(f'Workers exited with {remaining} results missing')
                continue
            if q['id'] in done: continue
            question_errors+=bool(log.get('error'))
            business_init_errors+=log.get('error_stage')=='business_init'
            row={'id':q['id'],**result} if result is not STOP else None
            log.update(id=q['id'])
            if row is not None: log['final']=row
            # Hash only the path component; IDs never affect solving logic.
            fname=q['id'] if all(c.isalnum() or c in '_-' for c in q['id']) else hashlib.sha256(q['id'].encode()).hexdigest()
            (logs/(fname+'.json')).write_text(json.dumps(log,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
            if result is STOP:
                fatal={'stage':'inference','id':q['id'],'error':log.get('error'),
                       'completed':len(done),'remaining':remaining,'seconds':args.total_budget-(deadline-time.monotonic())}
                (args.out.parent/'run_failure.json').write_text(json.dumps(fatal,ensure_ascii=False,indent=2),encoding='utf-8')
                stop.set()
                for future in futures: future.cancel()
                break
            output.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+'\n'); output.flush(); os.fsync(output.fileno())
            done.add(q['id']); remaining-=1
            print(f'[{len(done)}/{len(questions)}]',q['id'],row['type'],f"{log.get('seconds',0):.1f}s",flush=True)
        if fatal is None:
            for future in futures: future.result()
    if fatal: raise ModelServerError(f"Batch stopped after shared model failure: {fatal['error']}")
    (args.out.parent/'run_status.json').write_text(json.dumps({'status':'completed_with_errors' if question_errors else 'completed',
        'wall_seconds':round(time.monotonic()-started,3),'questions_written':len(done),
        'question_errors':question_errors,'business_init_errors':business_init_errors,
        'concurrency':args.concurrency,'model_max_inflight':args.model_max_inflight},indent=2),encoding='utf-8')


if __name__=='__main__': main()
