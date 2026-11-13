# PLAN: order revenue = sum of its line amounts; keep revenue orders placed in 12/2025.
# PLAN: count orders whose revenue is at least 170,000 (inclusive).
sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
valid = sales[sales['is_valid_sale'].fillna(False)]
month = valid[valid['order_date'].between(pd.Timestamp('2025-12-01'), pd.Timestamp('2025-12-31'))]
per_order = month.groupby('order_id')['line_amount'].sum()
print({'orders': int(len(per_order)), 'min': float(per_order.min()), 'max': float(per_order.max())})
answer('number', int((per_order >= 170000).sum()))
