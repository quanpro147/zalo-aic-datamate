# PLAN: sum base-unit quantity (chai) of the item "Siro Tiffy chai 30ml" on revenue orders in 10/2025.
import unicodedata
def fold(text):
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(text).casefold()) if unicodedata.category(ch) != 'Mn').strip()
sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
valid = sales[sales['is_valid_sale'].fillna(False)]
# Names are spelled inconsistently ("30ml" / "30 ml", upper case); resolve to product codes of the syrup first.
syrup_codes = valid.loc[valid['product_name'].map(fold).str.contains('siro tiffy', regex=False), 'product_code'].unique()
print({'syrup_codes': list(syrup_codes)})
item = valid[valid['product_code'].isin(syrup_codes)]
month = item[item['order_date'].between(pd.Timestamp('2025-10-01'), pd.Timestamp('2025-10-31'))]
print(month.groupby(['product_code', 'product_name', 'unit', 'base_unit'])['qty_base'].sum().to_dict())
answer('number', int(month['qty_base'].sum()))
