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
from datamate.operational_metrics import propose as propose_operational
from datamate.candidate_metrics import propose_all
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
    groups=defaultdict(list)
    for q in questions: groups[q['business_id']].append(q)
    results=[]; rejections=Counter(); errors=[]
    for business,items in groups.items():
        try:
            tables,meta=load_business(args.data_dir/business); views=build_views(tables,meta)
            for q in items:
                try:
                    candidate,declines=propose_all(q,views,tables,rulebook,calendar,meta.get('readme',''))
                    rejections.update(x['route']+': '+x['reason'] for x in declines)
                except InsufficientEvidence as exc:
                    rejections[str(exc)]+=1; continue
                if candidate is not None:
                    answer,evidence=candidate
                    row={'id':q['id'],'business_id':business,'answer':answer,'evidence':evidence}
                    results.append(row)
            print(f'{business}: {len(items)} questions audited; {len(results)} cumulative candidates',flush=True)
        except Exception as exc:
            errors.append({'business':business,'error':f'{type(exc).__name__}: {exc}'})
    # Labels are opened only after every candidate has been constructed.
    gold={row['id']:row for row in read_jsonl(args.answers)} if args.answers else {}
    if gold:
        for row in results: row['correct']=matches(row['answer'],gold[row['id']])
    report={'questions':len(questions),'businesses':len(groups),'candidates':results,
            'counts':dict(Counter(x['evidence']['metric'] for x in results)),
            'rejections':dict(rejections),'business_errors':errors,'gold_read':bool(gold)}
    if gold:
        report['correct']=sum(x['correct'] for x in results);report['wrong']=sum(not x['correct'] for x in results)
        report['output_types']=dict(Counter(x['type'] for x in gold.values()))
        report['by_output_type']={typ:{'questions':sum(x['type']==typ for x in gold.values()),
            'covered':sum(gold[x['id']]['type']==typ for x in results),
            'correct':sum(x['correct'] and gold[x['id']]['type']==typ for x in results)}
            for typ in report['output_types']}
        report['by_metric']={metric:{'correct':sum(x['correct'] for x in results if x['evidence']['metric']==metric),
                                    'wrong':sum(not x['correct'] for x in results if x['evidence']['metric']==metric)}
                             for metric in report['counts']}
    if args.out.exists(): raise FileExistsError(args.out)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('candidates','rejections')},ensure_ascii=False,indent=2))


if __name__=='__main__': main()
