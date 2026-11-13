from pathlib import Path
out = Path(__file__).parent / 'progsrest'
out.mkdir(exist_ok=True)

FOLD = """import unicodedata
def fold(text):
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(text).casefold()) if unicodedata.category(ch) != 'Mn').strip()
"""
SALES = """sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
valid = sales[sales['is_valid_sale'].fillna(False)]
"""


def write(qid, text):
    (out / (qid + '.py')).write_text(text, encoding='utf-8')


# ---- biz_103
write('q_9045737fcddf', f"""# PLAN: revenue of each month = line amounts of revenue orders (not cancelled, not returned) by order date.
# PLAN: compare 2026-01, 2026-02, 2026-03 and return the month with the largest revenue.
{SALES}months = valid[valid['order_date'].between(pd.Timestamp('2026-01-01'), pd.Timestamp('2026-03-31'))]
revenue = months.groupby(months['order_date'].dt.strftime('%Y-%m'))['line_amount'].sum()
print(revenue.to_dict())
answer('date', str(revenue.idxmax()))
""")
write('q_cea0f8cb615c', f"""# PLAN: order revenue = sum of its line amounts; keep revenue orders placed in 12/2025.
# PLAN: count orders whose revenue is at least 170,000 (inclusive).
{SALES}month = valid[valid['order_date'].between(pd.Timestamp('2025-12-01'), pd.Timestamp('2025-12-31'))]
per_order = month.groupby('order_id')['line_amount'].sum()
print({{'orders': int(len(per_order)), 'min': float(per_order.min()), 'max': float(per_order.max())}})
answer('number', int((per_order >= 170000).sum()))
""")
write('q_d767d5ca414e', f"""# PLAN: the price changed on 2026-01-27; "after" = 30 days starting that day (27/01..25/02),
# PLAN: "before" = the 30 days right before it (28/12..26/01). Quantity in base unit (chai), revenue orders only.
# PLAN: percent change = (after - before) / before * 100.
{FOLD}{SALES}lavie = valid[valid['product_name'].map(fold).str.contains('lavie 1.5l', regex=False)]
print(lavie.groupby(['product_name', 'unit', 'base_unit'])['qty_base'].sum().to_dict())
change = pd.Timestamp('2026-01-27')
after = lavie[lavie['order_date'].between(change, change + pd.Timedelta(days=29))]['qty_base'].sum()
before = lavie[lavie['order_date'].between(change - pd.Timedelta(days=30), change - pd.Timedelta(days=1))]['qty_base'].sum()
print({{'before_qty': float(before), 'after_qty': float(after)}})
answer('percent', round2(100 * (after - before) / before))
""")

# ---- biz_104 (drinks: size is part of the item name, e.g. "Trà vải (L)")
def size_l(qid, start, end):
    write(qid, f"""# PLAN: size L drinks are items whose name ends with "(L)"; sum cups (base unit) of every such item
# PLAN: on revenue orders dated {start}..{end}.
{SALES}period = valid[valid['order_date'].between(pd.Timestamp('{start}'), pd.Timestamp('{end}'))]
size = period['product_name'].astype(str).str.extract(r'\\(([^()]*)\\)\\s*$')[0].str.strip().str.upper()
large = period[size.eq('L')]
print({{'items': int(large['product_name'].nunique()), 'base_units': large['base_unit'].dropna().unique().tolist()}})
print(large.groupby('product_name')['qty_base'].sum().sort_values(ascending=False).head(10).to_dict())
answer('number', int(large['qty_base'].sum()))
""")
size_l('q_a44cf255d212', '2025-08-01', '2025-08-31')
size_l('q_a45a7606894a', '2025-06-01', '2025-06-30')

# ---- biz_110 (one order table)
write('q_ed5f36c5ec64', """# PLAN: "hôm qua" = the day before today; count distinct orders (bills) placed that day
# PLAN: that are not cancelled and not returned.
orders = tables['dm_orders'].copy()
orders['order_date'] = pd.to_datetime(orders['order_date'], errors='coerce')
day = pd.Timestamp(AS_OF) - pd.Timedelta(days=1)
that_day = orders[orders['order_date'].dt.normalize().eq(day)]
print({'day': str(day.date()), 'all_orders': int(that_day['order_id'].nunique()), 'by_status': that_day['status_kind'].value_counts().to_dict()})
answer('number', int(that_day.loc[that_day['is_valid_sale'].fillna(False), 'order_id'].nunique()))
""")
write('q_f19c4e273491', """# PLAN: Q4/2025 = 2025-10-01..2025-12-31; count distinct orders that are not cancelled and not returned.
orders = tables['dm_orders'].copy()
orders['order_date'] = pd.to_datetime(orders['order_date'], errors='coerce')
quarter = orders[orders['order_date'].between(pd.Timestamp('2025-10-01'), pd.Timestamp('2025-12-31'))]
print({'all_orders': int(quarter['order_id'].nunique()), 'by_status': quarter['status_kind'].value_counts().to_dict()})
answer('number', int(quarter.loc[quarter['is_valid_sale'].fillna(False), 'order_id'].nunique()))
""")

# ---- biz_113 (raw sales book, no audited views)
def steel(qid, start, end):
    write(qid, f"""# PLAN: sales book rows carry the base-unit quantity in "Số lượng lẻ"; keep rows of the item
# PLAN: "Thép cuộn phi 8 Hòa Phát" dated {start}..{end}, drop cancelled and returned rows, sum kg.
{FOLD}book = tables['SoBanHang'].copy()
book['Ngày mua'] = pd.to_datetime(book['Ngày mua'], errors='coerce')
print(book['Ghi chú TT'].value_counts(dropna=False).to_dict())
print(tables['_readme_quydoi'].to_string())
item = book[book['Mặt hàng'].map(fold).str.contains('thep cuon phi 8 hoa phat', regex=False)]
period = item[item['Ngày mua'].between(pd.Timestamp('{start}'), pd.Timestamp('{end}'))]
status = period['Ghi chú TT'].map(fold)
kept = period[~status.str.contains('huy|tra', regex=True)]
print(kept.groupby(['Mặt hàng', 'DonVi'])[['SL bán', 'Số lượng lẻ']].sum().to_dict())
answer('number', int(pd.to_numeric(kept['Số lượng lẻ'], errors='raise').sum()))
""")
steel('q_f490b558605d', '2025-05-01', '2025-05-31')
steel('q_db2e7a620398', '2026-01-01', '2026-01-31')

# ---- biz_119
write('q_c169ec2358fc', f"""# PLAN: sum base-unit quantity (chai) of the item "Siro Tiffy chai 30ml" on revenue orders in 10/2025.
{FOLD}{SALES}# Names are spelled inconsistently ("30ml" / "30 ml", upper case); resolve to product codes of the syrup first.
syrup_codes = valid.loc[valid['product_name'].map(fold).str.contains('siro tiffy', regex=False), 'product_code'].unique()
print({{'syrup_codes': list(syrup_codes)}})
item = valid[valid['product_code'].isin(syrup_codes)]
month = item[item['order_date'].between(pd.Timestamp('2025-10-01'), pd.Timestamp('2025-10-31'))]
print(month.groupby(['product_code', 'product_name', 'unit', 'base_unit'])['qty_base'].sum().to_dict())
answer('number', int(month['qty_base'].sum()))
""")
write('q_8d6f15428234', f"""# PLAN: customers are identified by customer code (walk-in orders without a code are not ranked).
# PLAN: spending = revenue (line amounts) of revenue orders in 04/2025; list the top 5 customer names.
{SALES}month = valid[valid['order_date'].between(pd.Timestamp('2025-04-01'), pd.Timestamp('2025-04-30'))]
named = month[month['customer_key'].astype(str).str.strip().ne('')]
spend = named.groupby('customer_key')['line_amount'].sum()
names = named.groupby('customer_key')['customer_name'].agg(lambda s: s.value_counts().index[0])
ranked = spend.rename('revenue').to_frame().join(names.rename('name')).sort_values(['revenue'], ascending=False)
print(ranked.head(7).to_dict('index'))
answer('list', ranked.head(5)['name'].tolist())
""")
print(len(list(out.glob('*.py'))), 'programs')
