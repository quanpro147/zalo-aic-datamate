# PLAN: average purchase price per carton = quantity-weighted, over purchase lines in cartons (thùng)
# PLAN: of non-cancelled purchase slips dated 2025-02-01..2025-02-28; not the plain mean of the listed prices.
import unicodedata
def fold(text):
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(text).casefold()) if unicodedata.category(ch) != 'Mn').strip()
catalog = tables['DanhSachSanPham']
codes = catalog.loc[catalog['Tên hàng'].map(fold).eq(fold('Nước lau sàn Sunlight 1L')), 'Mã hàng'].tolist()
headers = tables['dm_purchase_headers'].copy()
lines = tables['dm_purchase_lines'].copy()
headers['purchase_date'] = pd.to_datetime(headers['purchase_date'], errors='coerce')
slips = headers[~headers['is_cancelled'].fillna(False) & headers['purchase_date'].between(pd.Timestamp('2025-02-01'), pd.Timestamp('2025-02-28'))]
rows = lines[lines['purchase_id'].isin(slips['purchase_id']) & lines['product_code'].isin(codes)]
print({'codes': codes, 'slips': int(len(slips))})
print(rows[['purchase_id', 'unit', 'qty', 'unit_price']].to_string())
cartons = rows[rows['unit'].map(fold).eq('thung')]
avg = (cartons['qty'] * cartons['unit_price']).sum() / cartons['qty'].sum()
print({'carton_qty': float(cartons['qty'].sum()), 'weighted_avg': float(avg)})
answer('number', round_money(avg))
