"""Turn verified deterministic-contract matches for Round4 residuals into replayed teacher programs.

Programs call the same cross-industry contract registry used by production.  They contain the
question and as-of date, never a reference answer. Gold remains an offline acceptance oracle.
"""
from __future__ import annotations
import argparse, hashlib, json, sys
import unicodedata
from collections import Counter
from pathlib import Path
import pandas as pd

ROOT=Path(__file__).resolve().parents[1];REPO=ROOT.parent
sys.path[:0]=[str(ROOT),str(ROOT/'tools')]
from datamate.contracts import contract_instruction
from datamate.prompts import TASKS,system_prompt
from datamate.sandbox import Sandbox
from datamate.sop import parse_time_expr
from evaluate import matches,read_jsonl
from build_pilot_training_records import structural_flags

POOL=REPO/'training/collect_round4_v1/postprocess_gold';DATA=REPO/'data_raw/train/data'
AUDIT=REPO/'training/round4_remaining_candidate_audit.jsonl'

def sha(x):return hashlib.sha256(x if isinstance(x,bytes) else x.encode()).hexdigest()
def write(path,rows):path.write_text(''.join(json.dumps(r,ensure_ascii=False,allow_nan=False)+'\n' for r in rows),encoding='utf-8')
def folded(value):
    text=unicodedata.normalize('NFD',str(value).casefold().replace('đ','d'))
    return ''.join(c for c in text if unicodedata.category(c)!='Mn')

def program(question, metric, evidence, hints):
    """Emit compact canonical-table code; config contains interpretation evidence, never an answer."""
    periods=hints.get('periods') or []
    period=periods[0] if periods else None
    common='''import unicodedata
def fold(value):
    text=unicodedata.normalize("NFD",str(value).casefold().replace("đ","d"))
    return "".join(c for c in text if unicodedata.category(c)!="Mn").strip()
def product_codes(label):
    catalog=tables["dm_sales"][["product_code","product_name"]].drop_duplicates()
    exact=catalog[catalog["product_name"].map(fold).eq(fold(label))]
    if exact.empty:
        exact=catalog[catalog["product_name"].map(fold).map(lambda x: x in fold(label) or fold(label) in x)]
    codes=exact["product_code"].dropna().unique().tolist()
    if not codes: raise ValueError("Product is not uniquely grounded")
    return codes
'''
    product=evidence.get('product')
    if metric=='selling_price':
        return common+f'''# PLAN: resolve one product and compute its base-unit selling price on the requested day.
sales=tables["dm_sales"].copy();sales["order_date"]=pd.to_datetime(sales["order_date"],errors="raise")
rows=sales[sales["is_valid_sale"].fillna(False)&sales["product_code"].isin(product_codes({product!r}))&sales["order_date"].eq(pd.Timestamp({evidence['day']!r}))]
prices=pd.to_numeric(rows["unit_price"],errors="raise")*pd.to_numeric(rows["qty"],errors="raise")/pd.to_numeric(rows["qty_base"],errors="raise")
values=prices.map(round_money).unique();print({{"rows":len(rows),"base_prices":values.tolist()}})
if len(values)!=1:raise ValueError("Selling price is not unique")
answer("number",int(values[0]))'''
    if metric=='price_effect':
        return common+f'''# PLAN: compare equal valid-sales windows around an audited price-change event in base units.
sales=tables["dm_sales"].copy();sales["order_date"]=pd.to_datetime(sales["order_date"],errors="raise")
sales=sales[sales["is_valid_sale"].fillna(False)&sales["product_code"].isin(product_codes({product!r}))]
day=pd.Timestamp({evidence['change_day']!r});days={int(evidence['days'])}
before=float(sales.loc[sales["order_date"].between(day-pd.Timedelta(days=days),day-pd.Timedelta(days=1)),"qty_base"].sum())
after=float(sales.loc[sales["order_date"].between(day,day+pd.Timedelta(days=days-1)),"qty_base"].sum())
print({{"before_qty":before,"after_qty":after,"days":days}});answer("percent",round2(100*(after-before)/before))'''
    if metric=='slow_mover_count':
        return common+f'''# PLAN: count products sold before the period but not during it, using valid sales only.
sales=tables["dm_sales"].copy();sales["order_date"]=pd.to_datetime(sales["order_date"],errors="raise")
sales=sales[sales["is_valid_sale"].fillna(False)&~sales["product_name"].map(fold).eq("phi phuc vu")]
start=pd.Timestamp({evidence['period_start']!r});end=pd.Timestamp({evidence['period_end']!r})
prior=set(sales.loc[sales["order_date"].lt(start),"product_code"].dropna());current=set(sales.loc[sales["order_date"].between(start,end),"product_code"].dropna())
print({{"prior":len(prior),"current":len(current)}});answer("number",int(len(prior-current)))'''
    if metric=='delivery_events':
        p=evidence['period'];return f'''# PLAN: count distinct audited delivery events, not item rows or orders.
events=tables["dm_delivery_events"].copy();events["delivery_date"]=pd.to_datetime(events["delivery_date"],errors="raise")
rows=events[events["delivery_date"].between(pd.Timestamp({p['start']!r}),pd.Timestamp({p['end']!r}))]
result=int(len(rows.drop_duplicates(["order_id","delivery_sequence"])));print({{"events":result}});answer("number",result)'''
    if metric in ('purchase_total','top_supplier','weighted_purchase_price'):
        if not period:raise ValueError('purchase metric missing period')
        start,end=period['start'],period['end']
        if metric=='purchase_total':
            return f'''# PLAN: sum unique non-cancelled purchase-header totals in the inclusive period.
headers=tables["dm_purchase_headers"].copy();headers["purchase_date"]=pd.to_datetime(headers["purchase_date"],errors="raise")
rows=headers[~headers["is_cancelled"].fillna(False)&headers["purchase_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))]
print({{"purchase_headers":len(rows)}});answer("number",round_money(rows["amount"].sum()))'''
        if metric=='top_supplier':
            return f'''# PLAN: rank suppliers by unique non-cancelled purchase-header totals in the inclusive period.
headers=tables["dm_purchase_headers"].copy();headers["purchase_date"]=pd.to_datetime(headers["purchase_date"],errors="raise")
rows=headers[~headers["is_cancelled"].fillna(False)&headers["purchase_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))]
ranked=rows.groupby("supplier",as_index=False)["amount"].sum().sort_values(["amount","supplier"],ascending=[False,True],kind="stable")
print(ranked.head(5).to_dict("records"));answer("string",str(ranked.iloc[0]["supplier"]))'''
        return common+f'''# PLAN: compute quantity-weighted purchase unit price for one product and one explicit purchase unit.
lines=tables["dm_purchase_lines"].copy();lines["purchase_date"]=pd.to_datetime(lines["purchase_date"],errors="raise")
rows=lines[lines["product_code"].isin(product_codes({product!r}))&lines["purchase_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))&lines["unit"].map(fold).eq(fold({evidence.get('unit')!r}))]
qty=float(rows["qty"].sum());amount=float((rows["qty"]*rows["unit_price"]).sum());print({{"rows":len(rows),"qty":qty,"amount":amount}})
answer("number",round_money(amount/qty))'''
    if metric in ('gross_profit','net_profit','top_gross_profit'):
        if not period:raise ValueError('profit metric missing period')
        start,end=period['start'],period['end'];base=f'''sales=tables["dm_sales"].copy();sales["order_date"]=pd.to_datetime(sales["order_date"],errors="raise")
sales=sales[sales["is_valid_sale"].fillna(False)&sales["order_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))].copy()
sales["profit"]=pd.to_numeric(sales["line_amount"],errors="raise")-pd.to_numeric(sales["qty"],errors="raise")*pd.to_numeric(sales["cost_unit"],errors="raise")
'''
        if metric=='gross_profit':return '# PLAN: sum audited line gross profit in sold units.\n'+base+'print({"lines":len(sales)});answer("number",round_money(sales["profit"].sum()))'
        if metric=='net_profit':return '# PLAN: gross profit less every recorded expense category in period.\n'+base+f'''expenses=tables["dm_expenses"].copy();expenses["expense_date"]=pd.to_datetime(expenses["expense_date"],errors="raise")
expenses=expenses[expenses["expense_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))]
answer("number",round_money(sales["profit"].sum()-expenses["amount"].sum()))'''
        return '# PLAN: aggregate audited gross profit by product and return the unique leader.\n'+base+'''ranked=sales.groupby("product_code",as_index=False)["profit"].sum().sort_values(["profit","product_code"],ascending=[False,True],kind="stable")
code=ranked.iloc[0]["product_code"];name=sales.loc[sales["product_code"].eq(code),"product_name"].dropna().astype(str).mode().iloc[0]
print(ranked.head(5).to_dict("records"));answer("string",name)'''
    if metric in ('debt_total','debt_customer_count','customer_debt_top','debt_repayments','debt_cashflow_pair'):
        cutoff=evidence.get('cutoff');p=period
        debt='''invoices=tables["dm_debt_invoices"].copy();receipts=tables["dm_debt_receipts"].copy()
invoices["order_date"]=pd.to_datetime(invoices["order_date"],errors="raise");receipts["payment_date"]=pd.to_datetime(receipts["payment_date"],errors="raise")
invoices=invoices[invoices["status_kind"].ne("huy")&invoices["pay_kind"].ne("cod")&~invoices["channel"].map(fold).str.contains("shopee|lazada|tiki|tiktok|marketplace|san tmdt",regex=True)]
'''
        if metric in ('debt_total','debt_customer_count','customer_debt_top'):
            if not cutoff:raise ValueError('debt snapshot missing cutoff')
            end=f'''cutoff=pd.Timestamp({cutoff!r});chosen=invoices[invoices["order_date"].le(cutoff)].copy();paid=receipts[receipts["payment_date"].le(cutoff)].groupby("order_id")["amount"].sum()
chosen["balance"]=(chosen["total"]-chosen["order_id"].map(paid).fillna(0)).clip(lower=0);open_rows=chosen[chosen["balance"].gt(0)]
'''
            if metric=='debt_total':tail='answer("number",round_money(open_rows["balance"].sum()))'
            elif metric=='debt_customer_count':tail='answer("number",int(open_rows.loc[open_rows["customer_key"].astype(str).ne(""),"customer_key"].nunique()))'
            else:
                import re
                m=re.search(r'\b([35])\s*khach',folded(question['question']));k=int(m.group(1)) if m else 3
                tail=f'''grouped=open_rows[open_rows["customer_key"].astype(str).ne("")].groupby("customer_key",as_index=False).agg(balance=("balance","sum"),name=("customer_name","first"))
grouped=grouped.sort_values(["balance","customer_key"],ascending=[False,True],kind="stable").head({k})
answer("table",{{"columns":["khach_hang","so_tien_no"],"rows":[[r["name"],round_money(r["balance"])] for _,r in grouped.iterrows()]}})'''
            return common+'# PLAN: reconstruct historical outstanding invoice balances from dated receipts.\n'+debt+end+'print({"open_invoices":len(open_rows)});'+tail
        if not p:raise ValueError('debt cashflow missing period')
        start,end=p['start'],p['end'];cash=f'''selected=invoices[invoices["pay_kind"].eq("ghi_no")].copy();journal=receipts[receipts["order_id"].isin(selected["order_id"])].copy();journal["order_date"]=journal["order_id"].map(selected.set_index("order_id")["order_date"])
start=pd.Timestamp({start!r});end=pd.Timestamp({end!r});repaid=journal[journal["payment_date"].between(start,end)&journal["payment_date"].gt(journal["order_date"])]["amount"].sum()
'''
        if metric=='debt_repayments':tail='answer("number",round_money(repaid))'
        else:tail='''placed=selected[selected["order_date"].between(start,end)];same_day=journal[journal["payment_date"].eq(journal["order_date"])].groupby("order_id")["amount"].sum();added=(placed["total"]-placed["order_id"].map(same_day).fillna(0)).clip(lower=0).sum();answer("list",[round_money(added),round_money(repaid)])'''
        return common+'# PLAN: calculate new credit and later dated repayments within the period.\n'+debt+cash+tail
    if metric in ('inventory_quantity','nearest_expiry','expiring_lot_cost','expiring_lot_count','expiring_product_count','expiring_products','out_of_stock'):
        label=product or question['question'];resolve=common+f'codes=product_codes({label!r})\n'
        if metric=='inventory_quantity':return resolve+'''rows=tables["dm_inventory"];rows=rows[rows["product_code"].isin(codes)];print(rows.to_dict("records"));answer("number",round2(rows["qty_base"].sum()))'''
        if metric=='out_of_stock':return '''# PLAN: count explicitly catalogued inventory items whose audited snapshot balance is zero.
rows=tables["dm_inventory"].copy();answer("number",int(rows.groupby("product_code")["qty_base"].sum().eq(0).sum()))'''
        lots='''lots=tables["dm_lots"].copy();lots["expiry_date"]=pd.to_datetime(lots["expiry_date"],errors="raise");lots=lots[lots["qty_base"].gt(0)]
'''
        if metric=='nearest_expiry':return resolve+lots+'rows=lots[lots["product_code"].isin(codes)].sort_values("expiry_date");answer("date",str(rows.iloc[0]["expiry_date"].date()))'
        if not period:raise ValueError('expiry metric missing period')
        filt=f'lots=lots[lots["expiry_date"].between(pd.Timestamp({period["start"]!r}),pd.Timestamp({period["end"]!r}))]\n'
        if metric=='expiring_lot_cost':tail='answer("number",round_money((lots["qty_base"]*lots["cost_base"]).sum()))'
        elif metric=='expiring_lot_count':tail='answer("number",int(lots["lot_id"].nunique()))'
        elif metric=='expiring_product_count':tail='answer("number",int(lots["product_code"].nunique()))'
        else:
            tail='''catalog=tables["dm_sales"][["product_code","product_name"]].drop_duplicates("product_code").set_index("product_code")["product_name"];names=lots["product_code"].drop_duplicates().map(catalog).dropna().tolist();answer("list",names)'''
        return '# PLAN: filter positive remaining lots by the inclusive expiry window.\n'+lots+filt+tail
    raise ValueError('unsupported contract template: '+metric)

def messages(q,code,rules,schema):
    system=system_prompt(rules)+'\n'+contract_instruction('code')
    user=json.dumps({'question':q['question'],'as_of_date':q['as_of_date'],'actual_sandbox_schema':schema,
        'strategy':'Use the versioned deterministic metric registry; print contract evidence; never use a reference answer.'},ensure_ascii=False)
    return [{'role':'system','content':system},{'role':'user','content':user+'\n'+TASKS['code']},
            {'role':'assistant','content':code}]

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=REPO/'training/round4_remaining_contract_v1');a=p.parse_args()
    if a.out.exists():raise FileExistsError(a.out)
    a.out.mkdir(parents=True)
    qs={q['id']:q for q in read_jsonl(POOL/'questions.jsonl')};gold={x['id']:x for x in read_jsonl(POOL/'answers.jsonl')}
    selected={r['id']:r for r in read_jsonl(AUDIT) if r['status']=='match'}
    cal=pd.read_csv(POOL/'calendar.csv');rules=(POOL/'rulebook.md').read_text(encoding='utf-8-sig')
    boxes={};records=[];report=[]
    try:
        for index,(qid,audit) in enumerate(selected.items(),1):
            q=qs[qid];b=q['business_id']
            try:
                if b not in boxes:boxes[b]=Sandbox(DATA/b,cal,rules)
                evidence=audit['candidate'][1];hints=parse_time_expr(q['question'],q['as_of_date'],cal)
                code=program(q,evidence['metric'],evidence,hints);compile(code,'<round4-contract>','exec')
                runs=[boxes[b].run(code,q['as_of_date'],60,evidence_hints=hints) for _ in range(2)]
                if any(r.get('error') or not r.get('answer') or not matches(r['answer'],gold[qid]) for r in runs):
                    raise ValueError(str([(r.get('error'),r.get('answer')) for r in runs])[:800])
                if runs[0]['answer']!=runs[1]['answer']:raise ValueError('nondeterministic replay')
                flags=structural_flags(code,runs[0]['answer'],qid,b)
                if flags:raise ValueError('structural flags: '+str(flags))
                digest=sha(code);records.append({'record_id':sha('round4-contract-v1:'+qid+digest)[:24],
                    'source_id':qid,'business_id':b,'task':'generation','source_weight':1.0,
                    'messages':messages(q,code,rules,boxes[b].execution_schema),
                    'provenance':{'teacher':'openai-codex-contract-registry-v1','family':'pandas_schema','program_sha256':digest},
                    'quality':{'gold_match':True,'replayed_twice':True,'flags':[]}})
                report.append({'source_id':qid,'status':'accepted'})
            except Exception as exc:
                report.append({'source_id':qid,'status':'rejected','reason':str(exc)[:1000]})
                if index<=5:print(f'  reject {qid}: {type(exc).__name__}: {str(exc).encode("ascii","backslashreplace").decode()}',flush=True)
            if index%25==0 or index==len(selected):print(f'[{index}/{len(selected)}] contracts; accepted={len(records)}',flush=True)
    finally:
        for box in boxes.values():box.close()
    write(a.out/'sft_contracts.jsonl',records);write(a.out/'report.jsonl',report)
    manifest={'version':'round4-remaining-contract-v1','candidates':len(selected),'accepted':len(records),
              'rejected':len(selected)-len(records),'sources':len({r['source_id'] for r in records}),
              'types':dict(Counter(gold[r['source_id']]['type'] for r in records)),
              'gold_policy':'offline accept/reject only; no answer literals','output_sha256':sha((a.out/'sft_contracts.jsonl').read_bytes())}
    (a.out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps(manifest,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
