# PLAN: gross profit per product in 10/2025 = line revenue minus quantity x cost recorded on the sale line
# PLAN: (cost is per selling unit, same unit as the price); revenue orders only; rank products by total profit.
sales = tables['dm_sales'].copy()
sales['order_date'] = pd.to_datetime(sales['order_date'], errors='coerce')
period = sales[sales['is_valid_sale'].fillna(False) & sales['order_date'].between(pd.Timestamp('2025-10-01'), pd.Timestamp('2025-10-31'))].copy()
period['profit'] = period['line_amount'] - period['qty'] * period['cost_unit']
by_code = period.groupby('product_code')['profit'].sum().sort_values(ascending=False)
names = tables['DanhSachSanPham'].set_index('Mã hàng')['Tên hàng']
print(by_code.head(5).rename(index=names).to_dict())
answer('string', str(names[by_code.index[0]]))
