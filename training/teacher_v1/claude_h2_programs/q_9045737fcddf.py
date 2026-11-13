# PLAN: revenue of each month = line amounts of revenue orders (not cancelled, not returned) by order date.
# PLAN: compare 2026-01, 2026-02, 2026-03 and return the month with the largest revenue.
sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
valid = sales[sales['is_valid_sale'].fillna(False)]
months = valid[valid['order_date'].between(pd.Timestamp('2026-01-01'), pd.Timestamp('2026-03-31'))]
revenue = months.groupby(months['order_date'].dt.strftime('%Y-%m'))['line_amount'].sum()
print(revenue.to_dict())
answer('date', str(revenue.idxmax()))
