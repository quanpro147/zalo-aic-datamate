"""Recompute current deterministic fast path using archived model replies; no new LLM calls.

Only a current rule/archived-model intent agreement with path=fast can be released.
With --contracts, audited direct deterministic contracts take precedence.
Incomplete, hard/code paths, changed question wording and unavailable replies abstain.
Never reads answers or generates code. The result is not a fresh model inference.
"""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import sys
import time

import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from datamate.agent import Agent
from datamate.loader import load_business
from datamate.profiler import Profiler
from datamate.semantic import build_views
from datamate.shorthand import expand_shorthand
from datamate.sop import classify
from evaluate import read_jsonl, validate_prediction
from prepare_submission import prepare


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--split_dir',type=Path,required=True)
    p.add_argument('--data_dir',type=Path,required=True)
    p.add_argument('--old_run',type=Path,required=True)
    p.add_argument('--out_dir',type=Path,required=True)
    p.add_argument('--contracts',action='store_true',help='Prefer current audited deterministic contracts before archived-intent agreement')
    args=p.parse_args()
    if args.out_dir.exists(): raise FileExistsError(args.out_dir)
    metadata=json.loads((args.old_run/'working_submission.jsonl.run.json').read_text(encoding='utf-8'))
    for name,digest in metadata['inputs'].items():
        if sha(args.split_dir/name)!=digest: raise ValueError('Input hash differs from recorded run: '+name)
    questions=read_jsonl(args.split_dir/'questions.jsonl')
    if len(questions)!=1000: raise ValueError('Expected public1000')
    logs={path.stem:json.loads(path.read_text(encoding='utf-8')) for path in (args.old_run/'logs').glob('*.json')}
    if set(logs)!={q['id'] for q in questions}: raise ValueError('Archived logs do not match public IDs')
    rulebook=(args.split_dir/'rulebook.md').read_text(encoding='utf-8-sig')
    calendar=pd.read_csv(args.split_dir/'calendar.csv')
    original={row['id']:row for row in read_jsonl(args.old_run/'submission.jsonl')}
    groups=defaultdict(list)
    for question in questions: groups[question['business_id']].append(question)
    predictions={}; audit=[]; statuses=Counter(); errors=[]
    for business,items in groups.items():
        tables,meta=load_business(args.data_dir/business)
        views=build_views(tables,meta)
        profiler=Profiler.cached(args.data_dir/business,tables,meta)
        agent=Agent(None,profiler,None,rulebook,calendar,views=views,code_vote=True,
                    fast_disagree='code',zero_guard=True,time_budget=300)
        agent._code_path=lambda *a,**k: {'type':'abstain','reason':'No code in offline replay'}
        for q in items:
            qid=q['id']; old=logs[qid]; result={'type':'abstain'}
            record={'id':qid,'business_id':business,'original_path':old.get('path')}
            try:
                old_question=old.get('question') or {}
                if any(old_question.get(k)!=q.get(k) for k in ('question','as_of_date','business_id')):
                    raise ValueError('archived_question_mismatch')
                if args.contracts:
                    from datamate.candidate_metrics import propose_all
                    expanded={**q,'question':expand_shorthand(q['question'])}
                    contract,declines=propose_all(expanded,views,tables,rulebook,calendar,meta.get('readme',''))
                    if declines:record['contract_rejections']=declines
                    if contract is not None and contract[1].get('release_direct'):
                        answer,evidence=contract
                        if not validate_prediction(answer):raise ValueError('Invalid deterministic contract prediction')
                        record.update(status='contract',evidence=evidence,
                            old_answer={k:v for k,v in original[qid].items() if k!='id'})
                        predictions[qid]={'id':qid,**answer}
                        statuses['contract']+=1;audit.append(record)
                        continue
                if expand_shorthand(q['question'])!=q['question']:
                    raise ValueError('question_expansion_requires_new_model_reply')
                events=old.get('events') or []
                archived={}
                for stage in ('normalize','intent'):
                    event=next((x for x in events if x.get('stage')==stage and not x.get('error') and x.get('response')),None)
                    if event: archived[stage]=event
                if 'intent' not in archived: raise ValueError('no_archived_intent_response')
                log={'question':q,'events':[],'path':'code','intent_rules':None,'intent_llm':None}
                def call(stage,payload,role='coder',**kwargs):
                    if stage not in archived: raise TimeoutError('No archived response for '+stage)
                    event=archived[stage]
                    log['events'].append({'stage':stage,'role':role,'llm_info':event.get('llm_info')})
                    return event['response']
                candidate=agent._fast_path(q,classify(q['question']),call,log,time.monotonic())
                if (candidate is not None and candidate.get('type')!='abstain' and log.get('path')=='fast'
                        and log.get('intent_choice')=='agreement' and validate_prediction(candidate)):
                    result=candidate; record['status']='released'; record['evidence']=log.get('fast_evidence')
                    record['intent']=log.get('selected_intent')
                    record['old_answer']={k:v for k,v in original[qid].items() if k!='id'}
                else:
                    record['status']='abstain'; record['reason']=log.get('fast_fallback') or log.get('intent_choice') or log.get('path')
            except (ValueError,KeyError,TypeError) as exc:
                record['status']='abstain';record['reason']=str(exc)
            except Exception as exc:
                record['status']='abstain';record['reason']=f'{type(exc).__name__}: {exc}'
                errors.append({'id':qid,'error':record['reason']})
            predictions[qid]={'id':qid,**result};statuses[record['status']]+=1;audit.append(record)
        print(f'{business}: {len(items)} questions; released so far {statuses["released"]}',flush=True)
    args.out_dir.mkdir(parents=True)
    working=args.out_dir/'working_submission.jsonl'
    working.write_text(''.join(json.dumps(predictions[q['id']],ensure_ascii=False,allow_nan=False)+'\n'
                               for q in questions),encoding='utf-8')
    receipt=prepare(args.split_dir/'questions.jsonl',working,args.out_dir/'submission.jsonl',1000)
    policy=('current audited deterministic contracts first; otherwise current fast calculation with archived normalize/intent agreement; no new models or code' if args.contracts else
        'current fast calculation; replay archived normalize/intent replies; release only fast intent agreement; no 4B or code')
    (args.out_dir/'audit.json').write_text(json.dumps({'policy':policy,
        'source_run':str(args.old_run),'source_submission_sha256':sha(args.old_run/'submission.jsonl'),
        'input_hashes':metadata['inputs'],
        'runtime_source_hashes':{f.name:sha(f) for f in sorted((ROOT/'datamate').glob('*.py'))},
        'gold_read':False,'new_model_calls':False,
        'counts':dict(statuses),'errors':errors,'rows':audit},ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'counts':dict(statuses),'errors':len(errors),'submission':receipt},ensure_ascii=False,indent=2))


if __name__=='__main__': main()
