# PLAN: size L drinks are items whose name ends with "(L)"; sum cups (base unit) of every such item
# PLAN: on revenue orders dated 2025-08-01..2025-08-31.
sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
valid = sales[sales['is_valid_sale'].fillna(False)]
period = valid[valid['order_date'].between(pd.Timestamp('2025-08-01'), pd.Timestamp('2025-08-31'))]
size = period['product_name'].astype(str).str.extract(r'\(([^()]*)\)\s*$')[0].str.strip().str.upper()
large = period[size.eq('L')]
print({'items': int(large['product_name'].nunique()), 'base_units': large['base_unit'].dropna().unique().tolist()})
print(large.groupby('product_name')['qty_base'].sum().sort_values(ascending=False).head(10).to_dict())
answer('number', int(large['qty_base'].sum()))
