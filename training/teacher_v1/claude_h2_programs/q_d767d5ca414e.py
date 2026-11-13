# PLAN: the price changed on 2026-01-27; "after" = 30 days starting that day (27/01..25/02),
# PLAN: "before" = the 30 days right before it (28/12..26/01). Quantity in base unit (chai), revenue orders only.
# PLAN: percent change = (after - before) / before * 100.
import unicodedata
def fold(text):
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(text).casefold()) if unicodedata.category(ch) != 'Mn').strip()
sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
valid = sales[sales['is_valid_sale'].fillna(False)]
lavie = valid[valid['product_name'].map(fold).str.contains('lavie 1.5l', regex=False)]
print(lavie.groupby(['product_name', 'unit', 'base_unit'])['qty_base'].sum().to_dict())
change = pd.Timestamp('2026-01-27')
after = lavie[lavie['order_date'].between(change, change + pd.Timedelta(days=29))]['qty_base'].sum()
before = lavie[lavie['order_date'].between(change - pd.Timedelta(days=30), change - pd.Timedelta(days=1))]['qty_base'].sum()
print({'before_qty': float(before), 'after_qty': float(after)})
answer('percent', round2(100 * (after - before) / before))
