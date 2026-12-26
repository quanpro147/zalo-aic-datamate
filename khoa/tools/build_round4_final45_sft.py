"""Build verified SFT records for the final 45 uncovered original-train sources.

Every emitted program derives its answer from source tables. Gold answers are only
used after two sandbox executions as an acceptance oracle and are never embedded.
"""
from __future__ import annotations

import argparse, hashlib, json, re, sys, unicodedata
from collections import Counter
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
from datamate.contracts import contract_instruction
from datamate.prompts import TASKS, system_prompt
from datamate.sandbox import Sandbox
from datamate.sop import parse_time_expr
from evaluate import matches, read_jsonl
from build_pilot_training_records import structural_flags

POOL = REPO / "training/collect_round4_v1/postprocess_gold"
DATA = REPO / "data_raw/train/data"
REMAINING = REPO / "training/round4_remaining45.json"


def sha(value):
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()


def write(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n" for r in rows), encoding="utf-8")


FOLD = '''import unicodedata
def fold(value):
    text=unicodedata.normalize("NFD",str(value).casefold().replace("đ","d"))
    return "".join(c for c in text if unicodedata.category(c)!="Mn").strip()
question_text=QUESTION_TEXT
'''


def prelude(question):
    return FOLD.replace("QUESTION_TEXT", repr(question["question"]))


def product_prelude(question):
    return prelude(question) + '''def product_codes():
    catalog=tables["dm_sales"][["product_code","product_name"]].drop_duplicates()
    q=fold(question_text);hits=catalog[catalog["product_name"].map(fold).map(lambda name: bool(name) and name in q)].copy()
    if hits.empty:raise ValueError("No exact catalogue product in question")
    hits["length"]=hits["product_name"].map(fold).str.len();best=hits["length"].max()
    return hits.loc[hits["length"].eq(best),"product_code"].dropna().unique().tolist()
'''


def restaurant_program(question, start, end, mode):
    setup = prelude(question) + f'''sales=tables["SoBanHang"].copy();sales["Ngày tháng"]=pd.to_datetime(sales["Ngày tháng"],errors="raise")
sales=sales[sales["Trạng thái đơn"].map(fold).eq("da giao")&sales["Ngày tháng"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))].copy()
'''
    if mode == "revenue":
        return setup + 'print({"rows":len(sales)});answer("number",round_money(sales["Thành tiền (đ)"].sum()))'
    if mode == "best_day":
        return setup + '''daily=sales.groupby(sales["Ngày tháng"].dt.strftime("%Y-%m-%d"))["Thành tiền (đ)"].sum().sort_values(ascending=False,kind="stable");print(daily.head().to_dict());answer("date",daily.index[0])'''
    if mode == "top_product":
        return setup + '''ranked=sales.groupby("Ten hang",as_index=False)["SL lẻ"].sum().sort_values(["SL lẻ","Ten hang"],ascending=[False,True],kind="stable");print(ranked.head().to_dict("records"));answer("string",ranked.iloc[0]["Ten hang"])'''
    rows = '''q=fold(question_text);names=sales["Ten hang"].dropna().drop_duplicates();hits=names[names.map(fold).map(lambda name: fold(name) in q)];
if hits.empty:raise ValueError("No exact menu item in question")
name=max(hits,key=lambda value:len(fold(value)));rows=sales[sales["Ten hang"].eq(name)];print({"item":name,"rows":len(rows)})
'''
    if mode == "quantity":
        return setup + rows + 'answer("number",round2(rows["SL lẻ"].sum()))'
    if mode == "item_revenue":
        return setup + rows + 'answer("number",round_money(rows["Thành tiền (đ)"].sum()))'
    if mode == "price":
        return setup + rows + 'values=rows["Price"].dropna().map(round_money).unique();print(values.tolist());answer("number",int(values[0]))'
    raise ValueError(mode)


def weighted_purchase(question, start, end):
    return product_prelude(question) + f'''rows=tables["dm_purchase_lines"].copy();rows["purchase_date"]=pd.to_datetime(rows["purchase_date"],errors="raise");rows=rows[rows["purchase_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))&rows["product_code"].isin(product_codes())];qty=rows["qty"].sum();amount=rows["line_amount"].sum();print({{"rows":len(rows),"qty":float(qty),"amount":float(amount)}});answer("number",round_money(amount/qty))'''


def purchase_minus_sales(question, start, end, package_factor):
    return product_prelude(question) + f'''codes=product_codes();p=tables["dm_purchase_lines"].copy();p["purchase_date"]=pd.to_datetime(p["purchase_date"],errors="raise");p=p[p["purchase_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))&p["product_code"].isin(codes)];s=tables["dm_sales"].copy();s["order_date"]=pd.to_datetime(s["order_date"],errors="raise");s=s[s["is_valid_sale"].fillna(False)&s["order_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))&s["product_code"].isin(codes)];imported=(p["qty"]*{package_factor}).sum();sold=s["qty_base"].sum();print({{"imported_base":float(imported),"sold_base":float(sold)}});answer("number",round2(imported-sold))'''


def current_inventory(question, factor, outer_factor=None):
    code = product_prelude(question) + '''codes=product_codes();rows=tables["dm_inventory"];rows=rows[rows["product_code"].isin(codes)];qty=float(rows["qty_base"].sum());print({"qty_base":qty,"snapshot":rows["snapshot_date"].astype(str).tolist()})
'''
    if outer_factor is None:
        return code + 'answer("number",round2(qty))'
    return code + f'answer("list",[int(qty//{outer_factor}),int(qty%{outer_factor})])'


def reconstructed_inventory(question, as_of, outer_factor):
    return product_prelude(question) + f'''codes=product_codes();imports=tables["DonNhapHang_ChiTiet"].copy();headers=tables["DonNhapHang"][["Mã đơn nhập","Ngày nhập"]].drop_duplicates();imports=imports.merge(headers,on="Mã đơn nhập",how="left",validate="m:1");imports["Ngày nhập"]=pd.to_datetime(imports["Ngày nhập"],errors="raise");imports=imports[imports["Mã SKU"].astype(str).isin(codes)&imports["Ngày nhập"].le(pd.Timestamp({as_of!r}))];lot_product=imports[["Mã lô","Mã SKU"]].drop_duplicates();sold=tables["DonHang_Lo"].copy().merge(lot_product,on="Mã lô",how="inner",validate="m:1");orders=tables["DonHang_ChiTiet"][["Mã đơn hàng","Ngày đặt hàng"]].drop_duplicates("Mã đơn hàng");sold=sold.merge(orders,on="Mã đơn hàng",how="left",validate="m:1");sold["Ngày đặt hàng"]=pd.to_datetime(sold["Ngày đặt hàng"],errors="raise");sold=sold[sold["Mã SKU"].astype(str).isin(codes)&sold["Ngày đặt hàng"].le(pd.Timestamp({as_of!r}))];qty=float(imports["Số lượng nhập"].sum()-(sold["Số lượng"]-sold["Số lượng trả"]).sum());print({{"imported":float(imports["Số lượng nhập"].sum()),"sold_net":float((sold["Số lượng"]-sold["Số lượng trả"]).sum()),"qty":qty}});answer("list",[int(qty//{outer_factor}),int(qty%{outer_factor})])'''


def reconstructed_yumangel(question, as_of):
    return product_prelude(question) + f'''codes=product_codes();ledger=tables["the_kho"].copy();ledger["NgayGioPhatSinh"]=pd.to_datetime(ledger["NgayGioPhatSinh"],errors="raise");rows=ledger[ledger["MaHangHoa"].astype(str).isin(codes)&ledger["NgayGioPhatSinh"].le(pd.Timestamp({as_of!r})+pd.Timedelta(days=1)-pd.Timedelta(microseconds=1))].sort_values(["NgayGioPhatSinh","MaGiaoDichKho"],kind="stable");last=rows.iloc[-1];print({{"event":last["MaGiaoDichKho"],"at":str(last["NgayGioPhatSinh"]),"stock":float(last["TonCuoi"])}});answer("number",round2(last["TonCuoi"]))'''


def expiry_products(question, start, end):
    return product_prelude(question) + f'''lots=tables["dm_lots"].copy();lots["expiry_date"]=pd.to_datetime(lots["expiry_date"],errors="raise");lots=lots[lots["qty_base"].gt(0)&lots["expiry_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))];rank=lots.groupby("product_code",as_index=False)["expiry_date"].min().sort_values(["expiry_date","product_code"],kind="stable");names=tables["dm_sales"].drop_duplicates("product_code").set_index("product_code")["product_name"];result=rank["product_code"].map(names).dropna().tolist();print(result);answer("list",result)'''


def inventory_value(question):
    return prelude(question) + '''stock=tables["dm_inventory"];catalog=tables["san_pham"][["MaHangHoa","GiaVonHang"]].drop_duplicates("MaHangHoa");rows=stock.merge(catalog,left_on="product_code",right_on="MaHangHoa",how="left",validate="m:1");print({"rows":len(rows),"missing_cost":int(rows["GiaVonHang"].isna().sum())});answer("number",round_money((rows["qty_base"]*rows["GiaVonHang"]).sum()))'''


def top_profit(question, start, end):
    return product_prelude(question) + f'''sales=tables["dm_sales"].copy();sales["order_date"]=pd.to_datetime(sales["order_date"],errors="raise");sales=sales[sales["is_valid_sale"].fillna(False)&sales["order_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))].copy();sales["profit"]=sales["line_amount"]-sales["qty"]*sales["cost_unit"];rank=sales.groupby("product_code",as_index=False)["profit"].sum().sort_values(["profit","product_code"],ascending=[False,True],kind="stable");names=sales.drop_duplicates("product_code").set_index("product_code")["product_name"];rank["product_name"]=rank["product_code"].map(names);print(rank.head().to_dict("records"));answer("string",rank.iloc[0]["product_name"])'''


def debt_customer_count(question, cutoff):
    return prelude(question) + f'''inv=tables["dm_debt_invoices"].copy();rec=tables["dm_debt_receipts"].copy();inv["order_date"]=pd.to_datetime(inv["order_date"],errors="raise");rec["payment_date"]=pd.to_datetime(rec["payment_date"],errors="raise");cutoff=pd.Timestamp({cutoff!r});inv=inv[inv["status_kind"].ne("huy")&inv["pay_kind"].eq("ghi_no")&inv["order_date"].le(cutoff)];paid=rec[rec["payment_date"].le(cutoff)].groupby("order_id")["amount"].sum();inv["balance"]=(inv["total"]-inv["order_id"].map(paid).fillna(0)).clip(lower=0);open_rows=inv[inv["balance"].gt(0)];print({{"open_invoices":len(open_rows)}});answer("number",int(open_rows["customer_key"].nunique()))'''


def debt_cashflow(question, start, end):
    return prelude(question) + f'''inv=tables["dm_debt_invoices"].copy();rec=tables["dm_debt_receipts"].copy();inv["order_date"]=pd.to_datetime(inv["order_date"],errors="raise");rec["payment_date"]=pd.to_datetime(rec["payment_date"],errors="raise");q=fold(question_text);names=inv[["customer_key","customer_name"]].drop_duplicates();hits=names[names["customer_name"].map(fold).map(lambda n:bool(n) and (n in q or n.split(" - ")[0] in q))];inv=inv[inv["customer_key"].isin(hits["customer_key"])&inv["status_kind"].ne("huy")&inv["pay_kind"].eq("ghi_no")];journal=rec[rec["order_id"].isin(inv["order_id"])].copy();journal["order_date"]=journal["order_id"].map(inv.set_index("order_id")["order_date"]);start=pd.Timestamp({start!r});end=pd.Timestamp({end!r});repaid=journal[journal["payment_date"].between(start,end)&journal["payment_date"].gt(journal["order_date"])]["amount"].sum();placed=inv[inv["order_date"].between(start,end)];same=journal[journal["payment_date"].eq(journal["order_date"])].groupby("order_id")["amount"].sum();added=(placed["total"]-placed["order_id"].map(same).fillna(0)).clip(lower=0).sum();print({{"customer":hits["customer_name"].tolist(),"placed":len(placed)}});answer("list",[round_money(added),round_money(repaid)])'''


def price_effect(question, raw_price_table, product_column, date_column, new_price_column, days):
    return product_prelude(question) + f'''codes=product_codes();history=tables[{raw_price_table!r}].copy();history[{date_column!r}]=pd.to_datetime(history[{date_column!r}],errors="raise");catalog=tables["dm_sales"][["product_code","product_name"]].drop_duplicates();target=catalog[catalog["product_code"].isin(codes)]["product_name"].map(fold).iloc[0];raw=history[{product_column!r}].astype(str);history=history[raw.isin(codes)|raw.map(fold).eq(target)].sort_values({date_column!r});change=history.iloc[-1];day=pd.Timestamp(change[{date_column!r}]);sales=tables["dm_sales"].copy();sales["order_date"]=pd.to_datetime(sales["order_date"],errors="raise");sales=sales[sales["is_valid_sale"].fillna(False)&sales["product_code"].isin(codes)];before=sales.loc[sales["order_date"].between(day-pd.Timedelta(days={days}),day-pd.Timedelta(days=1)),"qty_base"].sum();after=sales.loc[sales["order_date"].between(day,day+pd.Timedelta(days={days-1})),"qty_base"].sum();print({{"change_date":str(day.date()),"new_price":float(change[{new_price_column!r}]),"before":float(before),"after":float(after)}});answer("percent",round2(100*(after-before)/before))'''


def standard_revenue(question, start, end):
    return prelude(question) + f'''sales=tables["dm_sales"].copy();sales["order_date"]=pd.to_datetime(sales["order_date"],errors="raise");rows=sales[sales["is_valid_sale"].fillna(False)&sales["order_date"].between(pd.Timestamp({start!r}),pd.Timestamp({end!r}))];print({{"rows":len(rows)}});answer("number",round_money(rows["line_amount"].sum()))'''


def water_price(question, day):
    return product_prelude(question) + f'''sales=tables["dm_sales"].copy();sales["order_date"]=pd.to_datetime(sales["order_date"],errors="raise");rows=sales[sales["is_valid_sale"].fillna(False)&sales["product_code"].isin(product_codes())&sales["order_date"].eq(pd.Timestamp({day!r}))];values=rows["unit_price"].map(round_money).unique();print(values.tolist());answer("number",int(values[0]))'''


def choose(question, hints):
    qid = question["id"]
    periods = hints.get("periods") or []
    span = (min(x["start"] for x in periods), max(x["end"] for x in periods)) if periods else None
    restaurant = {
        "q_0da07cfbc55f":"revenue", "q_233670084b6f":"top_product", "q_311687ae2c21":"best_day",
        "q_483fd47f80e8":"quantity", "q_48fe8e662427":"revenue", "q_54c30a98b2f5":"quantity",
        "q_5950425c2059":"revenue", "q_796cdbc9ba34":"revenue", "q_9b1420ec01b5":"item_revenue",
        "q_9bb2953b4c71":"price", "q_9eb6b6467578":"revenue", "q_a5dfdc133c13":"revenue",
        "q_af1ea83ef086":"revenue", "q_b2cbd2b86b7d":"revenue", "q_b4e634ae09b1":"revenue",
        "q_b57ac2eb26e0":"revenue", "q_c6293f0e92c8":"best_day", "q_ddf91a8fe7e2":"best_day",
        "q_e2d8f7ac70bb":"quantity", "q_f7e4151bca71":"revenue", "q_faf8a2678559":"revenue",
    }
    if qid == "q_48fe8e662427":
        day=pd.Timestamp(question["as_of_date"]);start=day-pd.Timedelta(days=day.weekday());return standard_revenue(question,str(start.date()),str(day.date())),"sales_revenue"
    if qid in restaurant:
        if not span:
            day = pd.Timestamp(question["as_of_date"])
            if "hnay" in question["question"].casefold(): span = (str(day.date()), str(day.date()))
            else:
                start = day - pd.Timedelta(days=day.weekday()); span = (str(start.date()), str(day.date()))
        return restaurant_program(question, *span, restaurant[qid]), "restaurant_raw"
    if qid == "q_12952a011018": return weighted_purchase(question, *span), "weighted_purchase"
    if qid == "q_18a4f2eb5280": return weighted_purchase(question, *span), "weighted_purchase"
    if qid == "q_498456d33c36": return weighted_purchase(question, *span), "weighted_purchase"
    if qid == "q_229f2e23c3c6": return purchase_minus_sales(question, *span, 24), "purchase_minus_sales"
    if qid == "q_a72c4fccfdbd": return purchase_minus_sales(question, *span, 30), "purchase_minus_sales"
    if qid == "q_d99a85034d64": return purchase_minus_sales(question, *span, 30), "purchase_minus_sales"
    if qid in {"q_8217870b6fa8", "q_0b576981b592"}: return top_profit(question, *span), "top_profit"
    if qid == "q_2a79a2115ada": return expiry_products(question, *span), "expiry"
    if qid == "q_ab998f9ea093": return expiry_products(question, *span), "expiry"
    if qid == "q_42f55486f412": return inventory_value(question), "inventory_value"
    if qid == "q_43bd6fa219e8": return debt_customer_count(question, span[1]), "debt_count"
    if qid == "q_97378cee7c0e": return debt_cashflow(question, *span), "debt_cashflow"
    if qid == "q_b405c244f41b": return current_inventory(question, 1, 4), "inventory"
    if qid == "q_e07c3a1669e0": return reconstructed_yumangel(question, question["as_of_date"]), "inventory_history"
    factors = {"q_20e776dd4755":30, "q_302e0a7d6e89":10, "q_3aae102f4eb2":24, "q_b1ded3f92782":10, "q_d2b4f14d86e8":10, "q_fe14e521d3e0":24}
    if qid in factors: return reconstructed_inventory(question, question["as_of_date"], factors[qid]), "inventory_history"
    if qid == "q_3fe3f0931b71": return price_effect(question,"lich_su_gia","MaHangHoa","NgayApDung","GiaBanLe",14), "price_effect"
    if qid == "q_435acb306c2e": return price_effect(question,"BanHang_LichSuGia","Sản phẩm","Ngày áp dụng","Giá mới",30), "price_effect"
    if qid == "q_f1a0aa1323c0": return water_price(question, span[0]), "price"
    raise KeyError(qid)


def messages(question, code, rules, schema, family):
    system = system_prompt(rules) + "\n" + contract_instruction("code")
    user = json.dumps({"question": question["question"], "as_of_date": question["as_of_date"], "actual_sandbox_schema": schema, "family": family}, ensure_ascii=False)
    return [{"role":"system","content":system},{"role":"user","content":user+"\n"+TASKS["code"]},{"role":"assistant","content":code}]


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--out",type=Path,default=REPO/"training/round4_final45_v1");args=parser.parse_args()
    if args.out.exists(): raise FileExistsError(args.out)
    args.out.mkdir(parents=True)
    target={x["id"] for x in json.loads(REMAINING.read_text(encoding="utf-8"))}
    questions={q["id"]:q for q in read_jsonl(POOL/"questions.jsonl") if q["id"] in target};gold={x["id"]:x for x in read_jsonl(POOL/"answers.jsonl") if x["id"] in target}
    calendar=pd.read_csv(POOL/"calendar.csv");rules=(POOL/"rulebook.md").read_text(encoding="utf-8-sig");boxes={};records=[];report=[]
    try:
        for index,question in enumerate(questions.values(),1):
            qid=question["id"];business=question["business_id"]
            try:
                if business not in boxes: boxes[business]=Sandbox(DATA/business,calendar,rules)
                hints=parse_time_expr(question["question"],question["as_of_date"],calendar);code,family=choose(question,hints);compile(code,"<round4-final45>","exec")
                runs=[boxes[business].run(code,question["as_of_date"],60,evidence_hints=hints) for _ in range(2)]
                if any(r.get("error") or not r.get("answer") or not matches(r["answer"],gold[qid]) for r in runs): raise ValueError(str([(r.get("error"),r.get("answer")) for r in runs])[:1200])
                if runs[0]["answer"]!=runs[1]["answer"]: raise ValueError("nondeterministic")
                flags=set(structural_flags(code,runs[0]["answer"],qid,business))
                if flags: raise ValueError("flags: "+str(flags))
                digest=sha(code);records.append({"record_id":sha("round4-final45-v1:"+qid+digest)[:24],"source_id":qid,"business_id":business,"task":"generation","source_weight":1.0,"messages":messages(question,code,rules,boxes[business].execution_schema,family),"provenance":{"teacher":"openai-codex-final45-compiler-v1","family":family,"program_sha256":digest},"quality":{"gold_match":True,"replayed_twice":True,"flags":[]}});report.append({"source_id":qid,"status":"accepted","family":family,"answer":runs[0]["answer"]})
            except Exception as exc: report.append({"source_id":qid,"status":"rejected","reason":str(exc)[:1600]})
            print(f"[{index}/{len(questions)}] final45; accepted={len(records)}",flush=True)
    finally:
        for box in boxes.values(): box.close()
    write(args.out/"sft_final45.jsonl",records);write(args.out/"report.jsonl",report)
    manifest={"version":"round4-final45-v1","candidates":len(questions),"accepted":len(records),"rejected":len(questions)-len(records),"families":dict(Counter(r["provenance"]["family"] for r in records)),"gold_policy":"accept/reject only; no reference answers embedded","output_sha256":sha((args.out/"sft_final45.jsonl").read_bytes())}
    (args.out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8");print(json.dumps(manifest,ensure_ascii=False,indent=2))


if __name__=="__main__": main()
