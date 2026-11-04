"""Self-contained debt fixtures and an independent Decimal ledger oracle; no dataset files."""
from decimal import Decimal
import json
from pathlib import Path
import random

import pandas as pd


def shop(seed=0):
    rng=random.Random(seed)
    # Opaque names exercise binding rather than memorized business schemas.
    hname,pname=f'ledger_{seed}',f'receipts_{seed}'
    names=[f'f{seed}_{i}' for i in range(11)]
    hk,hd,total,status,customer,label,pk,ref,pdate,amount,unused=names
    state='void' if seed%2 else 'excluded'
    policy='keep' if seed%2 else 'clip_zero'
    cutoff='2026-01-05'
    headers=[{'key':'a','day':'2026-01-01','gross':100,'state':'open','customer':'c1','label':'An'},
             {'key':'b','day':'2026-01-02','gross':70,'state':'open','customer':'c2','label':'Bình'},
             {'key':'c','day':'2026-01-08','gross':200,'state':'open','customer':'c1','label':'An'},
             {'key':'d','day':'2026-01-01','gross':50,'state':state,'customer':'c3','label':'Chi'}]
    receipts=[{'key':'r1','ref':'a','day':'2026-01-03 12:00','paid':35},
              {'key':'r2','ref':'a','day':'2026-01-05 23:59','paid':80},
              {'key':'r3','ref':'b','day':'2026-01-03 12:00','paid':15},
              {'key':'r4','ref':'b','day':'2026-01-06 00:01','paid':999},
              {'key':'r5','ref':'c','day':'2026-01-04 12:00','paid':20}]
    # Reference arithmetic never calls the tools, dispatcher or pandas aggregation.
    balances={}
    for header in headers:
        if header['day']>cutoff or header['state']==state: continue
        paid=sum((Decimal(str(r['paid'])) for r in receipts if r['ref']==header['key'] and r['day'][:10]<=cutoff),Decimal(0))
        balance=Decimal(str(header['gross']))-paid
        balances[header['key']]=max(balance,Decimal(0)) if policy=='clip_zero' else balance
    h=pd.DataFrame([{hk:r['key'],hd:r['day'],total:r['gross'],status:r['state'],customer:r['customer'],label:r['label']} for r in headers])
    p=pd.DataFrame([{pk:r['key'],ref:r['ref'],pdate:r['day'],amount:r['paid']} for r in receipts])
    h[hd]=pd.to_datetime(h[hd]);p[pdate]=pd.to_datetime(p[pdate])
    hcols=list(h);pcols=list(p);rng.shuffle(hcols);rng.shuffle(pcols)
    tables={hname:h.sample(frac=1,random_state=seed)[hcols],pname:p.sample(frac=1,random_state=seed+1)[pcols]}
    claims={
        'header_grain':f'Each row in {hname} is one invoice, uniquely identified by {hk}.',
        'invoice_total':f'{total} is the invoice gross amount including all adjustments in common currency units.',
        'payment_grain':f'Each {pk} in {pname} is one receipt and {ref} references the invoice identifier.',
        'coverage':f'Invoice and receipt journals are complete from inception through {cutoff}, without missing opening balances.',
        'policies':f'Balances subtract receipts through the cutoff day; negative balances use {policy}.',
    }
    filter_rule=f'Exclude invoice rows whose {status} equals {state}; do not exclude open invoices.'
    rulebook='\n'.join([*claims.values(),filter_rule])
    plan={'tool':'debt','inputs':{'headers':hname,'payments':pname},
        'params':{'order_key':hk,'order_date':hd,'total':total,'payment_order':ref,'payment_key':[pk],
                  'payment_date':pdate,'amount':amount,'cutoff':cutoff,'negative_balance':policy,'rule':'R005'},
        'filters':[{'input':'headers','column':status,'op':'not_in','values':[state],
                    'reference':'R006'}],
        'evidence':['R001','R002','R003','R004','R005'],
        'reduce':{'op':'sum','group_by':None,'label':None,'positive_only':False},
        'output_type':'number','reason':'Complete dated ledger with explicit runtime policies'}
    return {'tables':tables,'meta':{'readme':rulebook},'rulebook':rulebook,'plan':plan,
            'question':{'question':'Tổng công nợ đến hết ngày 05/01/2026 là bao nhiêu?','as_of_date':cutoff},
            'expected':{'type':'number','answer':float(sum(balances.values(),Decimal(0)))},
            'expected_positive':sum(b>0 for b in balances.values()),'balances':{k:float(v) for k,v in balances.items()},
            'columns':{'group':customer,'label':label,'status':status}}


def write_mock_split(directory, count=100):
    """Write only synthetic question/data/rules; no answer file is needed by the mock CLI."""
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    rules=[];questions=[]
    for seed in range(10):
        fixture=shop(seed);name=f'synthetic_{seed}';folder=directory/'data'/name;folder.mkdir(parents=True,exist_ok=True)
        for table,frame in fixture['tables'].items(): frame.to_csv(folder/(table+'.csv'),index=False)
        (folder/'README.md').write_text(fixture['rulebook'],encoding='utf-8')
        rules.append(fixture['rulebook'])
        for n in range(seed,count,10): questions.append({'id':f'synthetic_{n}','business_id':name,**fixture['question']})
    (directory/'questions.jsonl').write_text(''.join(json.dumps(q,ensure_ascii=False)+'\n' for q in questions),encoding='utf-8')
    (directory/'rulebook.md').write_text('\n'.join(rules),encoding='utf-8')
    (directory/'calendar.csv').write_text('date\n2026-01-01\n',encoding='utf-8')
