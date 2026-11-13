# PLAN: customers are identified by customer code (walk-in orders without a code are not ranked).
# PLAN: spending = revenue (line amounts) of revenue orders in 04/2025; list the top 5 customer names.
sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
valid = sales[sales['is_valid_sale'].fillna(False)]
month = valid[valid['order_date'].between(pd.Timestamp('2025-04-01'), pd.Timestamp('2025-04-30'))]
named = month[month['customer_key'].astype(str).str.strip().ne('')]
spend = named.groupby('customer_key')['line_amount'].sum()
names = named.groupby('customer_key')['customer_name'].agg(lambda s: s.value_counts().index[0])
ranked = spend.rename('revenue').to_frame().join(names.rename('name')).sort_values(['revenue'], ascending=False)
print(ranked.head(7).to_dict('index'))
answer('list', ranked.head(5)['name'].tolist())
