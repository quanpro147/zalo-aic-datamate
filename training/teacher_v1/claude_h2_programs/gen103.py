from pathlib import Path
out = Path('progs')
def cust(qid, start, end, n, pct):
    final = ("share = round2(100 * qualified / buyers) if buyers else None\n"
             "print({'buyers': buyers, 'qualified': qualified, 'share_percent': share})\n"
             "answer('percent', share)") if pct else \
            ("print({'buyers': buyers, 'qualified': qualified})\nanswer('number', qualified)")
    out.joinpath(qid + '.py').write_text(f"""# PLAN: count revenue orders (not cancelled, not returned) placed {start}..{end}.
# PLAN: a customer is the normalized name on the order; walk-in orders (Khách lẻ) have no customer.
# PLAN: count distinct orders per customer, then customers with >= {n} orders{' over all buyers' if pct else ''}.
orders = tables['dm_orders'].copy()
orders['order_date'] = pd.to_datetime(orders['order_date'], errors='coerce')
period = orders[orders['order_date'].between(pd.Timestamp('{start}'), pd.Timestamp('{end}'))]
valid = period[period['is_valid_sale'].fillna(False)]
print({{'orders_in_period': int(period['order_id'].nunique()), 'valid_orders': int(valid['order_id'].nunique())}})
named = valid[valid['customer_key'].astype(str).str.strip().ne('')]
per_customer = named.groupby('customer_key')['order_id'].nunique()
print(per_customer.value_counts().sort_index().to_dict())
buyers = int(len(per_customer))
qualified = int((per_customer >= {n}).sum())
{final}
""", encoding='utf-8')
cust('q_660dd2abb279', '2025-10-01', '2025-10-31', 4, False)
cust('q_75d48f1bfc6d', '2025-07-01', '2025-07-31', 3, True)
cust('q_d505726596c7', '2025-04-01', '2025-04-30', 4, True)
cust('q_7f283f673cee', '2025-08-01', '2025-08-31', 4, True)
cust('q_8036e34515e9', '2025-09-01', '2025-09-30', 3, True)
cust('q_bf329c45fda4', '2026-02-01', '2026-02-28', 6, True)

def outside(qid, start, end, what):
    out.joinpath(qid + '.py').write_text(f"""# PLAN: the question needs sales in {start}..{end}; check the date range the shop's order file covers.
# PLAN: a period entirely outside the recorded dates is missing data, not zero.
orders = tables['dm_orders'].copy()
orders['order_date'] = pd.to_datetime(orders['order_date'], errors='coerce')
first, last = orders['order_date'].min(), orders['order_date'].max()
inside = orders[orders['order_date'].between(pd.Timestamp('{start}'), pd.Timestamp('{end}'))]
print({{'data_from': str(first.date()), 'data_to': str(last.date()), 'orders_in_requested_period': int(len(inside))}})
if inside.empty:
    unanswerable('Dữ liệu đơn hàng chỉ có từ ' + str(first.date()) + ' đến ' + str(last.date()) + '; {what} nằm ngoài khoảng có dữ liệu')
else:
    raise ValueError('requested period has data; compute the metric instead')
""", encoding='utf-8')
outside('q_5e75fcb3f8ce', '2025-03-01', '2025-03-31', 'tháng 3/2025')
outside('q_f403991d1218', '2025-03-01', '2025-03-31', 'tháng 3/2025')
outside('q_46e6ca519588', '2025-02-01', '2025-02-28', 'tháng 2/2025')
outside('q_cfea850ecaa2', '2025-03-01', '2025-03-31', 'tháng 3/2025')
outside('q_b27e7f53b569', '2025-03-01', '2025-03-31', 'tháng liền trước (3/2025) dùng để so sánh')

def missing(qid, need, cols_desc):
    out.joinpath(qid + '.py').write_text(f"""# PLAN: the question needs {need}; list every released table and its columns.
# PLAN: if no table records it, the shop does not track this information -> unanswerable, not 0.
schema = {{name: list(frame.columns) for name, frame in tables.items()}}
for name, cols in schema.items():
    print(name, cols)
keywords = {cols_desc!r}
hits = {{name: [c for c in cols if any(k in str(c).lower() for k in keywords)] for name, cols in schema.items()}}
hits = {{k: v for k, v in hits.items() if v}}
print({{'matching_columns': hits}})
populated = False
for name, cols in hits.items():
    frame = tables[name]
    for col in cols:
        if frame[col].astype(str).str.strip().replace({{'nan': '', 'None': ''}}).ne('').any():
            populated = True
print({{'populated': populated}})
if not populated:
    unanswerable('Dữ liệu của cửa hàng không ghi {need}')
""", encoding='utf-8')
missing('q_2407aef28946', 'phiếu nhập hàng', ['purchase', 'nhap', 'nhập', 'ncc', 'supplier'])
missing('q_24ed0fa1deca', 'tồn kho và giá vốn', ['inventory', 'tồn', 'ton_kho', 'cost', 'giá vốn'])
missing('q_73fac0fa2e46', 'tồn kho', ['inventory', 'tồn', 'ton_kho', 'stock'])
missing('q_81389e30d95b', 'tồn kho', ['inventory', 'tồn', 'ton_kho', 'stock'])
missing('q_ad432d1062b7', 'tồn kho', ['inventory', 'tồn', 'ton_kho', 'stock'])
missing('q_9f82b2f25fd6', 'giới tính khách hàng', ['gender', 'giới', 'gioi'])
missing('q_ecca6bcc3dfc', 'công nợ, số tiền khách đã trả', ['debt', 'nợ', 'paid', 'đã trả', 'payment'])
