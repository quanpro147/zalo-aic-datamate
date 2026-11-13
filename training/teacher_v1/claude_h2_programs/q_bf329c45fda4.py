# PLAN: count revenue orders (not cancelled, not returned) placed 2026-02-01..2026-02-28.
# PLAN: a customer is the normalized name on the order; walk-in orders (Khách lẻ) have no customer.
# PLAN: count distinct orders per customer, then customers with >= 6 orders over all buyers.
orders = tables['dm_orders'].copy()
orders['order_date'] = pd.to_datetime(orders['order_date'], errors='coerce')
period = orders[orders['order_date'].between(pd.Timestamp('2026-02-01'), pd.Timestamp('2026-02-28'))]
valid = period[period['is_valid_sale'].fillna(False)]
print({'orders_in_period': int(period['order_id'].nunique()), 'valid_orders': int(valid['order_id'].nunique())})
named = valid[valid['customer_key'].astype(str).str.strip().ne('')]
per_customer = named.groupby('customer_key')['order_id'].nunique()
print(per_customer.value_counts().sort_index().to_dict())
buyers = int(len(per_customer))
qualified = int((per_customer >= 6).sum())
share = round2(100 * qualified / buyers) if buyers else None
print({'buyers': buyers, 'qualified': qualified, 'share_percent': share})
answer('percent', share)
