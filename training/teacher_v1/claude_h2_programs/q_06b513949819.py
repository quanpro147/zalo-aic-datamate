# PLAN: resolve 'Xà bông Lifebuoy 90g' to its product code in the catalog, then sum base-unit quantity (cục)
# PLAN: of revenue orders (not cancelled, not returned) dated 2026-07-01..2026-07-31; large-unit lines are already converted.
import unicodedata
def fold(text):
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(text).casefold()) if unicodedata.category(ch) != 'Mn').strip()
catalog = tables['DanhSachSanPham']
codes = catalog.loc[catalog['Tên hàng'].map(fold).eq(fold('Xà bông Lifebuoy 90g')), 'Mã hàng'].tolist()
print({'codes': codes})
sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
period = sales[sales['is_valid_sale'].fillna(False) & sales['order_date'].between(pd.Timestamp('2026-07-01'), pd.Timestamp('2026-07-31'))]
items = period[period['product_code'].isin(codes)]
print(items.groupby(['product_name', 'unit', 'base_unit'])['qty_base'].sum().to_dict())
if set(items['base_unit'].astype(str).str.casefold()) - {'cục'}:
    raise ValueError('unexpected base unit')
answer('number', int(items['qty_base'].sum()))
