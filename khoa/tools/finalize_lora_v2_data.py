"""Select balanced intent records and verify one explicit coverage example."""
from __future__ import annotations

from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
REPO=ROOT.parent
sys.path.insert(0,str(ROOT))
from datamate.contracts import contract_instruction
from datamate.helpers import round_money
from datamate.prompts import INTENT_EXAMPLES
from datamate.sandbox import Sandbox
from datamate.sop import parse_time_expr
from evaluate import matches,read_jsonl
from build_lora_v2_data import sha,write


# This target is specific to the train question's requested January 2025, but
# tests source coverage at runtime and computes revenue normally when covered.
# It never treats an empty in-coverage month as absent source data.
COVERAGE_PROGRAM='''import pandas as pd
sales = tables['dm_sales']
dates = pd.to_datetime(sales['order_date'], errors='coerce')
available = dates.dropna()
start = pd.Timestamp('2025-01-01')
end = pd.Timestamp('2025-01-31')
if available.empty or end < available.min().normalize() or start > available.max().normalize():
    unanswerable('Kỳ yêu cầu nằm ngoài khoảng dữ liệu bán hàng hiện có.')
else:
    mask = (dates >= start) & (dates < end + pd.Timedelta(days=1))
    valid = sales.loc[mask & sales['is_valid_sale'].fillna(False)]
    answer('number', round_money(valid['line_amount'].sum()))
'''


def fixture_check():
    def execute(rows):
        result=[]
        scope={'tables':{'dm_sales':pd.DataFrame(rows)},'round_money':round_money,
               'unanswerable':lambda reason:result.append(('unanswerable',reason)),
               'answer':lambda kind,value:result.append((kind,value))}
        exec(compile(COVERAGE_PROGRAM,'coverage-fixture','exec'),scope)
        if len(result)!=1:raise ValueError('Expected one fixture answer')
        return result[0]
    cases=[
        ([{'order_date':'2025-02-01','is_valid_sale':True,'line_amount':10}], 'unanswerable',None),
        ([{'order_date':'2025-01-01','is_valid_sale':False,'line_amount':100},
          {'order_date':'2025-01-31','is_valid_sale':False,'line_amount':100}], 'number',0),
        ([{'order_date':'2025-01-10','is_valid_sale':True,'line_amount':125},
          {'order_date':'2025-01-31','is_valid_sale':True,'line_amount':75}], 'number',200),
    ]
    for index,(rows,kind,value) in enumerate(cases,1):
        result=execute(rows)
        if result[0]!=kind or (value is not None and result[1]!=value):
            raise ValueError(f'Coverage counterfactual failed: {result}')
        print(f'[{index}/{len(cases)}] coverage counterfactual passed',flush=True)


def build(source,out,data_dir,max_intents=300):
    if out.exists():raise FileExistsError(out)
    proposed=read_jsonl(source/'intent_provisional.jsonl')
    # Also sanitize provisional artifacts created before the example-leak audit.
    example_text=json.dumps(INTENT_EXAMPLES,ensure_ascii=False)
    for row in proposed:
        content=row['messages'][1]['content']
        if example_text in content:
            row['messages'][1]['content']=content.replace(example_text,'[]')
    buckets=defaultdict(list)
    for r in proposed:buckets[r['business_id']].append(r)
    for rows in buckets.values():rows.sort(key=lambda r:hashlib.sha256(('intent-v2:'+r['source_id']).encode()).hexdigest())
    chosen=[]
    while len(chosen)<min(max_intents,len(proposed)):
        for business in sorted(buckets):
            if buckets[business] and len(chosen)<min(max_intents,len(proposed)):
                chosen.append(buckets[business].pop(0))
    old=read_jsonl(REPO/'training/pilot_records_v1/replay/sft_replayed.jsonl')
    qid='q_853bb1d1a1db'
    split=REPO/'training/train_pilot_pool_v1'
    questions={r['id']:r for r in read_jsonl(split/'questions.jsonl')}
    gold={r['id']:r for r in read_jsonl(split/'answers.jsonl')}
    pending=read_jsonl(source/'unanswerable_pending.jsonl')
    row=next(r for r in pending if r['record_id']=='8455a930d483e1c1e6da72b0')
    assert qid==row['provenance']['source_id'] and gold[qid]['type']=='unanswerable'
    assert row['provenance']['family']=='pandas_schema' and row['task']=='generation'
    fixture_check()
    rulebook=(split/'rulebook.md').read_text(encoding='utf-8-sig')
    calendar=pd.read_csv(split/'calendar.csv')
    sandbox=Sandbox(data_dir/questions[qid]['business_id'],calendar,rulebook)
    try:
        result=sandbox.run(COVERAGE_PROGRAM,questions[qid]['as_of_date'],timeout=30,
                           evidence_hints=parse_time_expr(questions[qid]['question'],questions[qid]['as_of_date'],calendar))
    finally:sandbox.close()
    if result.get('error') or not matches(result['answer'],gold[qid]):
        raise ValueError('Coverage target did not replay against original train DB: '+str(result.get('error')))
    messages=[dict(m) for m in row['messages']]
    suffix='\n'+contract_instruction('code')
    if not messages[0]['content'].endswith(suffix):messages[0]['content']+=suffix
    messages[2]['content']=COVERAGE_PROGRAM
    unanswerable={'record_id':hashlib.sha256(('v2-coverage:'+qid).encode()).hexdigest()[:24],
                  'source_id':qid,'business_id':questions[qid]['business_id'],'task':'generation_unanswerable',
                  'messages':messages}
    allrows=old+[{k:v for k,v in r.items() if k!='evidence'} for r in chosen]+[unanswerable]
    per_source=Counter(r['source_id'] for r in allrows)
    if len({r['record_id'] for r in allrows})!=len(allrows):raise ValueError('Duplicate record IDs')
    for row in allrows:row['source_weight']=1/per_source[row['source_id']]
    # pack_rows/unpack restore metadata before messages; normalize the order so
    # byte-for-byte SHA256 is stable for both legacy and newly built records.
    allrows=[{**{k:v for k,v in row.items() if k!='messages'},'messages':row['messages']} for row in allrows]
    out.mkdir(parents=True)
    write(out/'intent_selected.jsonl',chosen)
    write(out/'unanswerable_verified.jsonl',[unanswerable])
    write(out/'sft_v2.jsonl',allrows)
    manifest={'v1_records':len(old),'intent_records':len(chosen),'intent_available':len(proposed),
              'unanswerable_records':1,'unanswerable_pending_not_promoted':len(pending)-1,
              'records':len(allrows),'sources':len(per_source),'intent_businesses':len({r['business_id'] for r in chosen}),
              'semantic_review_complete':False,'training_split_only':True,
              'coverage_example_checks':['original sandbox/gold','outside period','in-coverage empty','in-coverage revenue'],
              'limitations':['Intent labels are rule-derived and gold-matched on one database.',
                             'Held-out question examples were removed from new intent training prompts; production inference prompt already contains several held-out examples, so validation is not pristine.',
                             'Only one unanswerable source passed this narrow evidence review; no broad coverage claim.',
                             'v1 records remain experimental and need broader semantic review.'],
              'artifacts':{n:sha(out/n) for n in ('intent_selected.jsonl','unanswerable_verified.jsonl','sft_v2.jsonl')}}
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'[{len(allrows)}/{len(allrows)}] finalized experimental data: {json.dumps(manifest,ensure_ascii=False)}',flush=True)


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--source',type=Path,default=REPO/'training/pilot_v2_provisional')
    p.add_argument('--out',type=Path,default=REPO/'training/pilot_v2_experimental')
    p.add_argument('--data_dir',type=Path,default=REPO/'data_raw/train/data')
    a=p.parse_args();build(a.source,a.out,a.data_dir)
