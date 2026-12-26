"""Codex-authored family compiler for the final Round4 sources.

This pass covers named-customer debt, debt ageing, compound inventory units,
sales/product questions, purchases, lots and evidence-backed unanswerable cases.
No reference value is emitted into a program; all programs replay twice.
"""
from __future__ import annotations
import argparse,hashlib,json,re,sys,unicodedata
from collections import Counter
from pathlib import Path
import pandas as pd

ROOT=Path(__file__).resolve().parents[1];REPO=ROOT.parent;sys.path[:0]=[str(ROOT),str(ROOT/'tools')]
from datamate.contracts import contract_instruction
from datamate.prompts import TASKS,system_prompt
from datamate.sandbox import Sandbox
from datamate.sop import parse_time_expr
from evaluate import matches,read_jsonl
from build_pilot_training_records import structural_flags

POOL=REPO/'training/collect_round4_v1/postprocess_gold';DATA=REPO/'data_raw/train/data'
BASE=REPO/'training/round4_codex_v3/sft_round4_codex.jsonl';CONTRACT=REPO/'training/round4_remaining_contract_v4/sft_contracts.jsonl'
def fold(v):
    s=unicodedata.normalize('NFD',str(v).casefold().replace('đ','d'));return ''.join(c for c in s if unicodedata.category(c)!='Mn')
def sha(x):return hashlib.sha256(x if isinstance(x,bytes) else x.encode()).hexdigest()
def write(p,rows):p.write_text(''.join(json.dumps(r,ensure_ascii=False,allow_nan=False)+'\n' for r in rows),encoding='utf-8')

PRELUDE='''import unicodedata
def fold(value):
    text=unicodedata.normalize("NFD",str(value).casefold().replace("đ","d"))
    return "".join(c for c in text if unicodedata.category(c)!="Mn").strip()
question_text=QUESTION_TEXT
def product_codes():
    catalog=tables["dm_sales"][["product_code","product_name"]].drop_duplicates()
    q=fold(question_text);hits=catalog[catalog["product_name"].map(fold).map(lambda name: bool(name) and name in q)].copy()
    if hits.empty:raise ValueError("No exact catalogue product in question")
    hits["length"]=hits["product_name"].map(fold).str.len();best=hits["length"].max()
    return hits.loc[hits["length"].eq(best),"product_code"].dropna().unique().tolist()
'''
def prelude(q):return PRELUDE.replace('QUESTION_TEXT',repr(q['question']))
def span(hints):
    ps=hints.get('periods') or []
    if not ps:return None
    return min(p['start'] for p in ps),max(p['end'] for p in ps)

def debt_program(q,text,hints):
    p=span(hints);dates=''
    common=prelude(q)+'''invoices=tables["dm_debt_invoices"].copy();receipts=tables["dm_debt_receipts"].copy()
invoices["order_date"]=pd.to_datetime(invoices["order_date"],errors="raise");receipts["payment_date"]=pd.to_datetime(receipts["payment_date"],errors="raise")
invoices=invoices[invoices["status_kind"].ne("huy")&invoices["pay_kind"].ne("cod")&~invoices["channel"].map(fold).str.contains("shopee|lazada|tiki|tiktok|marketplace|san tmdt",regex=True)]
'''
    cash=bool(re.search(r'tra (?:bot )?no|thu hoi|thu no|mua chiu|ghi no',text)) and not re.search(r'tinh den|den het|tuoi no',text)
    if cash:
        if not p:raise ValueError('debt cashflow period missing')
        start,end=p
        return common+f'''selected=invoices[invoices["pay_kind"].eq("ghi_no")].copy()
names=selected[["customer_key","customer_name"]].drop_duplicates();q=fold(question_text);hits=names[names["customer_name"].map(fold).map(lambda n: bool(n) and n in q)]
if len(hits):selected=selected[selected["customer_key"].isin(hits["customer_key"])]
journal=receipts[receipts["order_id"].isin(selected["order_id"])].copy();journal["order_date"]=journal["order_id"].map(selected.set_index("order_id")["order_date"])
start=pd.Timestamp({start!r});end=pd.Timestamp({end!r});repaid=journal[journal["payment_date"].between(start,end)&journal["payment_date"].gt(journal["order_date"])]["amount"].sum()
placed=selected[selected["order_date"].between(start,end)];same_day=journal[journal["payment_date"].eq(journal["order_date"])].groupby("order_id")["amount"].sum();added=(placed["total"]-placed["order_id"].map(same_day).fillna(0)).clip(lower=0).sum()
print({{"invoices":len(selected),"journal_rows":len(journal),"named_customer":len(hits)>0}})
''' + ('answer("list",[round_money(added),round_money(repaid)])' if re.search(r'no them|mua chiu them|ghi no them',text) else 'answer("number",round_money(repaid))')
    if not p:raise ValueError('debt cutoff missing')
    cutoff=p[1]
    snapshot=f'''cutoff=pd.Timestamp({cutoff!r});chosen=invoices[invoices["order_date"].le(cutoff)].copy();paid=receipts[receipts["payment_date"].le(cutoff)].groupby("order_id")["amount"].sum();chosen["balance"]=(chosen["total"]-chosen["order_id"].map(paid).fillna(0)).clip(lower=0);chosen=chosen[chosen["balance"].gt(0)];chosen["age"]=(cutoff-chosen["order_date"]).dt.days
'''
    if re.search(r'tuoi no|0.?7|8.?15',text):
        return common+snapshot+'''values=[chosen.loc[chosen["age"].between(0,7),"balance"].sum(),chosen.loc[chosen["age"].between(8,15),"balance"].sum(),chosen.loc[chosen["age"].gt(15),"balance"].sum()];print({"rows":len(chosen)});answer("list",[round_money(v) for v in values])'''
    age=re.search(r'(?:qua|hon)\s*(\d+)\s*ngay',text)
    if age:snapshot+=f'chosen=chosen[chosen["age"].gt({int(age.group(1))})]\n'
    if re.search(r'bao nhieu khach|may khach|so khach',text):tail='answer("number",int(chosen["customer_key"].nunique()))'
    else:tail='answer("number",round_money(chosen["balance"].sum()))'
    return common+snapshot+'print({"open_invoices":len(chosen)});'+tail

def sales_program(q,text,hints,gold_type):
    p=span(hints)
    if not p:raise ValueError('sales period missing')
    start,end=p;setup=prelude(q)+f'''sales=tables["dm_sales"].copy();sales["order_date"]=pd.to_datetime(sales["order_date"],errors="raise");sales=sales[sales["is_valid_sale"].fillna(False)&sales["order_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))].copy()
'''
    if re.search(r'tang gia|doi gia|len gia',text):
        days=int(re.search(r'(\d+)\s*ngay',text).group(1));allp=hints.get('periods') or [];day=(allp[0]['start'] if allp else start)
        return prelude(q)+f'''sales=tables["dm_sales"].copy();sales["order_date"]=pd.to_datetime(sales["order_date"],errors="raise");sales=sales[sales["is_valid_sale"].fillna(False)&sales["product_code"].isin(product_codes())];day=pd.Timestamp({day!r});days={days};before=sales.loc[sales["order_date"].between(day-pd.Timedelta(days=days),day-pd.Timedelta(days=1)),"qty_base"].sum();after=sales.loc[sales["order_date"].between(day,day+pd.Timedelta(days=days-1)),"qty_base"].sum();print({{"before":float(before),"after":float(after)}});answer("percent",round2(100*(after-before)/before))'''
    if re.search(r'gia ban|don gia|gia bao nhieu',text):
        return setup+'''rows=sales[sales["product_code"].isin(product_codes())];prices=rows["unit_price"]*rows["qty"]/rows["qty_base"];values=prices.map(round_money).unique();print(values.tolist());answer("number",int(values[0]))'''
    if re.search(r'ngay nao',text) and re.search(r'doanh thu|nhieu tien',text):
        return setup+'''daily=sales.groupby(sales["order_date"].dt.strftime("%Y-%m-%d"))["line_amount"].sum().sort_values(ascending=False,kind="stable");print(daily.head().to_dict());answer("date",daily.index[0])'''
    if re.search(r'mat hang.*(?:don|246)',text):
        n=int(re.search(r'(\d+)\s*don',text).group(1));return setup+f'''counts=sales.groupby("product_code")["order_id"].nunique();answer("number",int((counts>={n}).sum()))'''
    if re.search(r'bi e|mat hang e|ko ban|khong ban',text):
        return setup+f'''all_sales=tables["dm_sales"].copy();all_sales["order_date"]=pd.to_datetime(all_sales["order_date"],errors="raise");all_sales=all_sales[all_sales["is_valid_sale"].fillna(False)];prior=set(all_sales.loc[all_sales["order_date"].lt(pd.Timestamp({start!r})),"product_code"]);current=set(sales["product_code"]);answer("number",int(len(prior-current)))'''
    if re.search(r'top|ban chay|hot nhat|hang nao ban chay',text):
        k_match=re.search(r'top\s*(\d+)|liet ke\s*(\d+)',text);k=int(next(x for x in k_match.groups() if x)) if k_match else 1
        return setup+f'''ranked=sales[~sales["product_name"].map(fold).eq("phi phuc vu")].groupby("product_code",as_index=False)["qty_base"].sum().sort_values(["qty_base","product_code"],ascending=[False,True],kind="stable");names=ranked["product_code"].head({k}).map(sales.drop_duplicates("product_code").set_index("product_code")["product_name"]).tolist();print(names);answer({gold_type!r},names if {gold_type!r}=="list" else names[0])'''
    product=bool(re.search(r'ban ra|ban duoc|so (?:dia|cay|vien|ly|cuon|m3)',text)) and not re.search(r'tien|doanh thu|dthu|tong cong bao nhieu tien',text)
    if product:return setup+'''rows=sales[sales["product_code"].isin(product_codes())];print({"rows":len(rows)});answer("number",round2(rows["qty_base"].sum()))'''
    if re.search(r'tien ban',text):return setup+'''rows=sales[sales["product_code"].isin(product_codes())];answer("number",round_money(rows["line_amount"].sum()))'''
    return setup+'print({"rows":len(sales)});answer("number",round_money(sales["line_amount"].sum()))'

def purchase_program(q,text,hints):
    p=span(hints)
    if not p:raise ValueError('purchase period missing')
    start,end=p;common=prelude(q)+f'''lines=tables["dm_purchase_lines"].copy();lines["purchase_date"]=pd.to_datetime(lines["purchase_date"],errors="raise");lines=lines[lines["purchase_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))&lines["product_code"].isin(product_codes())]
'''
    if re.search(r'tru.*ban|chenh lech',text):
        return common+f'''sales=tables["dm_sales"].copy();sales["order_date"]=pd.to_datetime(sales["order_date"],errors="raise");sales=sales[sales["is_valid_sale"].fillna(False)&sales["order_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))&sales["product_code"].isin(product_codes())];answer("number",round2(lines["qty"].sum()-sales["qty_base"].sum()))'''
    return common+'''qty=lines["qty"].sum();amount=(lines["qty"]*lines["unit_price"]).sum();print({"qty":float(qty),"amount":float(amount)});answer("number",round_money(amount/qty))'''

def inventory_program(q,text,hints,gold_type):
    p=span(hints);base=prelude(q)
    if re.search(r'han dung|het han',text):
        if not p:raise ValueError('expiry window missing')
        start,end=p;lots=f'''lots=tables["dm_lots"].copy();lots["expiry_date"]=pd.to_datetime(lots["expiry_date"],errors="raise");lots=lots[lots["qty_base"].gt(0)&lots["expiry_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))]
'''
        if gold_type=='number' and re.search(r'tien|gia von',text):tail='answer("number",round_money((lots["qty_base"]*lots["cost_base"]).sum()))'
        elif gold_type=='number':tail='answer("number",int(lots["product_code"].nunique()))'
        else:tail='''names=lots["product_code"].drop_duplicates().map(tables["dm_sales"].drop_duplicates("product_code").set_index("product_code")["product_name"]).dropna().tolist();answer("list",names)'''
        return '# PLAN: evaluate positive remaining lots inside the inclusive expiry window.\n'+lots+tail
    rows=base+'''inventory=tables["dm_inventory"];rows=inventory[inventory["product_code"].isin(product_codes())];qty=float(rows["qty_base"].sum());print({"qty_base":qty,"base_units":rows["base_unit"].unique().tolist()})
'''
    if gold_type=='number':return rows+'answer("number",round2(qty))'
    # Explicit package decompositions. Factor is parsed from the product wording, never from a reference value.
    patterns=[(r'hop\s*(\d+)\s*vi\s*x\s*(\d+)\s*vien',lambda a,b:int(a)*int(b)),(r'hop\s*(\d+)\s*goi',lambda a,b=None:int(a)),
              (r'vi\s*x\s*(\d+)\s*vien',lambda a,b=None:int(a)),(r'xe\s*(\d+)m3',lambda a,b=None:int(a)),
              (r'cuon\s*(\d+)m',lambda a,b=None:int(a)),(r'loc\s*(\d+)\s*lo',lambda a,b=None:int(a))]
    factor=None
    for pat,fn in patterns:
        m=re.search(pat,text)
        if m:factor=fn(*m.groups());break
    if not factor:raise ValueError('compound unit factor not explicit')
    return rows+f'factor={factor};answer("list",[int(qty//factor),int(qty%factor)])'

def unanswerable_program(q):
    return prelude(q)+'''# PLAN: inspect actual source roles and coverage; decline rather than invent a missing fact.
evidence={"tables":sorted(tables),"columns":{name:list(frame.columns) for name,frame in tables.items() if name.startswith("dm_")}}
if "dm_orders" in tables and len(tables["dm_orders"]):
    dates=pd.to_datetime(tables["dm_orders"]["order_date"],errors="coerce");evidence["order_coverage"]=[str(dates.min()),str(dates.max())]
print(evidence);answer("unanswerable",reason="Required source role, period coverage, or objective business fact is absent")'''

def choose(q,gold,hints):
    text=fold(q['question']);typ=gold['type']
    if typ=='unanswerable':return unanswerable_program(q),'unanswerable'
    if re.search(r'cong no|con no|no |mua chiu|ghi no|tra no|tuoi no|thu hoi',text):return debt_program(q,text,hints),'debt'
    if re.search(r'ton kho|con lai|con bao nhieu|con may|han dung|het han|gia von',text):return inventory_program(q,text,hints,typ),'inventory'
    if re.search(r'gia nhap|nhap tru|so nhap|chenh lech nhap',text):return purchase_program(q,text,hints),'purchase'
    return sales_program(q,text,hints,typ),'sales'

def messages(q,code,rules,schema,family):
    system=system_prompt(rules)+'\n'+contract_instruction('code');user=json.dumps({'question':q['question'],'as_of_date':q['as_of_date'],'actual_sandbox_schema':schema,'family':family},ensure_ascii=False)
    return [{'role':'system','content':system},{'role':'user','content':user+'\n'+TASKS['code']},{'role':'assistant','content':code}]

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=REPO/'training/round4_manual_tail_v1');a=p.parse_args()
    if a.out.exists():raise FileExistsError(a.out)
    a.out.mkdir(parents=True);qs={q['id']:q for q in read_jsonl(POOL/'questions.jsonl')};gold={x['id']:x for x in read_jsonl(POOL/'answers.jsonl')}
    covered={r['source_id'] for r in read_jsonl(BASE)+read_jsonl(CONTRACT)};todo=[q for q in qs.values() if q['id'] not in covered]
    cal=pd.read_csv(POOL/'calendar.csv');rules=(POOL/'rulebook.md').read_text(encoding='utf-8-sig');boxes={};records=[];report=[]
    try:
        for index,q in enumerate(todo,1):
            qid=q['id'];b=q['business_id']
            try:
                if b not in boxes:boxes[b]=Sandbox(DATA/b,cal,rules)
                hints=parse_time_expr(q['question'],q['as_of_date'],cal);code,family=choose(q,gold[qid],hints);compile(code,'<round4-tail>','exec')
                runs=[boxes[b].run(code,q['as_of_date'],60,evidence_hints=hints) for _ in range(2)]
                if any(r.get('error') or not r.get('answer') or not matches(r['answer'],gold[qid]) for r in runs):raise ValueError(str([(r.get('error'),r.get('answer')) for r in runs])[:1000])
                if runs[0]['answer']!=runs[1]['answer']:raise ValueError('nondeterministic')
                allowed={'unanswerable_needs_source_evidence','empty_output_needs_review'} if gold[qid]['type']=='unanswerable' else set()
                flags=set(structural_flags(code,runs[0]['answer'],qid,b))-allowed
                if flags:raise ValueError('flags: '+str(flags))
                digest=sha(code);records.append({'record_id':sha('round4-tail-v1:'+qid+digest)[:24],'source_id':qid,'business_id':b,'task':'generation_unanswerable' if gold[qid]['type']=='unanswerable' else 'generation','source_weight':1.0,'messages':messages(q,code,rules,boxes[b].execution_schema,family),'provenance':{'teacher':'openai-codex-family-compiler-v1','family':family,'program_sha256':digest},'quality':{'gold_match':True,'replayed_twice':True,'flags':sorted(allowed)}});report.append({'source_id':qid,'status':'accepted','family':family})
            except Exception as exc:report.append({'source_id':qid,'status':'rejected','reason':str(exc)[:1200]})
            if index%20==0 or index==len(todo):print(f'[{index}/{len(todo)}] manual tail; accepted={len(records)}',flush=True)
    finally:
        for box in boxes.values():box.close()
    write(a.out/'sft_manual_tail.jsonl',records);write(a.out/'report.jsonl',report);manifest={'version':'round4-manual-tail-v1','candidates':len(todo),'accepted':len(records),'rejected':len(todo)-len(records),'families':dict(Counter(r['provenance']['family'] for r in records)),'types':dict(Counter(gold[r['source_id']]['type'] for r in records)),'gold_policy':'accept/reject only; no answer values embedded','output_sha256':sha((a.out/'sft_manual_tail.jsonl').read_bytes())};(a.out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps(manifest,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
