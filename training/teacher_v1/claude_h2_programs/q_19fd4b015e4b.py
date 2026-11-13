# PLAN: debt of an order at the cutoff = order total minus every payment dated up to the cutoff.
# PLAN: non-cancelled orders placed up to the cutoff; COD orders are not customer debt.
invoices = tables['dm_debt_invoices'].copy()
receipts = tables['dm_debt_receipts'].copy()
invoices['order_date'] = pd.to_datetime(invoices['order_date'], errors='coerce').dt.normalize()
receipts['payment_date'] = pd.to_datetime(receipts['payment_date'], errors='coerce').dt.normalize()
credit = invoices[invoices['pay_kind'].eq('ghi_no') & invoices['status_kind'].ne('huy')]
print({'credit_orders': int(len(credit)), 'receipt_rows': int(len(receipts))})
cutoff = pd.Timestamp(AS_OF)
open_orders = invoices[invoices['status_kind'].ne('huy') & ~invoices['pay_kind'].eq('cod') & invoices['order_date'].le(cutoff)]
paid = receipts[receipts['payment_date'].le(cutoff)].groupby('order_id')['amount'].sum()
open_orders = open_orders.assign(debt=open_orders['total'] - open_orders['order_id'].map(paid).fillna(0))
owing = open_orders[open_orders['debt'] > 0]
print({'orders_with_debt': int(len(owing)), 'total_debt': float(owing['debt'].sum())})
named = owing[owing['customer_key'].astype(str).str.strip().ne('')]
print({'walk_in_debt_orders': int(len(owing) - len(named))})
answer('number', int(named['customer_key'].nunique()))
