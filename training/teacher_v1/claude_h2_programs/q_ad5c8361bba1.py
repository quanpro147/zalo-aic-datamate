# PLAN: revenue of one product = line amounts (after line discounts) on revenue orders in 05/2026.
import unicodedata
def fold(text):
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(text).casefold()) if unicodedata.category(ch) != 'Mn').strip()
catalog = tables['DanhSachSanPham']
codes = catalog.loc[catalog['Tên hàng'].map(fold).str.contains('hao hao tom chua cay', regex=False), 'Mã hàng'].tolist()
print({'codes': codes})
sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
period = sales[sales['is_valid_sale'].fillna(False) & sales['order_date'].between(pd.Timestamp('2026-05-01'), pd.Timestamp('2026-05-31'))]
items = period[period['product_code'].isin(codes)]
print(items.groupby(['product_name', 'unit'])['line_amount'].sum().to_dict())
answer('number', round_money(items['line_amount'].sum()))
