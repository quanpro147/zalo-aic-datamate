# PLAN: Q4/2025 = 2025-10-01..2025-12-31; count distinct orders that are not cancelled and not returned.
orders = tables['dm_orders'].copy()
orders['order_date'] = pd.to_datetime(orders['order_date'], errors='coerce')
quarter = orders[orders['order_date'].between(pd.Timestamp('2025-10-01'), pd.Timestamp('2025-12-31'))]
print({'all_orders': int(quarter['order_id'].nunique()), 'by_status': quarter['status_kind'].value_counts().to_dict()})
answer('number', int(quarter.loc[quarter['is_valid_sale'].fillna(False), 'order_id'].nunique()))
