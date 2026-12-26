"""Build verified Round-4 SFT without another model-collection run.

The compiler turns a rule-grounded Intent into a general Pandas program.  Gold is
used only as a reject/accept oracle: it is never inserted into the program or
prompt.  Every accepted program is compiled and executed twice in the production
sandbox.  Existing positive records from an interrupted Round-4 collection are
retained, while already-covered source IDs are not re-authored.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT/'tools'))

from datamate.contracts import contract_instruction
from datamate.grounding import ground_intent
from datamate.helpers import Periods
from datamate.intent_rules import parse_intent_rules
from datamate.loader import load_business
from datamate.metrics import NotApplicable, run as metric_run
from datamate.prompts import TASKS, system_prompt
from datamate.sandbox import Sandbox
from datamate.semantic import build_views
from datamate.sop import parse_time_expr
from evaluate import matches, read_jsonl
from build_pilot_training_records import structural_flags


COLLECTION = REPO/'training/collect_round4_v1'
POOL = COLLECTION/'postprocess_gold'
PARTIAL = REPO/'training/round4_partial_postprocess_v1/sft_experimental.jsonl'
DATA = REPO/'data_raw/train/data'
TEACHER = 'openai-codex-rule-compiler-v1'


def write_jsonl(path, rows):
    path.write_text(''.join(json.dumps(r, ensure_ascii=False, allow_nan=False)+'\n' for r in rows), encoding='utf-8')


def sha_bytes(value):
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()


def program_for(intent):
    """Emit an answer-independent program over audited canonical tables."""
    # Python source needs Python literals (None/True/False), not JSON null/true/false.
    payload = repr(intent)
    return f'''# PLAN: execute the grounded metric on audited canonical order/line views; keep order grain distinct.
import unicodedata
intent = {payload}
def fold(value):
    text = unicodedata.normalize("NFD", str(value).casefold().replace("đ", "d"))
    return "".join(c for c in text if unicodedata.category(c) != "Mn").strip()
def period_rows(period, filters, apply_filters=True):
    start, end = pd.Timestamp(period["start"]), pd.Timestamp(period["end"])
    orders = tables["dm_orders"].copy(); sales = tables["dm_sales"].copy()
    orders["order_date"] = pd.to_datetime(orders["order_date"], errors="raise")
    sales["order_date"] = pd.to_datetime(sales["order_date"], errors="raise")
    if "order_ts" in orders: orders["order_ts"] = pd.to_datetime(orders["order_ts"], errors="coerce")
    if "order_ts" in sales: sales["order_ts"] = pd.to_datetime(sales["order_ts"], errors="coerce")
    orders = orders[orders["order_date"].between(start, end)].copy()
    sales = sales[sales["order_date"].between(start, end)].copy()
    if not apply_filters: return orders, sales
    def select(column, value):
        nonlocal orders, sales
        orders = orders[orders[column].map(fold).eq(fold(value))]
        sales = sales[sales[column].map(fold).eq(fold(value))]
    for field, column in (("customer_group","customer_group"),("staff","staff"),("channel","channel"),("pay_method","pay_kind"),("gender","gender")):
        if filters.get(field): select(column, filters[field])
    if filters.get("customer"):
        value = filters["customer"]
        keep = orders["customer_code"].astype(str).eq(str(value)) | orders["customer_name"].map(fold).eq(fold(value))
        orders = orders[keep]; sales = sales[sales["order_id"].isin(orders["order_id"])]
    if filters.get("shift"):
        lo, hi = (6,14) if filters["shift"] == "morning" else (14,22)
        orders = orders[orders["order_ts"].dt.hour.ge(lo) & orders["order_ts"].dt.hour.lt(hi)]
        sales = sales[sales["order_id"].isin(orders["order_id"])]
    if filters.get("weekday") is not None:
        orders = orders[orders["order_date"].dt.weekday.eq(int(filters["weekday"]))]
        sales = sales[sales["order_id"].isin(orders["order_id"])]
    if filters.get("prescription"):
        yes = sales["prescription"].astype(str).str.casefold().isin(["true","1","1.0","co","yes"])
        sales = sales[yes if filters["prescription"] == "yes" else ~yes]
        orders = orders[orders["order_id"].isin(sales["order_id"])]
    if filters.get("active_ingredient"):
        sales = sales[sales["active_ingredient"].map(fold).eq(fold(filters["active_ingredient"]))]
        orders = orders[orders["order_id"].isin(sales["order_id"])]
    for field, column in (("product","product_name"),("group","group")):
        if filters.get(field):
            value = filters[field]; keep = sales[column].map(fold).eq(fold(value))
            if field == "product": keep = keep | sales["product_code"].astype(str).eq(str(value))
            sales = sales[keep]; orders = orders[orders["order_id"].isin(sales["order_id"])]
    if filters.get("size"):
        sales = sales[sales["product_name"].astype(str).str.casefold().str.endswith("("+filters["size"].casefold()+")")]
        orders = orders[orders["order_id"].isin(sales["order_id"])]
    return orders, sales
def threshold(series):
    return getattr(series, intent["threshold_op"])(intent["threshold"])
def value(period, filters=None, ignore_filters=False):
    filters = intent["filters"] if filters is None else filters
    orders, sales = period_rows(period, filters, not ignore_filters)
    metric = intent["metric"]
    if metric in ("cancel_count","cancel_rate"):
        count = int(orders["status_kind"].eq("huy").sum())
        return count if metric == "cancel_count" else round2(100*count/len(orders))
    orders = orders[orders["is_valid_sale"].fillna(False)]
    sales = sales[sales["is_valid_sale"].fillna(False) & sales["order_id"].isin(orders["order_id"])]
    if intent.get("unit") and metric == "qty_sold" and not filters.get("product"):
        sales = sales[sales["base_unit"].map(fold).eq(fold(intent["unit"]))]
    if metric == "revenue": return round_money(sales["line_amount"].sum())
    if metric == "order_count": return int(orders["order_id"].nunique())
    if metric == "avg_order": return round_money(sales["line_amount"].sum()/orders["order_id"].nunique())
    if metric == "qty_sold":
        if intent.get("unit") and filters.get("product") and len(sales) and not sales["base_unit"].map(fold).eq(fold(intent["unit"])).all():
            raise ValueError("Requested unit needs an explicit conversion")
        return round2(sales["qty_base"].sum())
    if metric in ("orders_over","days_over"):
        group = "order_id" if metric == "orders_over" else sales["order_date"].dt.normalize()
        totals = sales.groupby(group)["line_amount"].sum()
        if metric == "days_over": totals = totals.reindex(pd.date_range(period["start"],period["end"]),fill_value=0)
        return int(threshold(totals).sum())
    if metric in ("customers_over","products_over"):
        group = "customer_key" if metric == "customers_over" else "product_code"
        sales = sales[sales[group].astype(str).ne("")]; counts = sales.groupby(group)["order_id"].nunique()
        selected = int(threshold(counts).sum())
        return round2(100*selected/len(counts)) if intent["output_type"] == "percent" else selected
    if metric in ("top_products","top_customers","top_staff"):
        if metric == "top_products":
            sales = sales[~sales["product_name"].map(fold).eq("phi phuc vu")]; group,name="product_code","product_name"
        elif metric == "top_customers":
            sales = sales[sales["customer_key"].astype(str).ne("")]; group,name="customer_key","customer_name"
        else: group=name="staff"; sales=sales[sales["staff"].fillna("").astype(str).ne("")]
        if intent["rank_by"] == "orders": ranked=sales.groupby(group)["order_id"].nunique().rename("measure").reset_index()
        else:
            amount="qty_base" if intent["rank_by"] == "quantity" and metric == "top_products" else "line_amount"
            ranked=sales.groupby(group)[amount].sum().rename("measure").reset_index()
        ranked["name"] = ranked[group] if name == group else ranked[group].map(sales.drop_duplicates(group).set_index(group)[name])
        ranked=ranked.sort_values(["measure",group],ascending=[False,True],kind="stable").head(intent["k"])
        if intent["output_type"] == "table": return {{"columns":["doi_tuong","so_do"],"rows":[[r["name"],float(r["measure"])] for _,r in ranked.iterrows()]}}
        names=ranked["name"].tolist(); return names if intent["output_type"] == "list" else (names[0] if names else None)
    if metric in ("best_day","best_month","best_hour"):
        if metric == "best_day": group=sales["order_date"].dt.strftime("%Y-%m-%d")
        elif metric == "best_month": group=sales["order_date"].dt.strftime("%Y-%m")
        else: group=sales["order_ts"].dt.hour
        frame=sales.assign(_group=group)
        ranked=(frame.groupby("_group")["order_id"].nunique() if intent["rank_by"] == "orders" else frame.groupby("_group")["line_amount"].sum()).rename("measure").reset_index()
        ranked=ranked.sort_values(["measure","_group"],ascending=[False,True],kind="stable")
        result=ranked.iloc[0]["_group"] if len(ranked) else None
        return int(result) if metric == "best_hour" and result is not None else result
    raise ValueError("Unsupported grounded metric")
periods = intent["periods"] if intent["operation"] in ("list","trend") else [intent["period"]]
orders_all=tables["dm_orders"].copy(); orders_all["order_date"]=pd.to_datetime(orders_all["order_date"],errors="raise")
if any(pd.Timestamp(p["end"]) < orders_all["order_date"].min() or pd.Timestamp(p["start"]) > orders_all["order_date"].max() for p in periods):
    answer("unanswerable", reason="Period lies entirely outside source date coverage")
else:
    if intent["operation"] in ("list","trend"):
        values=[value(p, {{**intent["filters"], **(intent["splits"][i] if intent["splits"] else {{}})}}) for i,p in enumerate(intent["periods"])]
        result=all(b>a for a,b in zip(values,values[1:])) if intent["operation"] == "trend" else values
    else:
        result=value(intent["period"])
        if intent["operation"] == "share": result=round2(100*result/value(intent["period"],ignore_filters=True))
        if intent["operation"] in ("growth","difference"):
            other={{**intent["filters"],**intent["compare_filters"]}}
            if not intent["compare_filters"] and intent["filters"].get("shift") and intent["compare_to"] == intent["period"]:
                other["shift"]="morning" if intent["filters"]["shift"] == "afternoon" else "afternoon"
            previous=value(intent["compare_to"],other)
            result=round2(100*(result-previous)/previous) if intent["operation"] == "growth" else result-previous
    print({{"metric":intent["metric"],"operation":intent["operation"],"period":intent["period"]}})
    answer(intent["output_type"], result)
'''


def prompt_messages(question, intent, schema, rules):
    system = system_prompt(rules) + '\n' + contract_instruction('code')
    context = {'question': question['question'], 'as_of_date': question['as_of_date'],
               'time_hints': parse_time_expr(question['question'],question['as_of_date'],pd.read_csv(POOL/'calendar.csv')),
               'actual_sandbox_schema': schema, 'grounded_intent': intent}
    payload = {'route_family':'pandas_schema','strategy_instruction':'Use audited canonical views and independently recompute the grounded metric.'}
    user = json.dumps(context,ensure_ascii=False,default=str)+'\n'+TASKS['code']+'\n'+json.dumps(payload,ensure_ascii=False)
    return [{'role':'system','content':system},{'role':'user','content':user}]


def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=REPO/'training/round4_codex_v1')
    a=p.parse_args()
    if a.out.exists():raise FileExistsError(a.out)
    a.out.mkdir(parents=True)
    questions={q['id']:q for q in read_jsonl(POOL/'questions.jsonl')};gold={r['id']:r for r in read_jsonl(POOL/'answers.jsonl')}
    calendar=pd.read_csv(POOL/'calendar.csv');rules=(POOL/'rulebook.md').read_text(encoding='utf-8-sig')
    prior=read_jsonl(PARTIAL) if PARTIAL.exists() else []; covered={r['source_id'] for r in prior}
    boxes={};views={};records=[];report=[]
    try:
        todo=[q for q in questions.values() if q['id'] not in covered]
        for index,q in enumerate(todo,1):
            qid=q['id'];business=q['business_id']
            try:
                if business not in boxes:
                    tables,meta=load_business(DATA/business);views[business]=build_views(tables,meta)
                    boxes[business]=Sandbox(DATA/business,calendar,rules)
                intent=parse_intent_rules(q['question'],q['as_of_date'],views[business],calendar)
                if intent is None:raise ValueError('no conservative rule intent')
                intent=ground_intent(intent,views[business],q['question'],q['as_of_date'],calendar)
                direct=metric_run(intent,views[business],Periods(q['as_of_date'],calendar),rules)
                if isinstance(direct,NotApplicable) or not matches(direct,gold[qid]):raise ValueError('grounded intent does not match gold')
                code=program_for(intent.to_dict());compile(code,'<codex-round4>','exec')
                hints=parse_time_expr(q['question'],q['as_of_date'],calendar)
                runs=[boxes[business].run(code,q['as_of_date'],60,evidence_hints=hints) for _ in range(2)]
                if any(r.get('error') or not r.get('answer') or not matches(r['answer'],gold[qid]) for r in runs):
                    raise ValueError('sandbox mismatch: '+str([(r.get('error'),r.get('answer')) for r in runs])[:500])
                if runs[0]['answer']!=runs[1]['answer']:raise ValueError('nondeterministic replay')
                flags=structural_flags(code,runs[0]['answer'],qid,business)
                if flags:raise ValueError('structural flags: '+str(flags))
                digest=sha_bytes(code);rid=sha_bytes(f'round4-codex-v1:{qid}:{digest}')[:24]
                records.append({'record_id':rid,'source_id':qid,'business_id':business,'task':'generation','source_weight':1.0,
                    'messages':prompt_messages(q,intent.to_dict(),boxes[business].execution_schema,rules)+[{'role':'assistant','content':code}],
                    'provenance':{'teacher':TEACHER,'family':'pandas_schema','program_sha256':digest},
                    'quality':{'gold_match':True,'replayed_twice':True,'flags':[]}})
                report.append({'source_id':qid,'status':'accepted','metric':intent.metric,'answer_type':gold[qid]['type']})
            except Exception as exc:
                report.append({'source_id':qid,'status':'rejected','reason':str(exc)[:700]})
                if index<=10:print(f'  reject {qid}: {type(exc).__name__}: {exc}',flush=True)
            if index%25==0 or index==len(todo):print(f'[{index}/{len(todo)}] Codex compile; accepted={len(records)}',flush=True)
    finally:
        for box in boxes.values():box.close()
    allrows=prior+records;per=Counter(r['source_id'] for r in allrows)
    for r in allrows:r['source_weight']=1/per[r['source_id']]
    write_jsonl(a.out/'sft_round4_codex.jsonl',allrows);write_jsonl(a.out/'report.jsonl',report)
    manifest={'version':'round4-codex-sft-v1','teacher':TEACHER,'collection_records':len(prior),
              'collection_sources':len(covered),'codex_records':len(records),'codex_sources':len({r['source_id'] for r in records}),
              'records':len(allrows),'sources':len(per),'accepted_metrics':dict(Counter(r.get('metric') for r in report if r['status']=='accepted')),
              'rejected':sum(r['status']=='rejected' for r in report),'gold_policy':'accept/reject only; answers are never embedded',
              'public_overlap':0,'output_sha256':sha_bytes((a.out/'sft_round4_codex.jsonl').read_bytes())}
    (a.out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(manifest,ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':main()
