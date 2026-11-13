# PLAN: find the customer code named 'Thái Nhung Hải'; only non-cancelled credit (ghi nợ) orders count.
# PLAN: new debt = order total minus what was paid on the purchase day, for orders placed 2026-08-01..2026-08-05.
# PLAN: repaid = payments after the purchase day dated 2026-08-01..2026-08-05, on any of the customer's credit orders.
invoices = tables['dm_debt_invoices'].copy()
receipts = tables['dm_debt_receipts'].copy()
invoices['order_date'] = pd.to_datetime(invoices['order_date'], errors='coerce').dt.normalize()
receipts['payment_date'] = pd.to_datetime(receipts['payment_date'], errors='coerce').dt.normalize()
credit = invoices[invoices['pay_kind'].eq('ghi_no') & invoices['status_kind'].ne('huy')]
print({'credit_orders': int(len(credit)), 'receipt_rows': int(len(receipts))})
import unicodedata
def fold(text):
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(text).casefold()) if unicodedata.category(ch) != 'Mn').strip()
mine = credit[credit['customer_name'].map(fold).eq(fold('Thái Nhung Hải'))]
print({'customer_codes': sorted(mine['customer_key'].astype(str).unique().tolist()), 'credit_orders': int(len(mine))})
if mine['customer_key'].nunique() != 1:
    raise ValueError('customer name is ambiguous or missing')
pays = receipts.merge(mine[['order_id', 'order_date', 'total']], on='order_id', how='inner', validate='m:1')
same_day = pays[pays['payment_date'].eq(pays['order_date'])].groupby('order_id')['amount'].sum()
start, end = pd.Timestamp('2026-08-01'), pd.Timestamp('2026-08-05')
placed = mine[mine['order_date'].between(start, end)].set_index('order_id')
new_debt = (placed['total'] - same_day.reindex(placed.index).fillna(0)).clip(lower=0)
repaid = pays[(pays['payment_date'] > pays['order_date']) & pays['payment_date'].between(start, end)]
print({'orders_placed': int(len(placed)), 'new_debt_by_order': new_debt.to_dict(), 'repaid_rows': int(len(repaid))})
answer('list', [round_money(new_debt.sum()), round_money(repaid['amount'].sum())])
