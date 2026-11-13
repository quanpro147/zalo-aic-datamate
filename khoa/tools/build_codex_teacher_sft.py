"""Create Codex-authored reference programs for the frozen 74 hard train sources.

No model API is used.  Each program is generated from an explicit metric spec,
then parsed by Python, executed twice in the production sandbox and retained
only when both executions match frozen gold.  Unsupported/ambiguous sources are
reported rather than converted into answer literals.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from datamate.contracts import contract_instruction
from datamate.sandbox import Sandbox
from datamate.sop import parse_time_expr
from evaluate import matches, read_jsonl
from build_pilot_training_records import messages_for, structural_flags, write_jsonl


RUN = ROOT / "results/collect1319_g4_coder_20261108_145817_172190"
COLLECTION = REPO / "training/collect1319_v1"
HARD = REPO / "training/teacher_v1/hard_collect1319_ids.jsonl"
POOL = COLLECTION / "postprocess_gold"


def month(year, value):
    start = pd.Timestamp(year, value, 1)
    return str(start.date()), str((start + pd.offsets.MonthEnd()).date())


def code_prelude(start, end):
    return f"""# PLAN: filter audited valid sales by the requested inclusive period; aggregate at the requested grain.
sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
selected = sales[sales['is_valid_sale'].fillna(False) & sales['order_date'].between(pd.Timestamp({start!r}), pd.Timestamp({end!r}))].copy()
"""


def unit_sum(start, end, unit):
    return code_prelude(start, end) + f"""selected = selected[selected['base_unit'].astype(str).str.casefold().eq({unit.casefold()!r})]
result = float(pd.to_numeric(selected['qty_base'], errors='raise').sum())
print({{'rows': len(selected), 'base_units': selected['base_unit'].dropna().unique().tolist()[:10]}})
answer('number', int(result) if result.is_integer() else round2(result))"""


def product_qty(start, end, product, unit_col="qty_base"):
    return code_prelude(start, end) + f"""import unicodedata
def fold(value):
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(value).casefold()) if unicodedata.category(ch) != 'Mn')
target = fold({product!r})
matching_codes = selected.loc[selected['product_name'].map(fold).str.contains(target, regex=False), 'product_code'].dropna().unique()
items = selected[selected['product_code'].isin(matching_codes)]
result = float(pd.to_numeric(items[{unit_col!r}], errors='raise').sum())
print({{'rows': len(items), 'products': items['product_name'].dropna().unique().tolist()[:10]}})
answer('number', int(result) if result.is_integer() else round2(result))"""


def revenue(start, end, column=None, value=None, percent=False):
    body = code_prelude(start, end)
    if column:
        body += f"filtered = selected[selected[{column!r}].astype(str).str.casefold().eq({str(value).casefold()!r})]\n"
    else:
        body += "filtered = selected\n"
    body += "total = float(pd.to_numeric(selected['line_amount'], errors='raise').sum())\npart = float(pd.to_numeric(filtered['line_amount'], errors='raise').sum())\nprint({'all_rows':len(selected),'filtered_rows':len(filtered),'total':total,'part':part})\n"
    body += "answer('percent', round2(100*part/total))" if percent else "answer('number', round_money(part))"
    return body


def order_count(start, end, status=None, shift=None):
    extra = ""
    predicate = "orders['is_valid_sale'].fillna(False)"
    if status == "huy":
        predicate = "orders['status_kind'].astype(str).eq('huy')"
    if shift == "afternoon":
        extra = "orders = orders[orders['order_ts'].dt.hour.between(14, 21)]\n"
    return f"""# PLAN: count distinct order IDs at order grain in the exact inclusive period.
orders = tables['dm_orders'].copy()
orders['order_date'] = pd.to_datetime(orders['order_date'], errors='coerce')
orders['order_ts'] = pd.to_datetime(orders['order_ts'], errors='coerce')
orders = orders[orders['order_date'].between(pd.Timestamp({start!r}), pd.Timestamp({end!r}))]
{extra}orders = orders[{predicate}]
result = int(orders['order_id'].nunique())
print({{'rows':len(orders),'orders':result}})
answer('number', result)"""


def customer_counts(start, end, threshold, percent=False):
    typ = "percent" if percent else "number"
    result = "round2(100 * qualified / total)" if percent else "int(qualified)"
    return f"""# PLAN: use one row per valid order, exclude anonymous customers, then count distinct orders per customer.
orders = tables['dm_orders'].copy()
orders['order_date'] = pd.to_datetime(orders['order_date'], errors='coerce')
orders = orders[orders['is_valid_sale'].fillna(False) & orders['order_date'].between(pd.Timestamp({start!r}), pd.Timestamp({end!r}))]
orders = orders[orders['customer_key'].astype(str).str.strip().ne('')]
counts = orders.groupby('customer_key')['order_id'].nunique()
total = int(len(counts)); qualified = int((counts >= {threshold}).sum())
print({{'customers':total,'qualified':qualified,'distribution':counts.value_counts().sort_index().to_dict()}})
answer({typ!r}, {result})"""


def top_customer(start, end, by="orders", top=1):
    metric = "sales.groupby('customer_key')['order_id'].nunique()" if by == "orders" else "sales.groupby('customer_key')['line_amount'].sum()"
    sales_setup = code_prelude(start, end)
    return sales_setup + f"""sales = selected[selected['customer_key'].astype(str).str.strip().ne('')]
metric = {metric}
names = (sales.dropna(subset=['customer_name']).groupby('customer_key')['customer_name'].agg(lambda s: s.value_counts().index[0]))
ranked = (metric.rename('metric').to_frame().join(names.rename('name')).reset_index().sort_values(['metric','customer_key'], ascending=[False,True]))
values = ranked.head({top})['name'].astype(str).tolist()
print(ranked.head({top}).to_dict('records'))
answer({'string' if top == 1 else 'list'!r}, values[0] if {top} == 1 else values)"""


def top_products(start, end, top):
    return code_prelude(start, end) + f"""selected = selected[~selected['product_name'].astype(str).str.casefold().eq('phí phục vụ'.casefold())]
metric = selected.groupby('product_code')['qty_base'].sum()
names = selected.groupby('product_code')['product_name'].agg(lambda s: s.value_counts().index[0])
ranked = metric.rename('metric').to_frame().join(names.rename('name')).reset_index().sort_values(['metric','product_code'], ascending=[False,True])
values = ranked.head({top})['name'].astype(str).tolist()
print(ranked.head({top}).to_dict('records'))
answer('list', values)"""


def daily_revenue_days(start, end, threshold):
    return code_prelude(start, end) + f"""daily = selected.groupby(selected['order_date'].dt.date)['line_amount'].sum()
result = int((daily >= {threshold}).sum())
print(daily.sort_index().to_dict())
answer('number', result)"""


def product_order_threshold(start, end, threshold):
    return code_prelude(start, end) + f"""selected = selected[~selected['product_name'].astype(str).str.casefold().eq('phí phục vụ'.casefold())]
counts = selected.groupby('product_code')['order_id'].nunique()
result = int((counts >= {threshold}).sum())
print(counts.sort_values(ascending=False).head(20).to_dict())
answer('number', result)"""


def avg_order(start, end):
    return code_prelude(start, end) + """per_order = selected.groupby('order_id')['line_amount'].sum()
result = float(per_order.mean())
print({'orders':len(per_order),'revenue':float(per_order.sum()),'average':result})
answer('number', round_money(result))"""


def order_value_threshold(start, end, threshold):
    return code_prelude(start, end) + f"""per_order = selected.groupby('order_id')['line_amount'].sum()
result = int((per_order >= {threshold}).sum())
print({{'orders':len(per_order),'qualified':result}})
answer('number', result)"""


def slow_products(start, end):
    return f"""# PLAN: products sold before the period minus products sold during the period, using valid sales only.
sales = tables['dm_sales'].copy(); sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
sales = sales[sales['is_valid_sale'].fillna(False) & ~sales['product_name'].astype(str).str.casefold().eq('phí phục vụ'.casefold())]
prior = set(sales.loc[sales['order_date'] < pd.Timestamp({start!r}), 'product_code'].dropna())
current = set(sales.loc[sales['order_date'].between(pd.Timestamp({start!r}), pd.Timestamp({end!r})), 'product_code'].dropna())
result = len(prior - current)
print({{'prior':len(prior),'current':len(current),'slow':result}})
answer('number', int(result))"""


def group_share(start, end, group):
    return code_prelude(start, end) + f"""total = float(selected['line_amount'].sum())
part = float(selected.loc[selected['group'].astype(str).str.casefold().eq({group.casefold()!r}), 'line_amount'].sum())
print({{'total':total,'part':part}})
answer('percent', round2(100*part/total))"""


def debt_at(cutoff, count_customers=False):
    final = "int(open_rows.loc[open_rows['customer_key'].astype(str).str.strip().ne(''), 'customer_key'].nunique())" if count_customers else "round_money(open_rows['balance'].sum())"
    return f"""# PLAN: invoice debt is positive unpaid grand total at cutoff; cancelled/COD orders are excluded.
invoices = tables['dm_debt_invoices'].copy(); receipts = tables['dm_debt_receipts'].copy()
invoices['order_date'] = pd.to_datetime(invoices['order_date'], errors='coerce')
receipts['payment_date'] = pd.to_datetime(receipts['payment_date'], errors='coerce')
invoices = invoices[invoices['order_date'].le(pd.Timestamp({cutoff!r})) & ~invoices['status_kind'].astype(str).eq('huy') & ~invoices['pay_kind'].astype(str).eq('cod')]
receipts = receipts[receipts['payment_date'].le(pd.Timestamp({cutoff!r}))]
paid = receipts.groupby('order_id')['amount'].sum()
invoices['paid'] = invoices['order_id'].map(paid).fillna(0)
invoices['balance'] = (pd.to_numeric(invoices['total'], errors='raise') - invoices['paid']).clip(lower=0)
open_rows = invoices[invoices['balance'].gt(0)]
result = {final}
print({{'open_invoices':len(open_rows),'balance':float(open_rows['balance'].sum())}})
answer('number', result)"""


def purchase_average(start, end, product):
    return f"""# PLAN: resolve product code from sales catalogue, then quantity-weight purchase unit prices over non-cancelled receipts.
sales = tables['dm_sales']; codes = sales.loc[sales['product_name'].astype(str).str.casefold().str.contains({product.casefold()!r}, regex=False), 'product_code'].dropna().unique()
lines = tables['dm_purchase_lines'].copy(); headers = tables['dm_purchase_headers'][['purchase_id','is_cancelled']]
lines['purchase_date'] = pd.to_datetime(lines['purchase_date'], errors='coerce')
lines = lines.merge(headers, on='purchase_id', how='left', validate='m:1')
selected = lines[lines['product_code'].isin(codes) & lines['purchase_date'].between(pd.Timestamp({start!r}), pd.Timestamp({end!r})) & ~lines['is_cancelled'].fillna(False)]
qty = float(pd.to_numeric(selected['qty'], errors='raise').sum()); amount = float(pd.to_numeric(selected['line_amount'], errors='raise').sum())
print({{'codes':codes.tolist(),'rows':len(selected),'qty':qty,'amount':amount}})
answer('number', round_money(amount/qty))"""


def price_effect(product, new_price, days):
    return f"""# PLAN: find the first history event at the requested higher price; compare equal valid-sales windows in base units.
history = tables['BanHang_LichSuGia'].copy(); history['Ngày áp dụng'] = pd.to_datetime(history['Ngày áp dụng'], errors='coerce')
events = history[history['Sản phẩm'].astype(str).str.casefold().str.contains({product.casefold()!r}, regex=False) & pd.to_numeric(history['Giá mới'], errors='coerce').eq({new_price})].sort_values('Ngày áp dụng')
change = events.iloc[0]; code = change['Mã sản phẩm']; day = change['Ngày áp dụng']
sales = tables['dm_sales'].copy(); sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
sales = sales[sales['is_valid_sale'].fillna(False) & sales['product_code'].eq(code)]
before = float(sales.loc[sales['order_date'].between(day-pd.Timedelta(days={days}), day-pd.Timedelta(days=1)), 'qty_base'].sum())
after = float(sales.loc[sales['order_date'].between(day, day+pd.Timedelta(days={days-1})), 'qty_base'].sum())
print({{'change_date':str(day.date()),'before':before,'after':after}})
answer('percent', round2(100*(after-before)/before))"""


def purchase_minus_sales(start, end, product):
    return f"""# PLAN: convert purchases to the product base unit, subtract valid sold base quantity in the same period.
sales = tables['dm_sales'].copy(); sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
codes = sales.loc[sales['product_name'].astype(str).str.casefold().str.contains({product.casefold()!r}, regex=False), 'product_code'].dropna().unique()
purchase = tables['dm_purchase_lines'].copy(); purchase['purchase_date'] = pd.to_datetime(purchase['purchase_date'], errors='coerce')
headers = tables['dm_purchase_headers'][['purchase_id','is_cancelled']]
purchase = purchase.merge(headers,on='purchase_id',how='left',validate='m:1')
purchase = purchase[purchase['product_code'].isin(codes) & purchase['purchase_date'].between(pd.Timestamp({start!r}),pd.Timestamp({end!r})) & ~purchase['is_cancelled'].fillna(False)]
conversion = tables['DanhSachDonViTinh']; factor = conversion.loc[conversion['Mã hàng'].isin(codes)].set_index('ĐVT')['Quy đổi'].to_dict()
purchase_base = sum(float(row.qty) * float(factor.get(row.unit, 1)) for row in purchase.itertuples())
sold = float(sales.loc[sales['product_code'].isin(codes) & sales['is_valid_sale'].fillna(False) & sales['order_date'].between(pd.Timestamp({start!r}),pd.Timestamp({end!r})), 'qty_base'].sum())
print({{'codes':codes.tolist(),'purchased_base':purchase_base,'sold_base':sold}})
answer('number', int(purchase_base-sold))"""


def inventory_balance(product, large_unit=None):
    output = "answer('number', int(stock))" if large_unit is None else f"""conversion = tables['DanhSachQuyDoi']
factor_rows = conversion[conversion['Tên sản phẩm'].astype(str).str.casefold().eq({product.casefold()!r}) & conversion['Đơn vị quy đổi'].astype(str).str.casefold().eq({large_unit.casefold()!r})]
factor = int(factor_rows.iloc[0]['Tỉ lệ quy đổi'])
answer('list', [int(stock // factor), int(stock % factor)])"""
    return f"""# PLAN: stock equals received lot quantity minus actual quantity still out; cancelled movements are ignored and returned quantity is restored.
catalog = tables['DanhSachSanPham']; product_row = catalog[catalog['Tên sản phẩm'].astype(str).str.casefold().eq({product.casefold()!r})].iloc[0]
sku = product_row['Mã SKU']; purchases = tables['DonNhapHang_ChiTiet']; product_purchases = purchases[purchases['Mã SKU'].eq(sku)]
lots = product_purchases['Mã lô'].dropna().unique(); received = float(pd.to_numeric(product_purchases['Số lượng nhập'], errors='raise').sum())
movements = tables['DonHang_Lo'][tables['DonHang_Lo']['Mã lô'].isin(lots)].copy()
orders = tables['dm_orders'][['order_id','status_kind']]
movements = movements.merge(orders, left_on='Mã đơn hàng', right_on='order_id', how='left', validate='m:1')
movements = movements[movements['status_kind'].isin(['hoan_thanh','dang_giao','tra'])]
outstanding = (pd.to_numeric(movements['Số lượng'], errors='raise') - pd.to_numeric(movements['Số lượng trả'], errors='coerce').fillna(0)).sum()
stock = received - float(outstanding)
print({{'sku':sku,'received':received,'outstanding':float(outstanding),'stock':stock}})
{output}"""


def debt_changes(start, end, customer):
    return f"""# PLAN: new debt is unpaid-on-purchase-day amount of debt orders placed in period; repayment is later receipts occurring in period.
import unicodedata
def fold(value):
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(value).casefold()) if unicodedata.category(ch) != 'Mn').replace('đ','d')
invoices = tables['dm_debt_invoices'].copy(); receipts = tables['dm_debt_receipts'].copy()
invoices['order_date'] = pd.to_datetime(invoices['order_date'], errors='coerce'); receipts['payment_date'] = pd.to_datetime(receipts['payment_date'], errors='coerce')
invoices = invoices[invoices['customer_name'].map(fold).str.contains(fold({customer!r}), regex=False) & ~invoices['status_kind'].astype(str).eq('huy') & invoices['pay_kind'].astype(str).eq('ghi_no')]
receipts = receipts[receipts['order_id'].isin(invoices['order_id'])]
joined = receipts.merge(invoices[['order_id','order_date']], on='order_id', how='left', validate='m:1')
same_day = joined[joined['payment_date'].dt.date.eq(joined['order_date'].dt.date)].groupby('order_id')['amount'].sum()
new_orders = invoices[invoices['order_date'].between(pd.Timestamp({start!r}), pd.Timestamp({end!r}))].copy()
new_orders['same_day_paid'] = new_orders['order_id'].map(same_day).fillna(0)
new_debt = float((new_orders['total'] - new_orders['same_day_paid']).sum())
later = joined[~joined['payment_date'].dt.date.eq(joined['order_date'].dt.date) & joined['payment_date'].between(pd.Timestamp({start!r}), pd.Timestamp({end!r}))]
repaid = float(later['amount'].sum())
print({{'orders':new_orders['order_id'].tolist(),'new_debt':new_debt,'repaid':repaid}})
answer('list', [round_money(new_debt), round_money(repaid)])"""


SPECS = {}
def add(ids, builder):
    for qid in ids.split(): SPECS[qid] = builder


# Unit/product quantities.
add("q_2646a315a83f", lambda: unit_sum("2026-08-03", "2026-08-09", "m3"))
add("q_e51a6496ab23", lambda: unit_sum("2025-11-20", "2025-11-26", "cây"))
add("q_aa330a8cbd4e", lambda: unit_sum("2025-07-08", "2025-07-08", "lon"))
add("q_8848e665f8d1", lambda: unit_sum("2026-03-16", "2026-03-22", "ly"))
add("q_9da820e20d62", lambda: unit_sum("2025-09-04", "2025-09-04", "cây"))
for qid, args in {
    "q_1885ab61433f": ("2025-08-01","2025-08-31","Bánh tiramisu"),
    "q_a16dfe4b7804": ("2025-04-01","2025-04-30","(M)"),
    "q_b0687f344c46": ("2025-11-01","2025-11-30","Gỏi khoai môn hải sản"),
    "q_181cc188c78a": ("2025-05-01","2025-05-31","Má heo nướng nước mắm"),
    "q_ce4eddbf26f2": ("2026-02-01","2026-02-28","Rau muống xào tỏi"),
    "q_4103fb4b4b98": ("2025-01-01","2025-01-31","Ba chỉ chiên cháy cạnh"),
    "q_6ef1743ece30": ("2026-02-01","2026-02-28","Đậu que xào tỏi"),
}.items(): add(qid, lambda a=args: product_qty(*a))

# Revenue and shares.
for qid,args in {
    "q_ea0e86f37bab": ("2026-04-01","2026-04-30",None,None,False),
    "q_f1bfb1c1ea00": ("2025-12-01","2025-12-31","channel","zalo",True),
    "q_b4c7592651f9": ("2026-01-01","2026-01-31","channel","counter",False),
    "q_37c963b963ef": ("2025-09-01","2025-09-30","pay_kind","chuyen_khoan",False),
    "q_3391a2ab7a86": ("2026-08-01","2026-08-14","pay_kind","tien_mat",False),
    "q_63ebf4ee8900": ("2025-03-01","2025-03-31","channel","counter",False),
    "q_5c9cf907f474": ("2026-05-01","2026-05-29","channel","zalo",True),
    "q_eca9d1170a2b": ("2026-03-01","2026-03-31","pay_kind","cod",False),
    "q_06340b45abc6": ("2026-05-01","2026-05-31","channel","counter",False),
    "q_cd5692898ae3": ("2025-10-01","2025-10-31","pay_kind","chuyen_khoan",True),
    "q_4cbb6b73939c": ("2025-04-01","2025-04-30","pay_kind","chuyen_khoan",True),
}.items(): add(qid, lambda a=args: revenue(*a))
add("q_7bc2fd7c15a3", lambda: group_share("2025-05-01","2025-05-31","dị ứng"))
add("q_cc989ac5d7a0", lambda: debt_at("2025-04-12", True))
add("q_59ababa26d62", lambda: debt_at("2025-04-11", False))
add("q_d7dbc4edf96e", lambda: debt_at("2025-10-17", False))
add("q_4ec4fbaa445b", lambda: purchase_average("2025-02-01","2025-02-28","Hapacol 150 hộp 24 gói"))
add("q_eb86182b21dd", lambda: price_effect("Decolgen Forte", 1400, 14))
add("q_4587f4162dc9", lambda: price_effect("Prospan siro ho chai 100ml", 97500, 30))
add("q_97654148d172", lambda: purchase_minus_sales("2025-10-01","2025-10-31","Bánh croissant"))
add("q_4ac933ecda53", lambda: inventory_balance("V.Rohto Vitamin nhỏ mắt lọ 13ml"))
add("q_4deb7fd6f277", lambda: inventory_balance("Savi Losartan 50mg hộp 3 vỉ x 10 viên", "hộp"))
add("q_e3047e65e537", lambda: inventory_balance("Clorpheniramin 4mg DHG hộp 10 vỉ x 20 viên", "hộp"))
add("q_3fc34d6baada", lambda: inventory_balance("Cetirizin 10mg Domesco hộp 10 vỉ x 10 viên", "vỉ"))
add("q_d93c57f6fc7a", lambda: inventory_balance("Kẹo ngậm Bổ phế Nam Hà Candy hộp 10 vỉ x 8 viên", "vỉ"))
add("q_7c5414be23f4", lambda: debt_changes("2025-02-01","2025-02-28","Phung Dat Trang"))

# Order counts, customer metrics and rankings.
for qid,args in {
    "q_cee803637a3f": ("2025-11-01","2025-11-30","huy",None),
    "q_1af02cd5fe06": ("2026-04-13","2026-04-13",None,None),
    "q_b2ea104e22e6": ("2026-04-01","2026-06-30",None,None),
    "q_b9ea84cf52bb": ("2025-09-24","2025-09-24",None,None),
    "q_a61172c8c90e": ("2025-09-11","2025-09-11",None,None),
    "q_9a5b6712d6b1": ("2025-08-18","2025-08-24",None,"afternoon"),
    "q_8923e2fd6815": ("2026-07-02","2026-07-02",None,None),
}.items(): add(qid, lambda a=args: order_count(*a))
for qid,args in {
    "q_cee10542ac3a": ("2026-07-01","2026-07-31",4,True),
    "q_16d431fce5d6": ("2026-05-01","2026-05-31",4,True),
    "q_f2fa231f8444": ("2026-01-01","2026-01-31",4,True),
    "q_2c3829aa0f16": ("2026-02-01","2026-02-28",6,True),
    "q_ed21efdd6942": ("2025-12-01","2025-12-31",3,False),
    "q_028dcfb561ea": ("2026-06-01","2026-06-30",4,True),
    "q_6501ddf05b36": ("2025-07-01","2025-07-31",6,False),
    "q_a8d6ce3ffc4e": ("2026-04-01","2026-04-30",4,False),
    "q_a8441d838909": ("2026-08-01","2026-08-31",5,True),
    "q_8b26c18bfb11": ("2025-04-01","2025-04-30",4,False),
}.items(): add(qid, lambda a=args: customer_counts(*a))
for qid,args in {
    "q_47f3584a37c9": ("2025-07-01","2025-07-31","spend",1),
    "q_e4fe38fbebb9": ("2025-06-30","2025-07-06","spend",1),
    "q_5db586652e91": ("2025-04-01","2025-04-30","spend",3),
    "q_afedc107ddb1": ("2026-01-01","2026-01-31","orders",1),
    "q_c94db87bb51b": ("2025-06-01","2025-06-30","orders",1),
    "q_210839280113": ("2026-08-01","2026-08-31","orders",1),
    "q_79f2204dc4f9": ("2026-01-26","2026-02-01","spend",1),
    "q_12acf57a8170": ("2025-10-01","2025-10-31","orders",1),
    "q_de25efb21b9a": ("2025-05-01","2025-05-31","orders",1),
}.items(): add(qid, lambda a=args: top_customer(*a))

# Product rankings/counts and other deterministic aggregations.
add("q_6af0bd86e70d", lambda: top_products("2025-11-01","2025-11-30",3))
for qid,args in {
    "q_446a146d3418": ("2025-02-01","2025-02-28",61),
    "q_ba298d899d0e": ("2025-04-01","2025-04-30",231),
    "q_5d2832a3d41e": ("2025-08-01","2025-08-31",187),
    "q_2d6cd51e8c40": ("2025-07-01","2025-07-31",202),
}.items(): add(qid, lambda a=args: product_order_threshold(*a))
add("q_402ecd8d8980", lambda: daily_revenue_days("2026-06-01","2026-06-30",8600000))
add("q_9ad226a1d120", lambda: daily_revenue_days("2025-09-01","2025-09-30",7900000))
add("q_e20aeef40c7f", lambda: avg_order("2025-11-01","2025-11-30"))
add("q_afbd14ac29de", lambda: order_value_threshold("2025-11-01","2025-11-30",290000))
add("q_33d62334679f", lambda: slow_products("2025-10-05","2025-10-11"))
add("q_287292f3f5e1", lambda: slow_products("2026-06-20","2026-06-26"))


def archived_prompt(entry, log):
    chunk = entry["chunk"]
    system = (RUN / "chunks" / chunk / "system_prompt.txt").read_text(encoding="utf-8")
    rulebook = (COLLECTION / "chunks" / chunk / "rulebook.md").read_text(encoding="utf-8-sig")
    candidates = [event for event in log.get("events", [])
                  if event.get("stage") == "code" and (event.get("payload") or {}).get("route_family") == "decomposition"
                  and not ((event.get("payload") or {}).get("feedback") or {})]
    if len(candidates) != 1:
        candidates = [event for event in log.get("events", []) if event.get("stage") == "code"
                      and not ((event.get("payload") or {}).get("feedback") or {})]
    if not candidates:
        raise ValueError("No attempt-1 code prompt")
    messages = None
    for event in candidates:
        try:
            messages = messages_for(log, event, system, rulebook)[:2]
            break
        except ValueError:
            continue
    if messages is None:
        for event in log.get("events", []):
            if event.get("stage") != "code" or ((event.get("payload") or {}).get("feedback") or {}):
                continue
            try:
                messages = messages_for(log, event, system, rulebook)[:2]
                break
            except ValueError:
                continue
    if messages is None:
        raise ValueError("Missing assistant completion")
    suffix = "\n" + contract_instruction("code")
    if not messages[0]["content"].endswith(suffix):
        messages[0]["content"] += suffix
    return messages


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--data_dir", type=Path, default=REPO / "data_raw/train/data")
    args = parser.parse_args()
    if args.out.exists(): raise FileExistsError(args.out)
    hard = read_jsonl(HARD); questions = {row["id"]:row for row in read_jsonl(POOL/"questions.jsonl")}
    gold = {row["id"]:row for row in read_jsonl(POOL/"answers.jsonl")}
    rules = (POOL/"rulebook.md").read_text(encoding="utf-8-sig"); calendar = pd.read_csv(POOL/"calendar.csv")
    records=[]; report=[]; sandboxes={}
    try:
        for index,entry in enumerate(hard,1):
            qid=entry["id"]; q=questions[qid]
            if qid not in SPECS:
                report.append({"source_id":qid,"status":"unsupported","reason":"No defensible Codex metric spec yet"}); continue
            try:
                code=SPECS[qid](); compile(code,"<codex-teacher>","exec")
                flags=structural_flags(code,{"type":gold[qid]["type"],"answer":None},qid,q["business_id"])
                flags=[flag for flag in flags if flag!="empty_output_needs_review"]
                if flags: raise ValueError("structural flags: "+str(flags))
                if q["business_id"] not in sandboxes:
                    sandboxes[q["business_id"]]=Sandbox(args.data_dir/q["business_id"],calendar,rules)
                hints=parse_time_expr(q["question"],q["as_of_date"],calendar)
                first=sandboxes[q["business_id"]].run(code,q["as_of_date"],30,evidence_hints=hints)
                second=sandboxes[q["business_id"]].run(code,q["as_of_date"],30,evidence_hints=hints)
                if first.get("error") or not first.get("answer") or not matches(first["answer"],gold[qid]):
                    raise ValueError("gold mismatch: "+str(first.get("error") or first.get("answer")))
                if second.get("error") or not second.get("answer") or not matches(second["answer"],gold[qid]):
                    raise ValueError("second replay mismatch")
                log_path=RUN/"chunks"/entry["chunk"]/"logs"/(qid+".json"); log=json.loads(log_path.read_text(encoding="utf-8"))
                messages=archived_prompt(entry,log)+[{"role":"assistant","content":code}]
                record_id=hashlib.sha256(("codex-teacher-v1:"+qid+":"+hashlib.sha256(code.encode()).hexdigest()).encode()).hexdigest()[:24]
                records.append({"record_id":record_id,"source_id":qid,"business_id":q["business_id"],"task":"generation","source_weight":1.0,
                                "messages":messages,"provenance":{"teacher":"openai-codex-gpt-5.6","teacher_pass":"authored_verified","family":"decomposition","log_sha256":hashlib.sha256(log_path.read_bytes()).hexdigest()},
                                "quality":{"gold_match":True,"replayed":True,"flags":[]}})
                report.append({"source_id":qid,"status":"accepted","prediction":first["answer"]})
            except Exception as exc:
                report.append({"source_id":qid,"status":"rejected","reason":str(exc)[:1000]})
            print(f"[{index}/{len(hard)}] Codex teacher; accepted={len(records)}",flush=True)
    finally:
        for sandbox in sandboxes.values(): sandbox.close()
    args.out.mkdir(parents=True); write_jsonl(args.out/"sft_codex_verified.jsonl",records); write_jsonl(args.out/"report.jsonl",report)
    manifest={"version":"codex-teacher-sft-v1","teacher":"openai-codex-gpt-5.6","hard_sources":len(hard),"authored_specs":len(SPECS),
              "accepted":len(records),"rejected":sum(r["status"]=="rejected" for r in report),"unsupported":sum(r["status"]=="unsupported" for r in report),
              "tasks":dict(Counter(r["task"] for r in records)),"semantic_review_complete":False,
              "sft_sha256":hashlib.sha256((args.out/"sft_codex_verified.jsonl").read_bytes()).hexdigest()}
    (args.out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False,indent=2),flush=True)


if __name__=="__main__": main()
