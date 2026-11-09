"""Public inference diagnostics only; no labels or predicted leaderboard score."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from evaluate import read_jsonl


def summarize(run_dir,expected=1000,require_coder_only=False):
    predictions=read_jsonl(run_dir/'submission.jsonl')
    if len(predictions)!=expected or len({row['id'] for row in predictions})!=expected:
        raise ValueError('Submission count/ID mismatch')
    paths=Counter();roles=Counter();stages=Counter();errors=[];budget=0
    for index,row in enumerate(predictions,1):
        log=json.loads((run_dir/'logs'/(row['id']+'.json')).read_text(encoding='utf-8'))
        paths[log.get('path','before_agent')]+=1
        if log.get('error'):errors.append({'id':row['id'],'stage':log.get('error_stage') or log.get('error_phase'),'error':log['error']})
        budget+=log.get('reason')=='global time budget exhausted'
        for event in log.get('events',[]):
            if event.get('role'):roles[event['role']]+=1;stages[event['stage']]+=1
        if index%100==0 or index==expected:print(f'[{index}/{expected}] Summarized public logs',flush=True)
    pids=json.loads((run_dir/'server_logs/pids.json').read_text())
    report={'questions':expected,'paths':dict(paths),'prediction_types':dict(Counter(x['type'] for x in predictions)),
        'model_calls_by_role':dict(roles),'model_calls_by_stage':dict(stages),'owned_process_roles':list(pids),
        'question_errors':errors,'global_budget_abstains':budget,'gold_read':False,
        'score':'Unknown; submit submission.jsonl for official public scoring'}
    (run_dir/'public_summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if require_coder_only and (roles.get('verifier',0) or 'verifier' in pids):
        raise ValueError('Unexpected verifier call/process in coder-only run; see public_summary.json')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--run_dir',type=Path,required=True)
    parser.add_argument('--expected',type=int,default=1000);parser.add_argument('--require_coder_only',action='store_true')
    summarize(**vars(parser.parse_args()))
