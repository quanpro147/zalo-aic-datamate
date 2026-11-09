"""Build auditable experimental SFT records from the TRAIN partition only."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
REPO=ROOT.parent
sys.path.insert(0,str(ROOT))
from datamate.contracts import contract_instruction
from datamate.grounding import ground_intent
from datamate.helpers import Periods
from datamate.intent_guard import intent_errors
from datamate.intent_rules import parse_intent_rules, supported_question
from datamate.loader import load_business
from datamate.metrics import NotApplicable, run as metric_run
from datamate.profiler import Profiler
from datamate.prompts import TASKS, INTENT_EXAMPLES
from datamate.semantic import build_views
from datamate.sop import parse_time_expr
from evaluate import matches,read_jsonl


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path,rows):
    path.write_text(''.join(json.dumps(r,ensure_ascii=False,allow_nan=False)+'\n' for r in rows),encoding='utf-8')


def build(out, data_dir):
    if out.exists(): raise FileExistsError(out)
    split=REPO/'training/splits_v1/train'
    questions=read_jsonl(split/'questions.jsonl')
    gold={r['id']:r for r in read_jsonl(split/'answers.jsonl')}
    train_ids={q['id'] for q in questions}
    for name in ('validation','test'):
        if train_ids & {q['id'] for q in read_jsonl(REPO/'training/splits_v1'/name/'questions.jsonl')}:
            raise ValueError('Train/holdout question overlap')
    old=read_jsonl(REPO/'training/pilot_records_v1/replay/sft_replayed.jsonl')
    if any(r['source_id'] not in train_ids for r in old): raise ValueError('SFT source outside train')
    rulebook=(split/'rulebook.md').read_text(encoding='utf-8-sig')
    calendar=pd.read_csv(split/'calendar.csv')
    grouped=defaultdict(list)
    for q in questions: grouped[q['business_id']].append(q)
    proposed=[]; rejects=Counter(); count=0
    for business,batch in sorted(grouped.items()):
        tables,meta=load_business(data_dir/business)
        views=build_views(tables,meta)
        profiler=Profiler(tables,meta)
        for q in batch:
            count+=1
            try:
                if gold[q['id']]['type']=='unanswerable' or not supported_question(q['question']):
                    rejects['unanswerable_or_unsupported']+=1;continue
                intent=parse_intent_rules(q['question'],q['as_of_date'],views,calendar)
                if intent is None: rejects['no_rule_intent']+=1;continue
                grounded=ground_intent(intent,views,q['question'],q['as_of_date'],calendar)
                if intent_errors(grounded,q['question'],q['as_of_date'],calendar):
                    rejects['intent_guard']+=1;continue
                answer=metric_run(grounded,views,Periods(q['as_of_date'],calendar),rulebook)
                if isinstance(answer,NotApplicable) or not matches(answer,gold[q['id']]):
                    rejects['metric_mismatch_or_unsupported']+=1;continue
                context=json.dumps({'question':q['question'],'as_of_date':q['as_of_date'],
                    'time_hints':parse_time_expr(q['question'],q['as_of_date'],calendar),
                    'semantic':views.context(),'mentions':profiler.find_mentions(q['question'])},ensure_ascii=False,default=str)
                payload={'question':q['question'],'as_of_date':q['as_of_date']}
                system='RUNTIME RULEBOOK:\n'+rulebook+'\nInterpret intent only; no final answer.\n'+contract_instruction('intent')
                # Existing inference examples include questions from held-out
                # businesses. Do not embed those examples in training inputs.
                task=TASKS['intent'].replace(json.dumps(INTENT_EXAMPLES,ensure_ascii=False),'[]')
                prompt=task+'\n'+context+'\n'+json.dumps(payload,ensure_ascii=False)
                proposed.append({'record_id':hashlib.sha256(('intent-v2:'+q['id']).encode()).hexdigest()[:24],
                    'source_id':q['id'],'business_id':business,'task':'intent',
                    'messages':[{'role':'system','content':system},{'role':'user','content':prompt},
                                {'role':'assistant','content':json.dumps(intent.to_dict(),ensure_ascii=False)}],
                    'evidence':{'grounding_and_guard':'passed','metric_gold_match':True,
                                'semantic_review':'not independently certified'}})
            except Exception as exc:
                rejects[type(exc).__name__]+=1
            finally:
                if count%50==0 or count==len(questions):
                    print(f'[{count}/{len(questions)}] intent candidates={len(proposed)}',flush=True)
    out.mkdir(parents=True)
    pending=read_jsonl(REPO/'training/pilot_records_v1/records_pending_review.jsonl')
    unanswerable=[r for r in pending if r['gold_type']=='unanswerable']
    # Do not silently promote code that may infer missing data from an empty
    # result. These records need counterfactual fixtures or evidence review.
    write(out/'intent_provisional.jsonl',proposed)
    write(out/'unanswerable_pending.jsonl',unanswerable)
    merged=old+[{k:v for k,v in r.items() if k!='evidence'} for r in proposed]
    counts=Counter(r['source_id'] for r in merged)
    for r in merged:r['source_weight']=1/counts[r['source_id']]
    write(out/'sft_v2_experimental.jsonl',merged)
    manifest={'version':'v2-data-provisional','train_questions':len(questions),'v1_records':len(old),
              'intent_records':len(proposed),'unanswerable_pending':len(unanswerable),
              'unanswerable_approved':0,'sft_records':len(merged),'sources':len(counts),
              'no_validation_test_training':True,'rejects':dict(rejects),
              'semantic_review_complete':False,
              'note':'Intent target is rule-derived and gold-matched on one database; held-out inference examples are omitted from SFT prompts; unanswerable is held for evidence review.',
              'source_sha256':{n:sha(split/n) for n in ('questions.jsonl','answers.jsonl','rulebook.md','calendar.csv')},
              'artifacts':{n:sha(out/n) for n in ('intent_provisional.jsonl','unanswerable_pending.jsonl','sft_v2_experimental.jsonl')}}
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(manifest,ensure_ascii=False,indent=2),flush=True)


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--out',type=Path,default=REPO/'training/pilot_v2_provisional')
    p.add_argument('--data_dir',type=Path,default=REPO/'data_raw/train/data')
    a=p.parse_args();build(a.out,a.data_dir)
