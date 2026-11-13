# PLAN: the question needs sales in 2025-03-01..2025-03-31; check the date range the shop's order file covers.
# PLAN: a period entirely outside the recorded dates is missing data, not zero.
orders = tables['dm_orders'].copy()
orders['order_date'] = pd.to_datetime(orders['order_date'], errors='coerce')
first, last = orders['order_date'].min(), orders['order_date'].max()
inside = orders[orders['order_date'].between(pd.Timestamp('2025-03-01'), pd.Timestamp('2025-03-31'))]
print({'data_from': str(first.date()), 'data_to': str(last.date()), 'orders_in_requested_period': int(len(inside))})
if inside.empty:
    unanswerable('Dữ liệu đơn hàng chỉ có từ ' + str(first.date()) + ' đến ' + str(last.date()) + '; tháng liền trước (3/2025) dùng để so sánh nằm ngoài khoảng có dữ liệu')
else:
    raise ValueError('requested period has data; compute the metric instead')
