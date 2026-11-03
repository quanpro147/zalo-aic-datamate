"""Offline-only validation: train gold is read here, never by inference modules."""
import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
import json
import hashlib
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pandas as pd
from datamate.loader import load_business
from datamate.semantic import build_views
from datamate.intent_rules import parse_intent_rules
from datamate.metrics import run, NotApplicable
from datamate.helpers import Periods
from datamate.sop import classify
from evaluate import matches

def source_fingerprint():
    root=Path(__file__).resolve().parents[1]
    files=['semantic','metrics','intent_rules','rule_variants','helpers','cleaning','loader','sop']
    paths=[root/'datamate'/(name+'.py') for name in files]+[root/'evaluate.py']
    return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


CORE={'revenue','cancel','order_count','qty_sold','avg_order','customer_rank','top_k'}


def validate(split,with_gold=False):
    source_before=source_fingerprint()
    qs=[json.loads(line) for line in (split/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    gold={row['id']:row for row in map(json.loads,(split/'answers.jsonl').read_text(encoding='utf-8-sig').splitlines())} if with_gold else {}
    rules=(split/'rulebook.md').read_text(encoding='utf-8-sig')
    calendar=pd.read_csv(split/'calendar.csv')
    grouped=defaultdict(list)
    for q in qs:
        grouped[q['business_id']].append(q)
    counts=defaultdict(Counter);view_reports={};cases=[];errors=[];examples=[]
    started=time.monotonic()
    for business in sorted((split/'data').iterdir()):
        if not business.is_dir():
            continue
        try:
            tables,meta=load_business(business)
            views=build_views(tables,meta)
            view_reports[business.name]=views.report
            if views.report.get('errors'):
                errors.append({'business':business.name,'stage':'semantic','errors':views.report['errors']})
            for q in grouped[business.name]:
                cat=classify(q['question'])['category']
                groups=['all','category:'+cat]+(['core'] if cat in CORE else [])
                for group in groups:
                    counts[group]['total']+=1
                intent=parse_intent_rules(q['question'],q['as_of_date'],views,calendar)
                if intent is None:
                    continue
                for group in groups:
                    counts[group]['parsed']+=1
                pred=run(intent,views,Periods(q['as_of_date'],calendar),rules)
                applicable=not isinstance(pred,NotApplicable)
                if applicable:
                    for group in groups:
                        counts[group]['applicable']+=1
                record={'id':q['id'],'question':q['question'],'as_of_date':q['as_of_date'],'category':cat,
                        'intent':intent.to_dict(),'prediction':pred if applicable else None,
                        'not_applicable':pred.reason if not applicable else None}
                if with_gold:
                    correct=applicable and matches(pred,gold[q['id']])
                    for group in groups:
                        counts[group]['correct']+=int(correct)
                    record.update(correct=correct,gold=gold[q['id']])
                    if not correct:
                        cases.append(record)
                    elif len(examples)<200:
                        examples.append({k:record[k] for k in ('question','as_of_date','intent')})
            print(split.name,business.name,'orders',len(views.orders),'lines',len(views.lines),
                  'parsed',counts['all']['parsed'],'correct',counts['all']['correct'],flush=True)
        except Exception as exc:
            errors.append({'business':business.name,'error':f'{type(exc).__name__}: {exc}'})
            print('ERROR',business.name,str(exc),flush=True)
    report={key:{**counter,'coverage':counter['parsed']/counter['total'] if counter['total'] else 0,
                 'accuracy_parsed':counter['correct']/counter['parsed'] if with_gold and counter['parsed'] else None,
                 'accuracy_applicable':counter['correct']/counter['applicable'] if with_gold and counter['applicable'] else None}
            for key,counter in counts.items()}
    return {'source_sha256':source_before,'source_changed_during_validation':source_before!=source_fingerprint(),
            'split':split.name,'gold_read':with_gold,'wall_seconds':round(time.monotonic()-started,3),
            'metrics':report,'businesses':view_reports,'errors':errors,'mismatches':cases,
            'verified_intent_examples':examples,'question_count':len(qs)}


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--train',type=Path,default=Path('data_raw/train'))
    p.add_argument('--public',type=Path,default=Path('data_raw/public_test'))
    p.add_argument('--skip_public',action='store_true')
    a=p.parse_args()
    output=Path(__file__).resolve().parents[1]/'validation'
    output.mkdir(exist_ok=True)
    train=validate(a.train,True)
    (output/'metrics_train.json').write_text(json.dumps(train,ensure_ascii=False,indent=2),encoding='utf-8')
    print('TRAIN',json.dumps(train['metrics']['core']),flush=True)
    public=None
    if not a.skip_public:
        public=validate(a.public,False)
        (output/'metrics_public.json').write_text(json.dumps(public,ensure_ascii=False,indent=2),encoding='utf-8')
        print('PUBLIC',json.dumps(public['metrics'].get('core',{})),flush=True)
    core=train['metrics']['core']
    passed=core['coverage']>=.8 and core['accuracy_parsed']>=.95 and not train['errors'] and not train['source_changed_during_validation'] and (public is None or not public['errors'] and not public['source_changed_during_validation'])
    print('T2_ACCEPTANCE',passed,flush=True)
    return 0 if passed else 1


if __name__=='__main__':
    raise SystemExit(main())
