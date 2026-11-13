from pathlib import Path
out = Path(__file__).parent / 'progs109'
out.mkdir(exist_ok=True)

FOLD = """import unicodedata
def fold(text):
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(text).casefold()) if unicodedata.category(ch) != 'Mn').strip()
"""
DEBT_SETUP = """invoices = tables['dm_debt_invoices'].copy()
receipts = tables['dm_debt_receipts'].copy()
invoices['order_date'] = pd.to_datetime(invoices['order_date'], errors='coerce').dt.normalize()
receipts['payment_date'] = pd.to_datetime(receipts['payment_date'], errors='coerce').dt.normalize()
credit = invoices[invoices['pay_kind'].eq('ghi_no') & invoices['status_kind'].ne('huy')]
print({'credit_orders': int(len(credit)), 'receipt_rows': int(len(receipts))})
"""
SALES = """sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
"""


def write(qid, text):
    (out / (qid + '.py')).write_text(text, encoding='utf-8')


def collected(qid, start, end):
    write(qid, f"""# PLAN: debt collection = payments made AFTER the purchase day, dated {start}..{end},
# PLAN: on any non-cancelled credit order (ghi nợ), including older orders and returned orders.
{DEBT_SETUP}paid = receipts.merge(credit[['order_id', 'order_date']], on='order_id', how='inner', validate='m:1')
later = paid[paid['payment_date'] > paid['order_date']]
in_period = later[later['payment_date'].between(pd.Timestamp('{start}'), pd.Timestamp('{end}'))]
print({{'later_payments': int(len(later)), 'in_period_rows': int(len(in_period)), 'orders': int(in_period['order_id'].nunique())}})
answer('number', round_money(in_period['amount'].sum()))
""")


def cust_debt(qid, name, start, end):
    write(qid, f"""# PLAN: find the customer code named {name!r}; only non-cancelled credit (ghi nợ) orders count.
# PLAN: new debt = order total minus what was paid on the purchase day, for orders placed {start}..{end}.
# PLAN: repaid = payments after the purchase day dated {start}..{end}, on any of the customer's credit orders.
{DEBT_SETUP}{FOLD}mine = credit[credit['customer_name'].map(fold).eq(fold({name!r}))]
print({{'customer_codes': sorted(mine['customer_key'].astype(str).unique().tolist()), 'credit_orders': int(len(mine))}})
if mine['customer_key'].nunique() != 1:
    raise ValueError('customer name is ambiguous or missing')
pays = receipts.merge(mine[['order_id', 'order_date', 'total']], on='order_id', how='inner', validate='m:1')
same_day = pays[pays['payment_date'].eq(pays['order_date'])].groupby('order_id')['amount'].sum()
start, end = pd.Timestamp('{start}'), pd.Timestamp('{end}')
placed = mine[mine['order_date'].between(start, end)].set_index('order_id')
new_debt = (placed['total'] - same_day.reindex(placed.index).fillna(0)).clip(lower=0)
repaid = pays[(pays['payment_date'] > pays['order_date']) & pays['payment_date'].between(start, end)]
print({{'orders_placed': int(len(placed)), 'new_debt_by_order': new_debt.to_dict(), 'repaid_rows': int(len(repaid))}})
answer('list', [round_money(new_debt.sum()), round_money(repaid['amount'].sum())])
""")


OUTSTANDING = """# PLAN: debt of an order at the cutoff = order total minus every payment dated up to the cutoff.
# PLAN: non-cancelled orders placed up to the cutoff; COD orders are not customer debt.
{setup}cutoff = pd.Timestamp(AS_OF)
open_orders = invoices[invoices['status_kind'].ne('huy') & ~invoices['pay_kind'].eq('cod') & invoices['order_date'].le(cutoff)]
paid = receipts[receipts['payment_date'].le(cutoff)].groupby('order_id')['amount'].sum()
open_orders = open_orders.assign(debt=open_orders['total'] - open_orders['order_id'].map(paid).fillna(0))
owing = open_orders[open_orders['debt'] > 0]
print({{'orders_with_debt': int(len(owing)), 'total_debt': float(owing['debt'].sum())}})
"""
COUNT_CUSTOMERS = """named = owing[owing['customer_key'].astype(str).str.strip().ne('')]
print({'walk_in_debt_orders': int(len(owing) - len(named))})
answer('number', int(named['customer_key'].nunique()))
"""


def product_qty(qid, name, unit, start, end):
    write(qid, f"""# PLAN: resolve {name!r} to its product code in the catalog, then sum base-unit quantity ({unit})
# PLAN: of revenue orders (not cancelled, not returned) dated {start}..{end}; large-unit lines are already converted.
{FOLD}catalog = tables['DanhSachSanPham']
codes = catalog.loc[catalog['Tên hàng'].map(fold).eq(fold({name!r})), 'Mã hàng'].tolist()
print({{'codes': codes}})
{SALES}period = sales[sales['is_valid_sale'].fillna(False) & sales['order_date'].between(pd.Timestamp('{start}'), pd.Timestamp('{end}'))]
items = period[period['product_code'].isin(codes)]
print(items.groupby(['product_name', 'unit', 'base_unit'])['qty_base'].sum().to_dict())
if set(items['base_unit'].astype(str).str.casefold()) - {{{unit!r}}}:
    raise ValueError('unexpected base unit')
answer('number', int(items['qty_base'].sum()))
""")


def purchase_avg(qid, name, start, end):
    write(qid, f"""# PLAN: average purchase price per carton = quantity-weighted, over purchase lines in cartons (thùng)
# PLAN: of non-cancelled purchase slips dated {start}..{end}; not the plain mean of the listed prices.
{FOLD}catalog = tables['DanhSachSanPham']
codes = catalog.loc[catalog['Tên hàng'].map(fold).eq(fold({name!r})), 'Mã hàng'].tolist()
headers = tables['dm_purchase_headers'].copy()
lines = tables['dm_purchase_lines'].copy()
headers['purchase_date'] = pd.to_datetime(headers['purchase_date'], errors='coerce')
slips = headers[~headers['is_cancelled'].fillna(False) & headers['purchase_date'].between(pd.Timestamp('{start}'), pd.Timestamp('{end}'))]
rows = lines[lines['purchase_id'].isin(slips['purchase_id']) & lines['product_code'].isin(codes)]
print({{'codes': codes, 'slips': int(len(slips))}})
print(rows[['purchase_id', 'unit', 'qty', 'unit_price']].to_string())
cartons = rows[rows['unit'].map(fold).eq('thung')]
avg = (cartons['qty'] * cartons['unit_price']).sum() / cartons['qty'].sum()
print({{'carton_qty': float(cartons['qty'].sum()), 'weighted_avg': float(avg)}})
answer('number', round_money(avg))
""")


def missing(qid, need, keys):
    write(qid, f"""# PLAN: the question needs {need}; inspect every table for a column holding that attribute.
# PLAN: if the shop never records it, the question is unanswerable, not 0.
keywords = {keys!r}
found = {{}}
for name, frame in tables.items():
    for col in frame.columns:
        if any(k in str(col).lower() for k in keywords):
            values = frame[col].astype(str).str.strip().replace({{'nan': '', 'None': ''}})
            found[name + '.' + str(col)] = int(values.ne('').sum())
print({{'candidate_columns_non_empty_rows': found}})
if not any(found.values()):
    unanswerable('Dữ liệu của cửa hàng không ghi {need}')
""")


collected('q_abf4f8e63233', '2026-01-01', '2026-01-31')
collected('q_b0473489a10c', '2026-08-01', '2026-08-05')
collected('q_ac8af2708410', '2025-07-01', '2025-07-31')
cust_debt('q_556e98bb4ca9', 'Lê Bảo Hoàng', '2026-08-01', '2026-08-05')
cust_debt('q_8a42d124b5cb', 'Thái Nhung Hải', '2026-08-01', '2026-08-05')
cust_debt('q_74fbcfbacde6', 'Đoàn Thảo Sơn', '2026-01-01', '2026-01-31')
cust_debt('q_e6c4184d2b83', 'Hà Anh Tâm', '2025-08-01', '2025-08-31')
write('q_19fd4b015e4b', OUTSTANDING.format(setup=DEBT_SETUP) + COUNT_CUSTOMERS)
write('q_a02351e19462', OUTSTANDING.format(setup=DEBT_SETUP) + COUNT_CUSTOMERS)
write('q_68d262d101db', OUTSTANDING.format(setup=DEBT_SETUP) + """# Age counts days from the order date: an order placed today is 0 days old.
age = (cutoff - owing['order_date']).dt.days
buckets = [owing.loc[age.between(0, 7), 'debt'].sum(), owing.loc[age.between(8, 15), 'debt'].sum(), owing.loc[age > 15, 'debt'].sum()]
print({'orders_per_bucket': [int(age.between(0, 7).sum()), int(age.between(8, 15).sum()), int((age > 15).sum())]})
answer('list', [round_money(x) for x in buckets])
""")
product_qty('q_09fe8610d418', 'Bia Tiger 330ml', 'lon', '2026-04-01', '2026-04-30')
product_qty('q_06b513949819', 'Xà bông Lifebuoy 90g', 'cục', '2026-07-01', '2026-07-31')
write('q_ad5c8361bba1', f"""# PLAN: revenue of one product = line amounts (after line discounts) on revenue orders in 05/2026.
{FOLD}catalog = tables['DanhSachSanPham']
codes = catalog.loc[catalog['Tên hàng'].map(fold).str.contains('hao hao tom chua cay', regex=False), 'Mã hàng'].tolist()
print({{'codes': codes}})
{SALES}period = sales[sales['is_valid_sale'].fillna(False) & sales['order_date'].between(pd.Timestamp('2026-05-01'), pd.Timestamp('2026-05-31'))]
items = period[period['product_code'].isin(codes)]
print(items.groupby(['product_name', 'unit'])['line_amount'].sum().to_dict())
answer('number', round_money(items['line_amount'].sum()))
""")
write('q_e5c46eaa4fe6', f"""# PLAN: gross profit per product in 10/2025 = line revenue minus quantity x cost recorded on the sale line
# PLAN: (cost is per selling unit, same unit as the price); revenue orders only; rank products by total profit.
{SALES}period = sales[sales['is_valid_sale'].fillna(False) & sales['order_date'].between(pd.Timestamp('2025-10-01'), pd.Timestamp('2025-10-31'))].copy()
period['profit'] = period['line_amount'] - period['qty'] * period['cost_unit']
by_code = period.groupby('product_code')['profit'].sum().sort_values(ascending=False)
names = tables['DanhSachSanPham'].set_index('Mã hàng')['Tên hàng']
print(by_code.head(5).rename(index=names).to_dict())
answer('string', str(names[by_code.index[0]]))
""")
purchase_avg('q_5e180397d4d2', 'Trà xanh 0 độ 455ml', '2025-03-01', '2025-03-31')
purchase_avg('q_07ff3e6ee3c7', 'Hạt nêm Knorr 400g', '2025-02-01', '2025-02-28')
purchase_avg('q_e1805ac91273', 'Nước lau sàn Sunlight 1L', '2025-02-01', '2025-02-28')
missing('q_95099c4916a8', 'giới tính khách hàng', ['gender', 'giới', 'gioi'])
missing('q_fcafb39ec35f', 'địa chỉ khách hàng', ['address', 'địa chỉ', 'dia chi', 'đường'])
print(len(list(out.glob('*.py'))), 'programs')
