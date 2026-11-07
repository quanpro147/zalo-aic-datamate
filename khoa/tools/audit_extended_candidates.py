"""Read-only offline audit of extended metric candidates; no model, no submissions.

With --answers evaluates candidates after generation. Omit it for unlabeled public data.
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import sys
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from datamate.loader import load_business
from datamate.semantic import build_views
from datamate.extended_metrics import propose,InsufficientEvidence
from evaluate import matches,read_jsonl


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--split_dir',type=Path,required=True)
    p.add_argument('--data_dir',type=Path,required=True)
    p.add_argument('--answers',type=Path)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    questions=read_jsonl(args.split_dir/'questions.jsonl')
    rulebook=(args.split_dir/'rulebook.md').read_text(encoding='utf-8-sig')
    calendar=pd.read_csv(args.split_dir/'calendar.csv')
    gold={row['id']:row for row in read_jsonl(args.answers)} if args.answers else {}
    groups=defaultdict(list)
    for q in questions: groups[q['business_id']].append(q)
    results=[]; rejections=Counter(); errors=[]
    for business,items in groups.items():
        try:
            tables,meta=load_business(args.data_dir/business); views=build_views(tables,meta)
            for q in items:
                try: candidate=propose(q,views,tables,rulebook,calendar)
                except InsufficientEvidence as exc:
                    rejections[str(exc)]+=1; continue
                if candidate is not None:
                    answer,evidence=candidate
                    row={'id':q['id'],'business_id':business,'answer':answer,'evidence':evidence}
                    if gold: row['correct']=matches(answer,gold[q['id']])
                    results.append(row)
        except Exception as exc:
            errors.append({'business':business,'error':f'{type(exc).__name__}: {exc}'})
    report={'questions':len(questions),'businesses':len(groups),'candidates':results,
            'counts':dict(Counter(x['evidence']['metric'] for x in results)),
            'rejections':dict(rejections),'business_errors':errors,'gold_read':bool(gold)}
    if gold: report['correct']=sum(x['correct'] for x in results);report['wrong']=sum(not x['correct'] for x in results)
    if args.out.exists(): raise FileExistsError(args.out)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('candidates','rejections')},ensure_ascii=False,indent=2))


if __name__=='__main__': main()
