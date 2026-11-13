# PLAN: debt collection = payments made AFTER the purchase day, dated 2026-08-01..2026-08-05,
# PLAN: on any non-cancelled credit order (ghi nợ), including older orders and returned orders.
invoices = tables['dm_debt_invoices'].copy()
receipts = tables['dm_debt_receipts'].copy()
invoices['order_date'] = pd.to_datetime(invoices['order_date'], errors='coerce').dt.normalize()
receipts['payment_date'] = pd.to_datetime(receipts['payment_date'], errors='coerce').dt.normalize()
credit = invoices[invoices['pay_kind'].eq('ghi_no') & invoices['status_kind'].ne('huy')]
print({'credit_orders': int(len(credit)), 'receipt_rows': int(len(receipts))})
paid = receipts.merge(credit[['order_id', 'order_date']], on='order_id', how='inner', validate='m:1')
later = paid[paid['payment_date'] > paid['order_date']]
in_period = later[later['payment_date'].between(pd.Timestamp('2026-08-01'), pd.Timestamp('2026-08-05'))]
print({'later_payments': int(len(later)), 'in_period_rows': int(len(in_period)), 'orders': int(in_period['order_id'].nunique())})
answer('number', round_money(in_period['amount'].sum()))
