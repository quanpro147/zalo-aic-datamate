"""Exercise deterministic contracts through Agent.solve; every model call fails.

Labels are read only after every selected prediction has been generated. This is
a CPU regression audit, not a complete model benchmark or a held-out evaluation.
"""
import argparse
import json
from pathlib import Path
import sys
from collections import defaultdict
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.agent import Agent
from datamate.candidate_metrics import propose_all
from datamate.llm import LocalLLM
from datamate.loader import load_business
from datamate.profiler import Profiler
from datamate.semantic import build_views
from evaluate import matches,read_jsonl


class NoModel(LocalLLM):
    def complete(self,*args,**kwargs):raise AssertionError('Deterministic contract unexpectedly called a model')
    def complete_n(self,*args,**kwargs):raise AssertionError('Deterministic contract unexpectedly called a model')


def main():
    parser=argparse.ArgumentParser()
    for name in ('split_dir','data_dir','answers','out'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists():raise FileExistsError(args.out)
    rules=(args.split_dir/'rulebook.md').read_text(encoding='utf-8-sig');calendar=pd.read_csv(args.split_dir/'calendar.csv')
    groups=defaultdict(list)
    for q in read_jsonl(args.split_dir/'questions.jsonl'):groups[q['business_id']].append(q)
    rows=[]
    for biz,questions in groups.items():
        tables,meta=load_business(args.data_dir/biz);views=build_views(tables,meta)
        agent=Agent(NoModel(),Profiler(tables,meta),None,rules,calendar,views=views,
            code_vote=True,code_vote_k=3,code_vote_strategy='chase',max_retries=2)
        for q in questions:
            candidate,_=propose_all(q,views,tables,rules,calendar,meta.get('readme',''))
            if candidate is None or not candidate[1].get('release_direct'):continue
            prediction,log=agent.solve(q)
            rows.append({'id':q['id'],'business_id':biz,'prediction':prediction,'path':log['path'],
                'metric':candidate[1]['metric'],'llm_events':len(log['events']),'error':log.get('error')})
        print(f'{biz}: {len(rows)} cumulative direct predictions',flush=True)
    gold={x['id']:x for x in read_jsonl(args.answers)}
    for row in rows:row['correct']=matches(row['prediction'],gold[row['id']])
    report={'scope':'Agent.solve with every model call prohibited; training/development audit',
        'selected':len(rows),'correct':sum(x['correct'] for x in rows),
        'wrong':sum(not x['correct'] for x in rows),'model_events':sum(x['llm_events'] for x in rows),
        'results':rows}
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='results'},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
